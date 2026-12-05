"""Fixed post-route PPA/DRC qualification of completed dual-SRAM placement jobs."""
from pathlib import Path
from contextlib import contextmanager
import gzip
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time

from .placement_trial import ROOT, folder, receipt, sha, atomic
from .remote_platform import locked

CODE = Path(__file__).resolve().parent
TCL = CODE/'placement_postroute.tcl'
REF = ROOT/'cases/sky130_sram_pair'
MMMC = '''set libs [glob $::env(PPA_REF)/pdk/lib/*.lib]
create_library_set -name tt -timing $libs
create_rc_corner -name rc -T 25
create_delay_corner -name delay -library_set tt -rc_corner rc
create_constraint_mode -name functional -sdc_files [list [file normalize constraints.sdc]]
create_analysis_view -name ttview -constraint_mode functional -delay_corner delay
set_analysis_view -setup ttview -hold ttview
'''
SDC = '''
set data_ports [remove_from_collection [all_inputs] [get_ports clk]]
set_input_delay -max 0.4 -clock core_clock $data_ports
set_input_delay -min 0 -clock core_clock $data_ports
set_output_delay -max 0.4 -clock core_clock [all_outputs]
set_output_delay -min 0 -clock core_clock [all_outputs]
set_input_transition 0.05 $data_ports
'''


def work_for(job):
    return folder(job)/('postroute-'+sha(TCL)[:10]+'-'+sha(Path(__file__))[:10])


def geometry(path):
    from .def_validation import section
    text=path.read_text()
    comps={}
    for row in section(text,'COMPONENTS'):
        name,master=row.split()[:2]
        m=re.search(r'\+\s+(?:FIXED|PLACED)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+(\w+)',row)
        if not m:raise ValueError('Unplaced component '+name)
        comps[name]=(master,*m.groups())
    nets=section(text,'NETS')
    terminals={r.split()[0]:sorted(re.findall(r'\(\s*(\S+)\s+(\S+)\s*\)',r.split('+',1)[0])) for r in nets}
    ports={}
    for row in section(text,'PINS'):
        pin=row.split()[0]
        x,y,o=re.search(r'\+ (?:PLACED|FIXED)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*(\w+)',row).groups()
        layer,a,b,c,d=re.search(r'\+ LAYER (\w+)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)',row).groups()
        assert row.count('+ LAYER')==1
        def rotate(a,b):
            return {'N':(a,b),'S':(-a,-b),'E':(b,-a),'W':(-b,a)}[o]
        corners=[rotate(int(a),int(b)),rotate(int(c),int(d))]
        ports[pin]=(layer,*[sorted(int(off)+p[i] for p in corners) for i,off in enumerate((x,y))])
    return comps,terminals,ports,sum(bool(re.search(r'\+\s+(?:ROUTED|FIXED)\s+',r)) for r in nets)


@contextmanager
def scheduler_slot():
    import fcntl
    from .swerv_screening import active_jobs
    with (ROOT/'scheduler/controller.lock').open('a+b') as stream:
        while True:
            fcntl.flock(stream,fcntl.LOCK_EX)
            if not active_jobs():break
            fcntl.flock(stream,fcntl.LOCK_UN)
            time.sleep(2)
        try:yield
        finally:fcntl.flock(stream,fcntl.LOCK_UN)


