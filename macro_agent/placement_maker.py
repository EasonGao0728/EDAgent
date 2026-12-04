"""Desktop ReEvo loop for two native iEDA placement operators.

Run python -m macro_agent.placement_maker --help for the agent/CLI interface.
"""
import argparse
from dataclasses import asdict
import json
import math
from pathlib import Path
import re
import time

from .common import read_json, require_text, write_json
from .placement_policy import CASE, PROTOCOL, Policy, digest
from . import remote_client


SEEDS = [('baseline', Policy()), ('repeat', Policy()), ('seed-macro', Policy(macro_x=20)),
         ('seed-standard', Policy(momentum_curve=50, momentum_cap=80))]
TERMINAL = {'completed', 'failed', 'cancelled', 'lost'}


def init(path, experiment, rounds=3, *, postroute=False):
    maximum = 20 if postroute else 5
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,59}', experiment) or type(rounds) is not int or not 1 <= rounds <= maximum:
        raise ValueError(f'Expected campaign name and 1–{maximum} rounds')
    if (path/'campaign.json').exists():
        raise ValueError('Campaign already exists; use next or sync to resume')
    state = {'experiment': experiment, 'case': CASE, 'protocol': PROTOCOL, 'max_rounds': rounds,
             'patience': 3, 'relative_delta': 0.001, 'trials': [], 'anchor': None, 'stale': 0,
             'delta_dbu': None, 'stop': None, 'search_metric': 'def_pin_hpwl_dbu'}
    if postroute:
        from .placement_ppa import WEIGHTS
        state.update(search_metric='postroute_ppa',weights=WEIGHTS,first_round=1,budget_rounds=rounds,inherited=0)
    write_json(path/'campaign.json', state)
    return state


def measured(trial):
    return trial.get('hpwl_dbu') is not None


def ranked(state):
    if state.get('search_metric')=='postroute_ppa':
        from .placement_ppa import rank
        return sorted((t for t in state['trials'] if 'ppa' in t and t['slot']!='repeat'),key=rank)
    if state.get('search_metric') == 'multi_qor':
        return sorted((t for t in state['trials'] if 'score' in t and t['slot'] != 'repeat'), key=lambda t:t['score'])
    return sorted((r for r in state['trials'] if measured(r) and r['slot'] != 'repeat'),
                  key=lambda r: r['hpwl_dbu'])


def record_receipt(path, state, trial, receipt):
    if receipt['job_id'] != trial['job_id'] or receipt['request'] != trial['request']:
        raise ValueError('Receipt does not belong to this candidate')
    write_json(path/'receipts'/(trial['slot']+'.json'), receipt)
    trial['status'] = receipt['status']
    if receipt['status'] != 'completed':
        if receipt['status'] in TERMINAL:
            trial['error'] = receipt.get('error', receipt['status'])
        return
    result = receipt['result']
    report = result['backend']
    if not (result['readback_equal'] and result['independent']['passed'] and result['macro_check']['passed']
            and report['placement_checks_passed'] and report['hard_macros'] == 2
            and type(report['hpwl_dbu']) is int and report['hpwl_dbu'] > 0 and result['units'] > 0):
        raise ValueError('Missing passing placement evidence')
    if state.get('protocol_sha256', receipt['protocol_sha256']) != receipt['protocol_sha256']:
        raise ValueError('Placement evidence uses a different measurement protocol')
    state['protocol_sha256'] = receipt['protocol_sha256']
    patch_file = path/'patches'/(trial['slot']+'.patch')
    patch_file.parent.mkdir(exist_ok=True)
    patch_file.write_bytes(receipt['patch'].encode())
    trial.update(hpwl_dbu=report['hpwl_dbu'], units=result['units'], binary_sha256=receipt['binary_sha256'],
                 def_sha256=result['files']['result/iPL_result.def'], boxes=result['macro_check']['boxes'])
    attach_audit(path, state, trial, receipt)
    if state.get('search_metric')=='postroute_ppa':
        from .placement_ppa import assess
        if not assess(path,state,trial,wait=False) and trial['status']=='completed':
            trial['status']='postroute'
    if state.get('search_metric') == 'multi_qor':
        from .placement_multi import assess
        assess(path,state,trial)


