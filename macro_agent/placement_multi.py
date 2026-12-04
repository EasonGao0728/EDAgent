"""Continue a measured placement archive under a fixed multi-objective protocol."""
import copy
from pathlib import Path
import shutil

from .common import read_json, write_json
from .remote_client import placement_trial

WEIGHTS = {'def_hpwl_dbu': .4, 'chain_delay_ns': .3, 'rudy_hot5': .3}


def assess(path, state, trial):
    target = path/'qor'/(trial['slot']+'.json')
    result = read_json(target) if target.exists() else placement_trial({'action':'qor','job_id':trial['job_id']})
    if (result['def_sha256'] != trial['def_sha256'] or result['hpwl_dbu'] != trial['def_hpwl_dbu']
        or result['annotated_path_nets'] != 65 or result['measured_layout_nets'] != 299
        or result['method'] != state.setdefault('qor_method',result['method'])):
        raise ValueError('QoR result does not match the frozen measurement protocol')
    write_json(target,result)
    trial.update(chain_delay_ns=result['chain_delay_ns'],rudy_hot5=result['rudy_hot5'])
    base = state['trials'][0]
    trial['score'] = sum(weight*trial[k]/base[k] for k,weight in WEIGHTS.items())


def continuation(path, parent, rounds, experiment=None):
    from .placement_maker import measured
    if type(rounds) is not int or not 1 <= rounds <= 20 or (path/'campaign.json').exists():
        raise ValueError('Use a fresh continuation directory and 1–20 rounds')
    old = read_json(parent/'campaign.json')
    if not old['stop'] or not all(measured(t) for t in old['trials']):
        raise ValueError('Expected a complete measured predecessor')
    state = copy.deepcopy(old)
    previous = max(t['round'] for t in state['trials'])
    state.update(experiment=experiment or path.name, stop=None, search_metric='multi_qor', weights=WEIGHTS,
                 parent=str(parent.resolve()), inherited=len(state['trials']), first_round=previous+1,
                 max_rounds=previous+rounds, stale=0)
    path.mkdir(parents=True,exist_ok=True)
    for sub in ('receipts','artifacts','patches','audits','contexts','proposals'):
        if (parent/sub).exists():
            shutil.copytree(parent/sub,path/sub,dirs_exist_ok=True)
    for trial in state['trials']:
        assess(path,state,trial)
    write_json(path/'campaign.json',state)
    return state


def pareto(trials):
    rows = [t for t in trials if 'score' in t and t['slot']!='repeat']
    return [a for a in rows if not any(all(b[k]<=a[k] for k in WEIGHTS)
            and any(b[k]<a[k] for k in WEIGHTS) for b in rows)]


