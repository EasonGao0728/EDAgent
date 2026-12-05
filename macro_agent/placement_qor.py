"""Pre-route measurement adapter for the registered dual-SRAM placement case."""
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile

from .def_validation import read_def
from .pin_metrics import library, transform
from .placement_evidence import used_lef


@lru_cache(maxsize=2)
def cell_data(masters, units):
    with tempfile.TemporaryDirectory() as tmp:
        lef = Path(tmp)/'used.lef'
        lef.write_text(used_lef(set(masters)), encoding='utf-8')
        return library([lef], units)


def terminals(design):
    units = design['units']
    masters = tuple(sorted({c['master'] for c in design['components'].values()}))
    cells = cell_data(masters, units)
    for net, terms in design['nets'].items():
        points = []
        for inst, pin in terms:
            if inst == 'PIN':
                entry = design['pins'][pin]
                xy = re.search(r'\+ (?:PLACED|FIXED) \( (-?\d+) (-?\d+) \)', entry)
                x, y = map(int, xy.groups())
                driver = '+ DIRECTION INPUT' in entry
                name = pin
            else:
                comp = design['components'][inst]
                cell = cells[comp['master']]
                _, ix, iy, orientation = comp['placement']
                dx, dy = transform(*cell['pins'][pin], *cell['size'], orientation)
                x, y = ix+dx, iy+dy
                driver = pin == 'X' or (cell['macro'] and pin.startswith('dout'))
                name = inst+':'+pin
            points.append((name, x/units, y/units, driver, inst == 'PIN'))
        yield net, points