def attach_audit(path, state, trial, receipt):
    from .placement_evidence import audit
    result = audit(path, trial, receipt)
    backend = receipt['result']['backend']
    if (result['def_sha256'] != trial['def_sha256'] or result['units'] != trial['units']
            or result['instances'] != backend['instances'] or result['nets'] != backend['nets']):
        raise ValueError('Independent measurement does not match the placed design')
    reader = [result[k] for k in ('reader_sha256', 'adapter_sha256', 'normalized_lef_sha256')]
    if state.get('audit_reader', reader) != reader:
        raise ValueError('Independent measurement version changed within the campaign')
    state['audit_reader'] = reader
    write_json(path/'audits'/(trial['slot']+'.json'), result)
    trial.update(native_hpwl_dbu=backend['hpwl_dbu'], def_hpwl_dbu=result['hpwl_dbu'])
    if state.get('search_metric') == 'def_pin_hpwl_dbu':
        trial['hpwl_dbu'] = result['hpwl_dbu']


def update_stop(state):
    trials = state['trials']
    if not trials or trials[-1]['status'] not in TERMINAL:
        return
    last = trials[-1]
    if state.get('search_metric') in ('multi_qor','postroute_ppa'):
        if last['status'] != 'completed' or 'score' not in last:
            state['stop']='incomplete_measurement'
            return
        if last['operator']=='mutation' and last['round']>=state['max_rounds']:
            state['stop']='round_budget'
        return
    if last['slot'] in ('baseline', 'repeat') and not measured(last):
        state['stop'] = 'baseline_failure'
        return
    if len(trials) == len(SEEDS):
        if sum(measured(t) for t in trials if t['slot'] not in ('baseline', 'repeat')) < 2:
            state['stop'] = 'insufficient_measured_seeds'
            return
        base, repeat = trials[:2]
        state['delta_dbu'] = max(math.ceil(base['hpwl_dbu']*state['relative_delta']),
                                 abs(base['hpwl_dbu']-repeat['hpwl_dbu']))
        state['anchor'] = ranked(state)[0]['hpwl_dbu']
    if last.get('operator') == 'mutation':
        if measured(trials[-2]) and measured(last):
            best = ranked(state)[0]['hpwl_dbu']
            if state['anchor'] - best > state['delta_dbu']:
                state.update(anchor=best, stale=0)
            else:
                state['stale'] += 1
        if state['stale'] >= state['patience']:
            state['stop'] = 'stagnation'
        elif last['round'] >= state['max_rounds']:
            state['stop'] = 'round_budget'


def compact(trial):
    return {k: trial[k] for k in ('slot', 'job_id', 'policy', 'hpwl_dbu', 'native_hpwl_dbu', 'def_hpwl_dbu', 'status', 'error',
            'reflection', 'hypothesis', 'parents', 'boxes', 'score','chain_delay_ns','rudy_hot5','ppa') if k in trial}


