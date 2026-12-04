"""Pinned, account-scoped native placement jobs. The Maker stays on the desktop."""
from dataclasses import asdict
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time

from .placement_policy import CASE, MACRO, STANDARD, ORIGINAL, PROTOCOL, Policy, digest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT.parent / 'bp-multi-official-build-v1'
FIXTURE = ROOT / 'qualification-evidence' / 'placement-fixtures' / CASE
INPUTS = {'native_macros.def': 'ca7045a6658fe3aced415493b2ec307afe8385cf932f298136d939fa4a40495f',
          'iFP_result.def': '14813c9e255dae8f92342fa2efc728e6a6d0078277e78b35ba07865a5b7cce49',
          'import.def': 'b6e9d3b29d3c75f5551e0ada3f8d28c1b3cbe0949366deeed410dad558bdfedc'}
TERMINAL = {'completed', 'failed', 'cancelled', 'lost'}


def sha(path):
    with path.open('rb') as stream:
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1048576), b''):
            h.update(chunk)
        return h.hexdigest()


def atomic(path, value):
    temp = path.with_suffix(f'.{os.getpid()}.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    temp.replace(path)


def folder(job):
    if not re.fullmatch(r'pm-[a-f0-9]{24}', job):
        raise ValueError('Invalid placement job ID')
    return ROOT / 'runs' / ('placement-maker-' + job)


def receipt(job):
    return folder(job) / 'jobs' / (job + '.json')


def capped():
    import resource
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:2])
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))


def compile_version(work, policy):
    build = BUILD / 'build'
    directory = work / 'build'
    directory.mkdir()
    commands = json.loads((build / 'compile_commands.json').read_text())
    patches, replacements = [], {}
    with (work / 'logs/build.log').open('w') as log:
        for path, archive in [(MACRO, 'libtool_api_ipl.a'), (STANDARD, 'libipl-solver-nesterov.a')]:
            original = BUILD / 'source' / path
            source = original.read_text()
            rendered = policy.render(path, source)
            if source == rendered:
                continue
            candidate = directory / original.name
            candidate.write_text(rendered)
            patches.extend(difflib.unified_diff(source.splitlines(True), rendered.splitlines(True),
                                                'a/' + path, 'b/' + path))
            entry, = (e for e in commands if e['file'] == str(original))
            argv = shlex.split(entry['command'])
            obj = directory / (original.name + '.o')
            argv[argv.index(str(original))] = str(candidate)
            argv[argv.index('-o') + 1] = str(obj)
            argv[1:1] = ['-iquote', str(original.parent)]
            subprocess.run(argv, cwd=entry['directory'], stdout=log, stderr=log, timeout=100, check=True)
            local_archive = directory / archive
            shutil.copyfile(build / 'lib' / archive, local_archive)
            subprocess.run(['ar', 'rcs', local_archive, obj], check=True, timeout=30)
            replacements['lib/' + archive] = str(local_archive)
        link = subprocess.check_output(['ninja', '-t', 'commands', 'iEDA'], cwd=build, text=True).splitlines()[-1]
        args = shlex.split(link)
        if args[:2] != [':', '&&'] or args[-2:] != ['&&', ':']:
            raise ValueError('Unrecognized link recipe')
        args = args[2:-2]
        if not set(replacements) <= set(args):
            raise ValueError('Missing placement library in final link')
        args = [replacements.get(arg, arg) for arg in args]
        binary = directory / 'iEDA'
        args[args.index('-o') + 1] = str(binary)
        subprocess.run(args, cwd=build, check=True, timeout=120, stdout=log, stderr=log)
    patch = ''.join(patches)
    (directory / 'placement.patch').write_text(patch)
    return {'binary_sha256': sha(binary), 'patch': patch, 'original_sources': ORIGINAL,
            'link_recipe_sha256': hashlib.sha256(link.encode()).hexdigest()}