def render(path,state):
    rows = state['trials']
    base = rows[0]
    measured = [t for t in rows if 'score' in t and t['slot']!='repeat']
    best = min(measured,key=lambda t:t['score'])
    old = min(rows[:state['inherited']],key=lambda t:t['score'])
    lines = ['# 双 SRAM 布局多指标进化', '', f"已追加 {sum(t['operator']=='mutation' and 'score' in t for t in rows[state['inherited']:])} "
             f"轮。沿用 {state['inherited']} 份历史布局，当前综合最佳为 **{best['slot']}**。"
             f"综合分从原始基线 1.00000、历史最佳 {old['score']:.5f} 变为 {best['score']:.5f}，越小越好。",
             '', '## 指标与实验协议', '',
             '最终 DEF 引脚 HPWL（40%）、指定路径的最大传播延迟（30%）、热点布线需求（30%）分别除以原始基线值后相加。'
             '通过原有布局合法性、宏检查、连通性和重新读入 DEF 验证的候选才能参与排序。原生 iPL 线长保留在原始回执中。',
             '', '延迟取自 OpenSTA、Sky130 TT 1.8 V / 25 °C Liberty，从 req_val 到 buf_out 共 64 级缓冲器。'
             '65 条相关网络以真实引脚位置构造 met2 曼哈顿星形 π 型 RC，沿用 2 ns 时钟，诊断输入转换时间 0.05 ns、输入和输出延迟 0。'
             '这项测量覆盖指定路径。热点需求采用 32×32 等面积网格，将每条网的 HPWL 在包围盒内均匀分布，对需求最高的 52 个格子取均值，单位 µm/µm²。'
             '布线后全芯片 WNS/TNS、实布线拥塞、DRC 和功耗未测。', '',
             '| 版本 | 引脚 HPWL (µm) | 路径延迟 (ns) | 热点需求 | 综合分 | 父代 |',
             '|---|---:|---:|---:|---:|---|']
    for t in rows:
        if 'score' in t:
            lines.append(f"| [{t['slot']}](qor/{t['slot']}.json) | {t['def_hpwl_dbu']/t['units']:,.3f} | "
                         f"{t['chain_delay_ns']:.6f} | {t['rudy_hot5']:.6f} | {t['score']:.5f} | {', '.join(t.get('parents',[]))} |")
    lines += ['', '## 权衡与反馈', '', '非支配版本为 '+', '.join(t['slot'] for t in pareto(rows))+'。']
    for k in WEIGHTS:
        winner=min(measured,key=lambda t:t[k])
        lines.append(f"- {k} 单项最佳为 {winner['slot']}，相对原始基线改善 {(1-winner[k]/base[k])*100:.3f}%。")
    lines += ['', f"综合最佳的指定路径裕量约为 {2-best['chain_delay_ns']:.6f} ns。仅在同一开发设计上评估，当前为研发候选。",
              '', '## 逐轮决策与实测反馈', '',
              '每轮先比较两个父代，评估交叉，再围绕当时的历史精英做单项变异。各版本的反思、待检验假设及决策上下文均已归档。表格中的结论取自测量。', '',
              '| 累计轮次 | 交叉分数 | 变异分数 | 轮后历史精英 | 本轮综合分改善 |', '|---:|---:|---:|---|---:|']
    current=old
    for idx in range(state['inherited'],len(rows)-1,2):
        a,b=rows[idx:idx+2]
        if 'score' not in a or 'score' not in b:
            continue
        previous=current
        current=min((current,a,b),key=lambda t:t['score'])
        lines.append(f"| {a['round']} | [{a['score']:.5f}](proposals/{a['slot']}.json) | "
                     f"[{b['score']:.5f}](proposals/{b['slot']}.json) | {current['slot']} | "
                     f"{(1-current['score']/previous['score'])*100:.3f}% |")
    if (path/'verification.json').exists():
        summary=read_json(path/'verification.json')
        names={'def_hpwl_dbu':'引脚 HPWL','chain_delay_ns':'指定路径延迟','rudy_hot5':'热点需求'}
        highlights=['', '## 结果摘要', '',
                    '| 指标 | 原始基线 | 上轮档案综合最佳 | 本次综合最佳 | 相对原始基线改善 | 相对上轮最佳改善 |',
                    '|---|---:|---:|---:|---:|---:|']
        for k,label in names.items():
            factor=base['units'] if k=='def_hpwl_dbu' else 1
            unit=' (µm)' if k=='def_hpwl_dbu' else ' (ns)' if k=='chain_delay_ns' else ' (µm/µm²)'
            highlights.append(f"| {label}{unit} | {base[k]/factor:,.5f} | {old[k]/factor:,.5f} | "
                              f"{best[k]/factor:,.5f} | {(1-best[k]/base[k])*100:+.3f}% | {(1-best[k]/old[k])*100:+.3f}% |")
        highlights += ['', f"新增 {summary['new_candidates']} 次独立原生执行，全部通过四项布局违规检查、宏几何与连通性检查、独立 DEF 回读。"
                       f"其中 {summary['strict_triple_gain']} 个候选相对原始基线三项均改善。"
                       f"新增候选的宏布局与标准单元布局原生用时中位数 {summary['placement_median_seconds']:.2f} 秒。"
                       f"固定网表的标准单元 LEF 面积为 {summary['cell_area_um2']:.3f} µm²。", '',
                       f"综合最佳使用的策略为 {best['policy']}。X、Y 指标为各轴剩余空间的有符号百分比，"
                       '后两项分别为原动量与平方动量的混合比例和动量上限百分比。'
                       f"[代码差异](patches/{best['slot']}.patch) · [实际 DEF](artifacts/{best['slot']}/iPL_result.def) · "
                       f"[OpenSTA 与 QoR 回执](qor/{best['slot']}.json)", '',
                       '![各轮历史精英相对基线的指标](evolution.png)', '',
                       '[逐候选 CSV](metrics.csv) · [证据核对](verification.json)', '']
        by_slot={t['slot']:t for t in rows}
        mutations=[t for t in rows[state['inherited']:] if t['operator']=='mutation' and 'score' in t]
        def improvement(t):
            return 1-t['score']/by_slot[t['parents'][0]]['score']
        highlights+=['### 单因素变异给出的反馈','']
        for tag,t in [('综合收益最大',max(mutations,key=improvement)),('综合退化最大',min(mutations,key=improvement))]:
            parent=by_slot[t['parents'][0]]
            key,=[k for k in t['policy'] if t['policy'][k]!=parent['policy'][k]]
            delta=', '.join(f"{names[k]} {(1-t[k]/parent[k])*100:+.2f}%" for k in WEIGHTS)
            highlights+=[f"- {tag}的变异为 {t['slot']}。对比 {parent['slot']}，只将 {key} 从 {parent['policy'][key]} "
                         f"调到 {t['policy'][key]}。各项改善率为 {delta}。"]
        contributors='、'.join(sorted({t['author'] for t in rows[state['inherited']:]}))
        highlights+=['', f"本次候选由 {contributors} 生成或选择。复用上次实验的 {state['inherited']} 份实际布局以统一口径重评，"
                     f"新增候选按同一冻结权重完成 {summary['new_rounds']} 轮。生成器进入平台期后扩大参数探索范围，报告中的结论仅采用实测回执。",
                     '']
        lines[3:3]=highlights
    (path/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