def context(state):
    trials = state['trials']
    if state['stop']:
        pool = ranked(state)
        if state.get('search_metric') in ('multi_qor','postroute_ppa'):
            return {'action':'finished','reason':state['stop'],'best':compact(pool[0]) if pool else None,'admission':'research_only'}
        baseline = next((t for t in trials if t['slot'] == 'baseline' and measured(t)), None)
        gain = baseline['hpwl_dbu'] - pool[0]['hpwl_dbu'] if baseline and pool else None
        threshold = state['delta_dbu']
        nomination = (state['stop'] in ('stagnation', 'round_budget') and threshold is not None
                      and gain is not None and gain > threshold)
        admission = 'research_archive'
        if nomination:
            best = pool[0]
            if 'def_hpwl_dbu' not in best or 'def_hpwl_dbu' not in baseline:
                admission = 'awaiting_metric_audit'
            elif (best['native_hpwl_dbu'] >= baseline['native_hpwl_dbu']
                  or best['def_hpwl_dbu'] >= baseline['def_hpwl_dbu']):
                admission = 'blocked_metric_disagreement'
            else:
                admission = 'awaiting_holdout'
        return {'action': 'finished', 'reason': state['stop'], 'eligible': [r['slot'] for r in pool],
                'best': compact(pool[0]) if pool else None, 'gain_dbu': gain, 'delta_dbu': threshold,
                'admission': admission}
    if trials and trials[-1]['status'] not in TERMINAL:
        return {'action': 'sync', 'job_id': trials[-1]['job_id']}
    if len(trials) < len(SEEDS):
        return {'action': 'seed', 'slot': SEEDS[len(trials)][0]}
    index = len(trials) - len(SEEDS)
    number, mutation = 1 + index//2, bool(index % 2)
    pool = ranked(state)
    if mutation:
        parents = pool[:1]
    elif number == 1:
        if state.get('search_metric')=='postroute_ppa':
            from .placement_ppa import rank
            parents=sorted(trials[2:4],key=rank)
        else:
            parents = sorted(trials[2:4], key=lambda t: t['hpwl_dbu'])
    else:
        best = pool[0]
        # Prefer a measured alternative that changes a different coordinate or momentum law.
        if state.get('search_metric')=='postroute_ppa':
            from .placement_ppa import gates
            alternatives=[t for t in pool[1:] if gates(t)==gates(best)] or pool[1:6]
            parents=[best,alternatives[(number-state['first_round'])%len(alternatives)]]
        elif state.get('search_metric') == 'multi_qor':
            from .placement_multi import pareto
            alternatives = [t for t in pareto(pool) if t['policy'] != best['policy']]
            if not alternatives:
                alternatives=pool[1:5]
            parents = [best,alternatives[(number-state['first_round'])%len(alternatives)]]
        else:
            parents = [best, next(t for t in pool[1:] if t['policy'] != best['policy'])]
    previous = next((r['reflection'] for r in reversed(trials) if r.get('operator') == 'mutation'), '')
    result = {'action': 'mutation' if mutation else 'crossover', 'round': number,
              'parents': [compact(p) for p in parents], 'previous_long_reflection': previous,
              'development_archive': [compact(t) for t in trials], 'delta_dbu': state['delta_dbu'],
              'objective': 'Minimize legal final-placement HPWL in DBU on the frozen case.',
              'search_metric': state.get('search_metric', 'native_ipl_hpwl_dbu'),
              'policy_contract': {'macro_x, macro_y': 'signed percentage [-100,100] of available group travel',
                  'momentum_curve': 'blend original and squared Nesterov momentum [0,100] percent',
                  'momentum_cap': 'upper bound [1,100] percent'},
              'instruction': ('Integrate previous long reflection, current short reflection and crossover result. '
                  'Record a falsifiable long reflection. Mutate a single field of the post-crossover elite.'
                  if mutation else 'Compare both measured parents. Record a falsifiable short reflection, then '
                  'propose one new policy combining a mechanism or observed direction from each parent.')}
    if state.get('search_metric')=='multi_qor':
        result.update(objective='Minimize weighted normalized HPWL, path delay and hotspot demand',weights=state['weights'])
        result.pop('delta_dbu')
    if state.get('search_metric')=='postroute_ppa':
        result.update(objective='Post-route DRC/coverage/grid/hold gates, then normalized PPA, wirelength and electrical violations',weights=state['weights'])
        result.pop('delta_dbu')
    result['context_id'] = digest(result)
    return result