def native(argv):
    from .remote_native import parse, RUNTIME
    cfg = parse(argv)
    work = cfg['mounts']['/work']
    script = cfg['target']
    if work != folder(os.environ['PLACEMENT_JOB']) or cfg['mounts']['/reference'] != ROOT/'cases'/CASE:
        raise ValueError('Mismatched job or reference')
    if script not in (['iEDA', '-script', '/work/macro-stage.tcl'],
                      ['iEDA', '-script', '/work/script/iPL_script/run_iPL.tcl']):
        raise ValueError('Expected placement Tcl entry')
    command = ['bwrap', '--die-with-parent', '--unshare-user', '--unshare-pid', '--unshare-net',
               '--unshare-ipc', '--unshare-uts']
    for name in ('/bin', '/usr', '/lib', '/lib64'):
        command.extend(['--ro-bind', name, name])
    command += ['--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp',
                '--ro-bind', str(RUNTIME/'tcl8.6'), '/tcl', '--ro-bind', str(work), '/work',
                '--bind', str(work/'result'), '/work/result',
                '--ro-bind', str(ROOT/'cases'/CASE), '/reference']
    if script[-1] == '/work/macro-stage.tcl':
        command += ['--ro-bind', str(FIXTURE/'result/native_macros.def'), '/work/result/iFP_result.def']
    command += ['--chdir', '/work/result', '--clearenv', '--setenv', 'HOME', '/tmp',
                '--setenv', 'PATH', '/usr/bin:/bin', '--setenv', 'TCL_LIBRARY', '/tcl']
    for key, value in cfg['env'].items():
        command += ['--setenv', key, value]
    command += ['/usr/bin/timeout', '--kill-after=5', str(cfg['seconds']), '/work/build/iEDA', *script[1:]]
    return subprocess.run(command).returncode


def evaluate(job, record):
    from . import ieda_stages, remote_native
    from .remote_platform import install
    install()
    work = folder(job)
    reference = ROOT / 'cases' / CASE
    backend = ieda_stages.for_case(CASE, reference)
    policy = Policy.parse(record['policy'])
    os.environ['PLACEMENT_JOB'] = job
    os.environ['AIEDA_NATIVE_HANDLES'] = str(work/'handles')
    for path in ('logs', 'result/pl', 'result/report', 'result/feature', 'result/sta'):
        (work/path).mkdir(parents=True, exist_ok=True)
    for name, expected in INPUTS.items():
        source = FIXTURE/'result'/name
        if sha(source) != expected:
            raise ValueError('Frozen DEF changed ' + name)
        if name != 'native_macros.def':
            shutil.copyfile(source, work/'result'/name)
    for path in ('config', 'script'):
        shutil.copytree(FIXTURE/path, work/path)
    shutil.copyfile(FIXTURE/'readback.tcl', work/'readback.tcl')
    comparable = {str(p.relative_to(reference)): sha(p) for p in sorted(reference.rglob('*')) if p.is_file()}
    for sub in ('config', 'script'):
        comparable.update({str(p.relative_to(work)): sha(p) for p in (work/sub).rglob('*') if p.is_file()})
    compiled = compile_version(work, policy)
    record.update(compiled)
    record['protocol_sha256'] = digest([PROTOCOL, INPUTS, comparable, ORIGINAL, compiled['link_recipe_sha256'],
                                        sha(Path(__file__)), sha(Path(__file__).with_name('placement_policy.py')),
                                        {name: sha(Path(__file__).with_name(name + '.py')) for name in
                                        ('ieda_stages', 'macro_stages', 'def_validation', 'ieda_runtime')},
                                        remote_native.runtime_status()['binary_sha256']])
    atomic(receipt(job), record)
    original_runner = backend.rt.docker
    try:
        backend.rt.docker = lambda: [sys.executable, '-B', '-m', 'macro_agent.placement_trial', 'native']
        macro = backend.execute('macro_placement', work)
        placed = backend.execute('placement', work)
    finally:
        backend.rt.docker = original_runner
    measured = backend.execute('validate', work)
    readback = backend.execute('export_def', work)
    return {'backend': measured['backend'], 'independent': measured['independent'],
            'macro_check': macro['independent_macro_check'], 'readback_equal': readback['readback_equal'],
            'units': placed['units'], 'stage_seconds': {k: v['seconds'] for k, v in
                [('macro', macro), ('standard', placed), ('readback', readback)]},
            'files': {name: sha(work/name) for name in ('result/iPL_result.def', 'result/macros_fixed.def',
                'result/pl/report/summary_report.txt', 'validation.json', 'result/readback.def')}}