def worker(job):
    from .remote_native import identity
    import resource
    direct=work_for(job)
    state={'job_id':job,'path':str(direct),'status':'running','pid':os.getpid(),'start_ticks':identity(os.getpid())}
    try:
        with scheduler_slot():
            os.sched_setaffinity(0,sorted(os.sched_getaffinity(0))[:2])
            resource.setrlimit(resource.RLIMIT_AS,(8<<30,8<<30))
            resource.setrlimit(resource.RLIMIT_CORE,(0,0))
            record=json.loads(receipt(job).read_text())
            source=folder(job)/'result/iPL_result.def'
            if record['status']!='completed' or sha(source)!=record['result']['files']['result/iPL_result.def']:
                raise ValueError('Unverified DEF')
            offsets={}
            def snap(m):
                x,y=map(int,m.group(3,4))
                xx,yy=((v+2)//5*5 for v in (x,y))
                offsets[m[2]]=[xx-x,yy-y]
                return f'{m[1]}{xx} {yy}'
            text,n=re.subn(r'(?m)^(\s*-\s+(mem[01])\s+\S+\s+\+ FIXED \( )(-?\d+) (-?\d+)',snap,source.read_text())
            if n!=2:raise ValueError('Expected both registered fixed SRAMs')
            aligned=direct/'grid_input.def';aligned.write_text(text)
            # Liberty declares these macro buses [0:N-1], while top-level buses
            # descend. Bind bit indices explicitly to match the frozen placement DEF.
            def bus(m):
                port,net=m.groups()
                width=6 if port in ('wmask0','addr0','addr1') else 44
                return '.'+port+'({'+','.join(f'{net}[{i}]' for i in range(width))+'})'
            verilog,n=re.subn(r'\.(wmask0|addr0|addr1|din0|dout0|dout1)\((\w+)\)',bus,(REF/'netlist/gcd_sram.v').read_text())
            if n!=12:raise ValueError('Unexpected registered SRAM pin lists')
            (direct/'linked.v').write_text(verilog)
            state.update(grid_delta_dbu=offsets,route_input_sha256=sha(aligned))
            (direct/'mmmc.tcl').write_text(MMMC)
            (direct/'constraints.sdc').write_text((REF/'sdc/gcd.sdc').read_text()+SDC)
            env={'PPA_REF':str(REF),'PPA_DEF':str(aligned),'LANG':'en_US.UTF-8','LC_ALL':'en_US.UTF-8',
                 'LANGUAGE':'en','LOCPATH':str(ROOT/'runs/placement-postroute-locale'),'TMPDIR':str(direct)}
            loc=Path(env['LOCPATH']);loc.mkdir(exist_ok=True)
            if not (loc/'en_US.UTF-8').exists():
                subprocess.run(['localedef','--no-archive','-i','en_US','-f','UTF-8',str(loc/'en_US.UTF-8')],check=True)
            args=['env',*[k+'='+v for k,v in env.items()],'timeout','--foreground','--kill-after=10','900','innovus','-no_gui','-init',str(TCL),'-log','native.log']
            with (direct/'console.log').open('w') as out:
                proc=subprocess.run(['bash','-lc','exec '+shlex.join(args)],cwd=direct,stdout=out,stderr=subprocess.STDOUT)
            log=(direct/'console.log').read_text(errors='replace')
            if proc.returncode or 'PLACEMENT_DOWNSTREAM_OK' not in log:
                raise ValueError(log[-2200:])
            names=['drc.rpt','connectivity.rpt','power.rpt','design.tsv','constraints.sdc']
            reports={n:(direct/n).read_text(errors='replace') for n in names}
            for f in (direct/'timing').rglob('*summary*'):
                if f.is_file():
                    reports[f.name]=(gzip.open(f,'rt').read() if f.suffix=='.gz' else f.read_text())
            comps,terms,ports,routed=geometry(direct/'routed.def')
            before=geometry(aligned)
            if (comps,terms,ports)!=before[:3] or len(comps)!=66 or len(terms)!=299 or len(ports)!=236:
                raise ValueError('Routed placement, per-net pin identity or physical IO rectangle changed')
            from .def_validation import lef_cells
            cells={}
            for f in (REF/'pdk/lef').glob('*.lef'):cells.update(lef_cells(f,1000))
            def area(macro):
                return sum(c['size'][0]*c['size'][1]/1e6 for v in comps.values()
                           if (c:=cells[v[0]])['hard_macro']==macro)
            state.update(route_nets=len(terms),routed_nets=routed,matched_io_shapes=len(ports),matched_terminals=sum(map(len,terms.values())),
                         area_std_um2=area(False),area_macro_um2=area(True),
                         wire_um=int(re.findall(r'#Total wire length = (\d+) um',log)[-1]),
                         vias=int(re.findall(r'#Total number of vias = (\d+)',log)[-1]),
                         engine_errors=re.findall(r'^\*\*ERROR[^\n]*',log,re.M),
                         protocol_sha256=hashlib.sha256(''.join(sha(f) for f in [TCL,Path(__file__),direct/'tech.lef',
                         direct/'constraints.sdc',direct/'mmmc.tcl',direct/'linked.v',*sorted((REF/'pdk/lib').glob('*.lib')),
                         *sorted((REF/'pdk/lef').glob('*.lef')),REF/'netlist/gcd_sram.v']).encode()).hexdigest())
            state.update(status='completed',reports=reports,def_sha256=sha(source),
                         routed_def_sha256=sha(direct/'routed.def'),tcl_sha256=sha(TCL))
    except Exception as exc:
        state.update(status='failed',error=str(exc))
    atomic(direct/'state.json',state)


def dispatch(req):
    from .remote_native import identity
    from .remote_platform import is_worker_account
    if not is_worker_account():
        raise ValueError('Unexpected account')
    job=req['job_id']; direct=work_for(job)
    direct.mkdir(exist_ok=True)
    with locked(direct/'control'):
        p=direct/'state.json'
        r=json.loads(p.read_text()) if p.exists() else {}
        if r.get('status')=='running' and identity(r['pid'])!=r['start_ticks']:
            r.update(status='lost');atomic(p,r)
        if req['action']=='postroute_cancel' and r.get('status')=='running':
            os.killpg(r['pid'],signal.SIGTERM)
            r.update(status='cancelled');atomic(p,r)
        if req['action']=='postroute_start' and not r:
            with (direct/'worker.log').open('w') as log:
                proc=subprocess.Popen([sys.executable,'-B','-m','macro_agent.placement_postroute','worker',job],
                     start_new_session=True,cwd=ROOT,stdout=log,stderr=log,stdin=subprocess.DEVNULL)
            r=dict(status='running',job_id=job,pid=proc.pid,start_ticks=identity(proc.pid),path=str(direct))
            atomic(p,r)
        return r


if __name__=='__main__':
    if sys.argv[1:2]==['worker']:
        worker(sys.argv[2])
    else:
        try: print(json.dumps({'ok':True,'value':dispatch(json.load(sys.stdin))}))
        except Exception as exc: print(json.dumps({'ok':False,'error':str(exc)}))