def enqueue(path, state, proposal=None):
    ctx = context(state)
    if ctx['action'] == 'seed':
        slot, policy = SEEDS[len(state['trials'])]
        candidate = {'operator': 'initial', 'round': 0}
    elif ctx['action'] in ('crossover', 'mutation'):
        if not proposal or proposal.get('context_id') != ctx['context_id']:
            raise ValueError('Proposal must reference the current context_id')
        policy = Policy.parse(proposal['policy'])
        if any(asdict(policy) == t['policy'] for t in state['trials']):
            raise ValueError('Candidate already in this campaign')
        if ctx['action'] == 'mutation' and sum(v != ctx['parents'][0]['policy'][k]
                for k, v in asdict(policy).items()) != 1:
            raise ValueError('Change one field of the current elite for a mutation')
        slot = f"r{ctx['round']}-{ctx['action']}"
        candidate = {'operator': ctx['action'], 'round': ctx['round'], 'context_id': ctx['context_id'],
                     'parents': [p['slot'] for p in ctx['parents']],
                     'reflection': require_text(proposal.get('reflection'), 'reflection'),
                     'hypothesis': require_text(proposal.get('hypothesis'), 'hypothesis'),
                     'author': require_text(proposal.get('author'), 'author')}
        write_json(path/'contexts'/(slot+'.json'), ctx)
    else:
        raise ValueError('No new trial expected')
    request = dict(protocol=PROTOCOL, case=CASE, policy=asdict(policy), experiment=state['experiment'], slot=slot)
    request.update(action='start', job_id='pm-'+digest(request)[:24])
    state['trials'].append({**candidate, 'slot': slot, 'status': 'pending', 'job_id': request['job_id'],
                            'policy': asdict(policy), 'request': request})
    # Persist identity before network I/O; disconnects resume the same job.
    write_json(path/'campaign.json', state)


def sync(path, state):
    trial = state['trials'][-1]
    if trial['status'] in TERMINAL:
        return
    if trial['status']=='postroute':
        from .placement_ppa import assess
        if assess(path,state,trial,wait=False):
            trial['status']='completed'
        if trial['status'] in TERMINAL:
            update_stop(state)
            write_json(path/'campaign.json',state)
        return
    request = trial['request'] if trial['status'] == 'pending' else {'action': 'status', 'job_id': trial['job_id']}
    receipt = remote_client.placement_trial(request)
    record_receipt(path, state, trial, receipt)
    update_stop(state)
    write_json(path/'campaign.json', state)