def measurements(placed, spef):
    design = read_def(placed)
    units = design['units']
    grid = 32
    x0, y0, x1, y1 = [z/units for z in design['die']]
    bw, bh = (x1-x0)/grid, (y1-y0)/grid
    demand = [0.]*(grid*grid)
    hpwl = 0.
    lines = ['*SPEF "IEEE 1481-1998"', '*DESIGN "gcd"', '*DATE "fixed"', '*VENDOR "aiEDA"',
             '*PROGRAM "placement diagnostic"', '*VERSION "1"', '*DESIGN_FLOW "PIN_CAP NONE"',
             '*DIVIDER /', '*DELIMITER :', '*BUS_DELIMITER [ ]', '*T_UNIT 1 NS', '*C_UNIT 1 PF',
             '*R_UNIT 1 OHM', '*L_UNIT 1 HENRY']
    count = 0
    path_nets = {'req_val','buf_out',*(f'b{i}' for i in range(63))}
    annotated = set()
    for net, pts in terminals(design):
        if len(pts) < 2:
            continue
        count += 1
        xs, ys = [p[1] for p in pts], [p[2] for p in pts]
        lx, ux, ly, uy = min(xs), max(xs), min(ys), max(ys)
        wl = ux-lx+uy-ly
        hpwl += wl
        # Spread line-like bboxes over at least 1 um, conserving total demand.
        ux, uy = max(ux,lx+1), max(uy,ly+1)
        density = wl/((ux-lx)*(uy-ly)*bw*bh)
        for i in range(max(0,int((lx-x0)//bw)),min(grid,int((ux-x0)//bw)+1)):
            wx = max(0., min(ux,x0+(i+1)*bw)-max(lx,x0+i*bw))
            for j in range(max(0,int((ly-y0)//bh)), min(grid,int((uy-y0)//bh)+1)):
                wy = max(0.,min(uy,y0+(j+1)*bh)-max(ly,y0+j*bh))
                demand[i*grid+j] += density*wx*wy
        if net not in path_nets:
            continue
        annotated.add(net)
        driver, = [p for p in pts if p[3]]
        sinks = [p for p in pts if not p[3]]
        # Sky130 met2 nominal width=0.14 um. pi model on each Manhattan star branch.
        lengths = [abs(p[1]-driver[1])+abs(p[2]-driver[2]) for p in sinks]
        caps = [l*(0.14*16.9423e-6 + 2*37.759e-6) for l in lengths]
        lines += [f'*D_NET {net} {sum(caps):.10g}', '*CONN']
        for name, _, _, drives, port in pts:
            direction = ('I' if drives else 'O') if port else ('O' if drives else 'I')
            lines.append(f'{"*P" if port else "*I"} {name} {direction}')
        lines += ['*CAP', f'1 {driver[0]} {sum(caps)/2:.10g}']
        lines += [f'{i+2} {p[0]} {c/2:.10g}' for i,(p,c) in enumerate(zip(sinks,caps))]
        lines += ['*RES']+[f'{i+1} {driver[0]} {p[0]} {max(1e-6,l*0.125/0.14):.10g}'
                            for i,(p,l) in enumerate(zip(sinks,lengths))]+['*END']
    if annotated != path_nets:
        raise ValueError('Incomplete path parasitics')
    spef.write_text('\n'.join(lines)+'\n')
    return {'hpwl_dbu':round(hpwl*units), 'rudy_hot5':sum(sorted(demand,reverse=True)[:52])/52,
            'annotated_path_nets':len(annotated), 'measured_layout_nets':count, 'rudy_unit':'um/um2'}


def analyze(job):
    from .placement_trial import ROOT, folder, receipt, sha, capped
    from .remote_platform import locked
    import os
    from .remote_platform import is_worker_account
    if not is_worker_account():
        raise ValueError('Unexpected analysis account')
    work = folder(job)
    record = json.loads(receipt(job).read_text())
    placed = work/'result/iPL_result.def'
    if record['status'] != 'completed' or sha(placed) != record['result']['files']['result/iPL_result.def']:
        raise ValueError('Expected verified placement job')
    case = ROOT/'cases/sky130_sram_pair'
    manifest = json.loads((case/'manifest.json').read_text())
    files = [case/name for name in [*manifest['libs'],manifest['sdc'],manifest['netlist'],manifest['tech_lef']]]
    method = hashlib.sha256(''.join(sha(p) for p in [Path(__file__),Path('/usr/bin/sta'),*files]).encode()).hexdigest()
    directory = work/('qor-'+method[:12])
    directory.mkdir(exist_ok=True)
    with locked(ROOT/'scheduler'):
        from .swerv_screening import active_jobs
        if active_jobs():
            raise ValueError('SERVER_BUSY: another job owns the slot')
        cached = directory/'qor.json'
        if cached.exists():
            return json.loads(cached.read_text())
        capped()
        result = measurements(placed, directory/'estimated.spef')
        tcl = [f'read_liberty {{{case/lib}}}' for lib in manifest['libs']]
        tcl += [f'read_verilog {{{case/manifest["netlist"]}}}', 'link_design gcd',
                f'read_sdc {{{case/manifest["sdc"]}}}', 'read_spef estimated.spef',
                'set_input_transition 0.05 [get_ports req_val]',
                'set_input_delay 0 -clock core_clock [get_ports req_val]',
                'set_output_delay 0 -clock core_clock [get_ports buf_out]',
                'report_checks -from [get_ports req_val] -to [get_ports buf_out] -path_delay max -digits 6',
                'exit']
        (directory/'analyze.tcl').write_text('\n'.join(tcl)+'\n')
        log = subprocess.run(['/usr/bin/sta','-exit','analyze.tcl'],cwd=directory,stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT,text=True,timeout=60)
        (directory/'sta.log').write_text(log.stdout)
        matched = re.findall(r'^\s*([-+\d.]+)\s+data arrival time\s*$',log.stdout,re.M)
        if log.returncode or not matched or re.search(r'^(?:Error|Warning):',log.stdout,re.M):
            raise ValueError('Missing valid constrained chain measurement: '+log.stdout[-1500:])
        delay = float(matched[0])
        if not math.isfinite(delay) or delay<=0:
            raise ValueError('Expected positive path delay')
        result.update(chain_delay_ns=delay, chain_slack_ns=2.-delay, method=method,
                      def_sha256=sha(placed), evidence=str(directory), sta_log=log.stdout,
                      spef_sha256=sha(directory/'estimated.spef'))
        from .placement_trial import atomic
        atomic(cached,result)
        return result


if __name__ == '__main__':
    import sys
    try:
        print(json.dumps({'ok':True,'value':analyze(json.load(sys.stdin)['job_id'])}))
    except Exception as exc:
        print(json.dumps({'ok':False,'error':str(exc)}))