def worker(job):
    from .remote_platform import locked
    work = folder(job)
    # The submitting process publishes the handle under this same lock.
    import fcntl
    with (work/'launch.lock').open('a+b') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
    record = json.loads(receipt(job).read_text())
    try:
        capped()
        record['result'] = evaluate(job, record)
        record['status'] = 'completed'
    except Exception as exc:
        import traceback
        traceback.print_exc()
        record.update(status='failed', error=str(exc))
        logs = sorted((work/'logs').glob('*.log'), key=lambda p: p.stat().st_mtime)
        if logs:
            record['log_tail'] = logs[-1].read_text(errors='replace')[-3000:]
    with locked(work/'finish'):
        if json.loads(receipt(job).read_text())['status'] != 'cancelled':
            atomic(receipt(job), {**record, 'finished_at': time.time()})


def dispatch(req):
    from .remote_native import identity
    from .remote_platform import locked
    from .swerv_screening import active_jobs
    import fcntl
    from .remote_platform import is_worker_account
    if not is_worker_account():
        raise ValueError('Unexpected server UID')
    job = req['job_id']
    work = folder(job)
    action = req['action']
    if action not in ('start', 'status', 'cancel'):
        raise ValueError('Invalid operation')
    with locked(ROOT/'scheduler'):
        if receipt(job).exists():
            record = json.loads(receipt(job).read_text())
            if action == 'start' and record['request'] != req:
                raise ValueError('Job identity collision')
            if record['status'] not in TERMINAL:
                live = identity(record['pid']) == record['start_ticks']
                if not live or action == 'cancel':
                    with locked(work/'finish'):
                        record = json.loads(receipt(job).read_text())
                        if record['status'] not in TERMINAL:
                            if live:
                                os.killpg(record['pid'], signal.SIGTERM)
                            record.update(status='cancelled' if live else 'lost', finished_at=time.time())
                            atomic(receipt(job), record)
            return record
        if action != 'start':
            raise ValueError('Unknown placement job')
        policy = Policy.parse(req['policy'])
        if req.get('case') != CASE or req.get('protocol') != PROTOCOL:
            raise ValueError('Unregistered placement protocol')
        if active_jobs():
            raise ValueError('SERVER_BUSY: an existing job owns the native slot')
        (work/'jobs').mkdir(parents=True)
        with (work/'launch.lock').open('a+b') as lock, (work/'worker.log').open('w') as log:
            fcntl.flock(lock, fcntl.LOCK_EX)
            process = subprocess.Popen([sys.executable, '-B', '-m', 'macro_agent.placement_trial', 'worker', job],
                start_new_session=True, stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=ROOT)
            record = {'job_id': job, 'request': req, 'pid': process.pid, 'start_ticks': identity(process.pid),
                      'started_at': time.time(), 'status': 'running', 'server_path': str(work), 'policy': asdict(policy)}
            atomic(receipt(job), record)
        return record


if __name__ == '__main__':
    if sys.argv[1:2] == ['worker']:
        worker(sys.argv[2])
    elif sys.argv[1:2] == ['native']:
        sys.exit(native(sys.argv[2:]))
    else:
        try:
            print(json.dumps({'ok': True, 'value': dispatch(json.load(sys.stdin))}))
        except Exception as exc:
            print(json.dumps({'ok': False, 'error': str(exc)}))