def report(path, state):
    if state.get('search_metric')=='postroute_ppa':
        from .placement_ppa import report as downstream_report
        return downstream_report(path,state)
    if state.get('search_metric')=='multi_qor':
        from .placement_multi import render
        return render(path,state)
    trials = state['trials']
    primary = '最终 DEF 引脚级 HPWL' if state.get('search_metric') == 'def_pin_hpwl_dbu' else 'iPL 原生 HPWL'
    lines = ['# iEDA Placement Tool Maker 实验记录', '', f"案例 `{CASE}`，实验 `{state['experiment']}`。",
             '芯片包含 2 个 SRAM 宏和 64 个标准单元，合计 299 条网。所有候选从同一份原生宏布局快照开始。'
             '基线使用同一编译树原始的宏细化入口和 Nesterov 求解器。'
             f'本次迭代按「{primary}」选择父代。表中两种线长都以 µm 表示，正降幅表示改善。',
             '', '| 版本 | 父代 | 策略 (X, Y, 曲线, 上限) | iPL 原生 | 最终 DEF 引脚级 | DEF 相对基线降幅 |',
             '|---|---|---|---:|---:|---:|']
    base = next((t for t in trials if t['slot'] == 'baseline' and measured(t)), None)
    for t in trials:
        native = f"{t['native_hpwl_dbu']/t['units']:,.3f}" if 'native_hpwl_dbu' in t else '—'
        actual = f"{t['def_hpwl_dbu']/t['units']:,.3f}" if 'def_hpwl_dbu' in t else '—'
        gain = (f"{(1-t['def_hpwl_dbu']/base['def_hpwl_dbu'])*100:+.3f}%" if base and
                'def_hpwl_dbu' in base and 'def_hpwl_dbu' in t else t['status'])
        lines.append(f"| [{t['slot']}](receipts/{t['slot']}.json) | {', '.join(t.get('parents', [])) or '—'} | "
                     f"{', '.join(str(t['policy'][k]) for k in asdict(Policy()))} | {native} | {actual} | {gain} |")
    if (path/'io-coordinate-check.json').is_file():
        rows = read_json(path/'io-coordinate-check.json')['rows']
        if rows and all(r['difference_from_native_dbu'] == 0 for r in rows):
            lines += ['', '## 为什么两个指标会选出不同的版本', '',
                      f"在 {len(rows)} 份布局的临时副本上，仅把 {rows[0]['pins']} 个顶层 IO 的位置统一替换成 "
                      '**(−1, −1) DBU**，既有引脚级测量程序就逐项重现了 iPL 报告，误差均为 0 DBU。'
                      '使用 DEF 记录的实际 IO 坐标时，线长排序改变。这将差异定位到本构建对 IO 坐标的处理，'
                      '具体产生占位坐标的源码路径尚待定位。[逐版本对照](io-coordinate-check.json) · '
                      '[复核脚本](check_io_coordinates.py)',
                      '', '以下反思保留生成当时看到的原生反馈。当前实现会在每次取回候选时直接复核最终 DEF，'
                      '新实验按该引脚线长选择父代，并以原生指标方向冲突作为提名阻断条件。']
    lines += ['', '## 每轮反思与反馈', '']
    for t in trials:
        if 'reflection' in t:
            kind = '短期反思' if t['operator'] == 'crossover' else '长期反思'
            lines += [f"**{t['slot']} · {kind}**　{t['reflection']}", '',
                      f"待验证假设：{t['hypothesis']}　[候选改动](patches/{t['slot']}.patch)", '']
    if base and ranked(state):
        best = ranked(state)[0]
        decisions = {'awaiting_holdout': '提名，等待独立保留设计验收', 'awaiting_metric_audit': '等待引脚级复核',
                     'research_archive': '研发归档', 'blocked_metric_disagreement': '指标改善方向冲突，阻断提名'}
        decision = decisions[context(state)['admission']] if state['stop'] else '研究进行中'
        lines += ['## 选择结果', '', f"按本次搜索主指标，**{best['slot']}** 排第一。停止状态 `{state['stop'] or '进行中'}`，"
                  f"停滞计数 {state['stale']}，有效改善阈值 {state['delta_dbu']} DBU。",
                  f"准入状态为「{decision}」。正式库没有变更。"]
        if state['stop']:
            gain = (base['hpwl_dbu'] - best['hpwl_dbu']) / base['units']
            audited = [t for t in ranked(state) if 'def_hpwl_dbu' in t]
            if audited and 'def_hpwl_dbu' in base:
                lowest = min(audited, key=lambda t: t['def_hpwl_dbu'])
                delta = 100*(1-lowest['def_hpwl_dbu']/base['def_hpwl_dbu'])
                lines += ['', f"按实际 DEF 引脚位置重排，**{lowest['slot']}** 最短，相对基线缩短 {delta:.3f}%。"
                          f"[引脚测量](audits/{lowest['slot']}.json) · [布局 DEF](artifacts/{lowest['slot']}/iPL_result.def)"]
                aligned = [t for t in audited if t['def_hpwl_dbu'] < base['def_hpwl_dbu']
                           and t['native_hpwl_dbu'] < base['native_hpwl_dbu']]
                if aligned:
                    candidate = min(aligned, key=lambda t: t['def_hpwl_dbu'])
                    native_gain = 100*(1-candidate['native_hpwl_dbu']/base['native_hpwl_dbu'])
                    def_gain = 100*(1-candidate['def_hpwl_dbu']/base['def_hpwl_dbu'])
                    lines += ['', f"两个口径均有改善的候选共 {len(aligned)} 个。其中 **{candidate['slot']}** 的"
                              f"最终 DEF 线长最短，DEF 降幅 {def_gain:.3f}%，iPL 降幅 {native_gain:.3f}%。"
                              f"可作为独立设计上的复验对象。[算法补丁](patches/{candidate['slot']}.patch)"]
            lines += ['', f"{best['slot']} 在「{primary}」上相对基线缩短 {gain:,.3f} µm"
                      f"（{100*gain*base['units']/base['hpwl_dbu']:.3f}%）。该版本二进制 SHA-256 为 `{best['binary_sha256']}`。",
                      '', '## 可复核的测量范围', '',
                      '可编译树的原始 runMacroPlacement() 直接返回。所有版本从原生 iMP 已生成的同一宏布局出发。'
                      '宏细化算子将一组已放置的可移动宏沿 X、Y 平移，按该方向剩余可用空间的百分比确定步长。'
                      '标准单元候选将原 Nesterov 动量与平方动量混合，再限制上限。两个算子在各候选自己的 C++ 构建中生效。',
                      '', '每个有效回执均经过原有宏几何检查、iPL 四项违规计数、独立 DEF 连通性和单元布局检查，'
                      '最后使用固定版本的 iEDA 重新导入并导出 DEF，比对语义。每份回执包含服务器 job_id、源补丁、二进制和输出哈希。',
                      '', f"本实验上限 {state['max_rounds']} 轮。每轮先测交叉子代，再据最新精英生成变异子代并测评。"
                      f"锚点净改善超过 max(基线重复差值, 基线的 {state['relative_delta']:.1%}) 时清零计数，否则完整可比轮累加。"
                      f"连续 {state['patience']} 轮停滞可提前结束。", '',
                      '线长指标限于本设计的布局阶段。独立设计上的收益、布线后线长、拥塞、DRC、时序和功耗尚未测量。']
            authors = sorted({t['author'] for t in trials if 'author' in t})
            if authors:
                lines += ['', '本次候选的反思及生成由'+'、'.join(authors)+'完成。谱系、上下文与关联作业见'
                          ' [campaign.json](campaign.json)。']
    (path/'report.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')


def operate(path, action, *, experiment=None, rounds=3, proposal=None):
    """One resumable action. Never hold the local lock while awaiting a native job."""
    import os
    if os.name == 'nt':
        from .main_task import locked
    else:
        from .remote_platform import locked
    with locked(path):
        if action == 'init':
            state = init(path, experiment or path.name, rounds)
        else:
            state = read_json(path/'campaign.json')
        if action == 'audit':
            state.setdefault('search_metric', 'native_ipl_hpwl_dbu')
            for trial in state['trials']:
                if measured(trial):
                    attach_audit(path, state, trial, read_json(path/'receipts'/(trial['slot']+'.json')))
            write_json(path/'campaign.json', state)
        if action == 'cancel' and not state['stop']:
            if state['trials'] and state['trials'][-1]['status'] not in TERMINAL:
                trial = state['trials'][-1]
                try:
                    downstream = trial['status']=='postroute'
                    receipt = remote_client.placement_trial({'action': 'postroute_cancel' if downstream else 'cancel',
                                                              'job_id': trial['job_id']})
                except RuntimeError as exc:
                    if trial['status'] != 'pending' or str(exc) != 'Unknown placement job':
                        raise
                    trial['status'] = 'cancelled'
                else:
                    if downstream:
                        if receipt['status']=='completed':
                            sync(path,state)
                        else:
                            trial['status']=receipt['status']
                    else:
                        record_receipt(path, state, trial, receipt)
            state['stop'] = 'operator_cancel'
            write_json(path/'campaign.json', state)
        if action in ('submit', 'sync') and not state['stop']:
            if action == 'submit' or context(state)['action'] == 'seed':
                enqueue(path, state, proposal)
            if state['trials'] and state['trials'][-1]['status'] not in TERMINAL:
                sync(path, state)
        report(path, state)
        return {**context(state), 'report_path': str(path/'report.md')}


def agent_action(folder, request):
    action = request['action']
    if action not in ('init','next','submit','sync','cancel','report','audit','continue_multi','continue_ppa'):
        raise ValueError('Unknown placement Maker action')
    path = folder/'placement-maker'
    multi = folder/'placement-maker-multi'
    ppa=folder/'placement-maker-ppa'
    if action=='init' and not any((p/'campaign.json').exists() for p in (path,multi,ppa)):
        request={**request,'rounds':request.get('rounds',3)}
        action='continue_ppa'
    if action=='continue_ppa':
        from .placement_ppa import prepare
        from .main_task import locked
        with locked(ppa):
            if not (ppa/'campaign.json').exists():
                name='dsh-ppa-'+digest(str(folder.resolve()))[:20]
                archive=multi if (multi/'campaign.json').exists() else path
                if (archive/'campaign.json').exists():
                    prepared=prepare(ppa,archive,request.get('rounds',20),experiment=name,incremental=True)
                    if prepared.get('action')=='continue_ppa':return prepared
                else:
                    init(ppa,name,request.get('rounds',20),postroute=True)
        return operate(ppa,'next')
    if action=='continue_multi':
        from .placement_multi import continuation
        from .main_task import locked
        with locked(multi):
            if not (multi/'campaign.json').exists():
                continuation(multi,path,request.get('rounds',20),experiment='dsh-qor-'+digest(str(folder.resolve()))[:20])
        return operate(multi,'next')
    if (multi/'campaign.json').exists():
        path=multi
    if (ppa/'campaign.json').exists():
        path=ppa
    if action == 'init' and (path/'campaign.json').exists():
        action = 'next'
    proposal = None
    if action == 'submit':
        proposal = {k: request[k] for k in ('context_id', 'reflection', 'hypothesis')}
        proposal['policy'] = {key: request[key] for key in asdict(Policy())}
        proposal['author'] = 'DSH placement agent'
    return operate(path, action, experiment='dsh-'+digest(str(folder.resolve()))[:20],
                   rounds=request.get('rounds', 3), proposal=proposal)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['init','next','submit','sync','cancel','report','audit','continue-multi','continue-ppa','evolve'])
    parser.add_argument('directory', type=Path)
    parser.add_argument('--rounds', type=int, default=3)
    parser.add_argument('--experiment')
    parser.add_argument('--proposal', type=Path)
    parser.add_argument('--parent', type=Path, help='Completed placement archive for a multi-metric continuation')
    parser.add_argument('--wait', action='store_true', help='Poll the persisted job through completion')
    args = parser.parse_args(argv)
    path = args.directory.resolve()
    if args.action=='continue-ppa':
        from .placement_ppa import prepare
        if args.parent:
            state=prepare(path,args.parent,args.rounds)
        elif (path/'campaign.json').exists():
            state=read_json(path/'campaign.json')
            if state.get('search_metric')!='postroute_ppa':
                parser.error('Use --parent and a fresh output directory to continue an earlier measurement mode')
        else:
            state=init(path,args.experiment or path.name,args.rounds,postroute=True)
        return report(path,state)
    if args.action=='continue-multi':
        from .placement_multi import continuation
        if not args.parent:
            parser.error('--parent is required')
        state=continuation(path,args.parent,args.rounds)
        report(path,state)
        return
    if args.action=='evolve':
        from .placement_proposals import evolve
        evolve(path)
        return
    result = operate(path, args.action, rounds=args.rounds, experiment=args.experiment,
                     proposal=read_json(args.proposal) if args.proposal else None)
    while args.wait and args.action in ('submit', 'sync') and result['action'] == 'sync':
        time.sleep(2)
        result = operate(path, 'sync')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
