"""Host-side selection from fixed post-route signoff-style reports (single TT view)."""
from collections import Counter
import copy
import csv
from pathlib import Path
import shutil

from .common import read_json,write_json
from .tool_evaluation import assess_placement as assess

from .placement_congestion import routing_congestion
from .placement_evaluation import WEIGHTS, gates, metrics, rank


def prepare(path,parent,rounds,experiment=None,incremental=False):
    if type(rounds)!=int or not 1<=rounds<=20:raise ValueError('Expected 1–20 rounds')
    if (path/'campaign.json').exists():
        state=read_json(path/'campaign.json')
        if state['parent']!=str(parent.resolve()) or state['budget_rounds']!=rounds:raise ValueError('Experiment identity mismatch')
        return state
    old=read_json(parent/'campaign.json')
    if old['stop'] not in ('round_budget','stagnation') or not all(t.get('def_sha256') for t in old['trials']):
        raise ValueError('Expected a completed, measured parent')
    state=copy.deepcopy(old)
    last=max(t['round'] for t in state['trials'])
    state.update(search_metric='postroute_ppa',weights=WEIGHTS,parent=str(parent.resolve()),experiment=experiment or path.name,
                 first_round=last+1,max_rounds=last+rounds,budget_rounds=rounds,inherited=len(state['trials']),stop=None)
    if old.get('search_metric')=='multi_qor':
        state['proxy_winner']=min(old['trials'],key=lambda t:t['score'])['slot']
    path.mkdir(parents=True,exist_ok=True)
    priority=['baseline','repeat',state.get('proxy_winner'),'seed-standard']
    ordered=sorted(state['trials'],key=lambda t:priority.index(t['slot']) if t['slot'] in priority else 10)
    for index,t in enumerate(ordered):
        cached=(path/'postroute'/(t['slot']+'.json')).exists()
        if not cached and old['search_metric']=='postroute_ppa':
            (path/'postroute').mkdir(exist_ok=True)
            shutil.copyfile(parent/'postroute'/(t['slot']+'.json'),path/'postroute'/(t['slot']+'.json'))
        done=assess(path,state,t,wait=not incremental,evidence_root=parent)
        if t['status'] in ('lost','cancelled','failed'):
            raise ValueError(f"Archive qualification failed for {t['slot']}: {t.get('error')}")
        if not done or (incremental and not cached and index+1<len(ordered)):
            return {'action':'continue_ppa','completed_archive':index+int(done),'total_archive':len(ordered),
                    'job_id':t['job_id'],'slot':t['slot']}
        if not incremental:print(t['slot'],t['ppa']['drc_count'],round(t['score'],4),flush=True)
    if (parent/'routing-congestion.json').exists():
        shutil.copyfile(parent/'routing-congestion.json',path/'routing-congestion.json')
    for name in ('artifacts','receipts','audits','patches'):
        shutil.copytree(parent/name,path/name,dirs_exist_ok=True)
    write_json(path/'campaign.json',state)
    return state


def report(path,s):
    rows=[t for t in s['trials'] if t.get('ppa')]
    if not rows:
        (path/'report.md').write_text('# 双 SRAM 布局的布线后 PPA、QoR 与 DRC\n\n等待基线测量。\n',encoding='utf-8')
        return
    base=rows[0];best=min(rows,key=rank)
    history=rows[:s['inherited']]
    source_best=min(history or [base],key=rank)
    previous=s.get('proxy_winner')
    if history and not previous and s.get('parent'):
        parent=read_json(Path(s['parent'])/'campaign.json')
        if parent.get('search_metric')=='multi_qor':
            previous=min(parent['trials'],key=lambda t:t['score'])['slot']
    prior=next((t for t in history if t['slot']==previous),None)
    columns=[('原始基线',base)]
    if prior:columns.append(('原代理分冠军 '+prior['slot'],prior))
    if history:columns.append(('历史档案按新指标首选 '+source_best['slot'],source_best))
    columns.append(('本次首选 '+best['slot'],best))
    new=[t for t in rows[s['inherited']:] if t['operator'] in ('crossover','mutation')]
    rounds=sum(t['operator']=='mutation' for t in new)
    labels=[('power_mw','总功耗 mW'),('internal_mw','内部功耗 mW'),('switching_mw','开关功耗 mW'),('leakage_mw','漏电功耗 mW'),
            ('setup_wns','Setup WNS ns'),('setup_tns','Setup TNS ns'),('setup_violating_paths','Setup 违规路径'),
            ('setup_paths','Setup 分析路径'),('hold_wns','Hold WNS ns'),('hold_tns','Hold TNS ns'),('hold_violating_paths','Hold 违规路径'),('hold_paths','Hold 分析路径'),
            ('area_std_um2','标准单元面积 µm²'),('area_macro_um2','宏面积 µm²'),('cell_area_um2','实例总面积 µm²'),('die_area_um2','Die 面积 µm²'),
            ('wire_um','已布线总长 µm'),('vias','过孔数'),('max_tran','转换时间违规网数'),('max_cap','电容违规网数'),('max_fanout','扇出违规网数'),
            ('grid_off_macros','原始 DEF 偏格宏数'),('drc_count','详细布线 DRC 标记数'),('routed_nets','有实际布线的普通网络数'),
            ('route_nets','待布普通网络数'),('engine_errors','工具错误数')]
    lines=['# 双 SRAM 布局的布线后 PPA、QoR 与 DRC', '',
           f"Sky130 双 SRAM 案例，64 个标准单元。按同一协议复测 {len(history)} 份历史布局；新增 {rounds}/{s['budget_rounds']} 个完整交叉与变异轮次，已测 {len(new)} 个新子代。当前首选 **{best['slot']}**。",
           '', '| 指标 | '+' | '.join(name for name,t in columns)+' |','|---|'+'---:|'*len(columns)]
    for k,label in labels:
        lines.append('| '+label+' | '+' | '.join(f"{t['ppa'][k]:,.5f}".rstrip('0').rstrip('.') for name,t in columns)+' |')
    lines+=['| 普通网连通检查 | '+' | '.join('通过' if t['ppa']['connectivity_clean'] else '存在问题' for name,t in columns)+' |',
            '| 综合分（越小越好） | '+' | '.join(f"{t['score']:.5f}" for name,t in columns)+' |']
    congestion=(routing_congestion(path,rows) if s.get('stop')=='round_budget' and rounds==s['budget_rounds']
                else read_json(path/'routing-congestion.json') if (path/'routing-congestion.json').exists() else {})
    if all(t['slot'] in congestion for name,t in columns):
        for key,label in [('overflow_h_pct','全局布线 H overflow %'),('overflow_v_pct','全局布线 V overflow %'),
                          ('max_hotspot','含阻挡区的最差层 max hotspot（NanoRoute 原始值）')]:
            lines.append('| '+label+' | '+' | '.join(f"{congestion[t['slot']][key]:.2f}" for name,t in columns)+' |')
    bm=base['ppa'];m=best['ppa']
    policy=best['policy']
    lines+=['','## 选择结果','',
            f"首选相对原始基线的功耗变化为 {m['power_mw']-bm['power_mw']:+.4f} mW，"
            f"setup WNS {m['setup_wns']-bm['setup_wns']:+.3f} ns，setup TNS {m['setup_tns']-bm['setup_tns']:+.3f} ns，"
            f"实际布线 {m['wire_um']-bm['wire_um']:+,} µm，布线 DRC 标记 {m['drc_count']-bm['drc_count']:+d} 个。"
            f"固定网表有两个 SRAM 宏与 64 个标准单元，布局算子改变坐标，实例面积固定。",
            '',f"布局策略为宏组 X / Y 平移各取剩余行程的 {policy['macro_x']}% / {policy['macro_y']}%，"
            f"标准单元 Nesterov 动量曲线混合比例 {policy['momentum_curve']}%，动量上限 {policy['momentum_cap']}%。"
            f"[实际布局 DEF](artifacts/{best['slot']}/iPL_result.def)",
            '',f"共 {sum(not any(gates(t)) for t in rows)}/{len(rows)} 份回执通过全部优先条件。"
            f"实验按 {s['budget_rounds']} 轮预算运行。只有一个开发设计、一个 TT 分析角，本次保留为研发候选。"]
    rep=next((t for t in rows if t['slot']=='repeat'),None)
    if rep:
        differing=[key for key in bm if bm[key]!=rep['ppa'][key]]
        lines+=['','独立重复运行与基线全部表列测量一致。' if not differing else '重复测量存在差异的字段为 '+', '.join(differing)+'。']
    qualified=[t for t in rows if not any(gates(t))]
    if qualified:
        lines+=['','### 通过连通、布线 DRC、原始网格和 hold 检查的候选','',
                '| 选择侧重 | 版本 | 功耗 mW | Setup WNS ns | Setup TNS ns | 实际布线 µm | 电容 / 转换违规网 |',
                '|---|---|---:|---:|---:|---:|---:|']
        for key,name in [('power_mw','最低功耗'),('setup_wns_deficit','最小最差路径缺口'),('setup_tns_deficit','最小累计时序缺口'),('wire_um','最短实际布线')]:
            t=min(qualified,key=lambda t:(t['ppa'][key],t['score']))
            v=t['ppa']
            lines.append(f"| {name} | [{t['slot']}](postroute/{t['slot']}.json) | {v['power_mw']:.4f} | "
                         f"{v['setup_wns']:.3f} | {v['setup_tns']:.3f} | {v['wire_um']:,} | {v['max_cap']} / {v['max_tran']} |")
    if new and history:
        if gates(best)==gates(source_best):
            gain=(1-best['score']/source_best['score'])*100
            lines+=['',f"与按相同指标重排后的历史首选相比，本轮搜索使综合分从 {source_best['score']:.5f} 变为 {best['score']:.5f}，改善 {gain:.3f}%。"]
        else:
            lines+=['','新首选优先改善了硬条件。依据排序顺序，硬条件的改善先于综合分。']
    if m['setup_tns']<0 or m['drv_nets_sum']:
        lines+=['',f"首选仍有 {m['setup_violating_paths']} 条 setup 违规路径、{m['max_cap']} 条电容违规网和 {m['max_tran']} 条转换时间违规网。"]
    marker_types=Counter()
    for t in rows:marker_types.update(t['ppa']['drc_types'])
    if marker_types:
        lines+=['','全部详细布线回执中的 DRC 标记分类为 '+', '.join(f'{key} × {n}' for key,n in marker_types.most_common())+'。']
    lines+=['','## 测量口径与决策规则','',
        '使用相同 Innovus 20.10 流程，只读入各版本的 iEDA 放置坐标，运行普通网络详细布线、提取 RC、setup/hold STA、无矢量功耗分析和 verify_drc。'
        '全部测量使用同一 Sky130 TT 1.8 V / 25 °C、2 ns 理想时钟。对所有非时钟输入和所有输出补充用于设计间比较的 0.4 ns 最大、0 ns 最小 IO 延迟，非时钟输入转换时间 0.05 ns。'
        '功耗按统一的主输入活动率 0.1 与 2 ns 周期传播，无实测活动文件。RC 使用 postRoute low 提取、无专用 cap table。'
        '该网表的 reg2reg 分组为 N/A，表中采用全部已分析路径。', '',
        '保留原始偏格宏数。仅在下游评估副本中将两个宏各轴就近取整至 5 nm 工艺网格，单轴最多移动 2 nm。检查详细布线输出的 66 个实例位置、朝向及 master 与该副本一致。'
        'SRAM Liberty 总线为升序；导入时逐位显式连接，逐版比对 299 条网的全部 674 个引脚关联和 236 个 IO 的绝对金属矩形。'
        '技术 LEF 增加无通孔引用的井层与 li1 之间的解析器占位 CUT，信号布线层与其规则沿用原 LEF。'
        'DRC 使用 LEF 抽象的信号布线检查。SRAM 部分引脚缺少天线面积属性，部分天线规则覆盖不完整。供电网、CTS、宏内部及晶圆厂全 GDS 签核在本实验范围之外。', '',
        '先按引擎错误、普通网连通、未布完网络、DRC 数、原始宏偏格数、hold TNS 缺口依序过滤/排序。'
        '相同条件下比较相对原始基线的归一化加权分。总功耗权重为 25%，setup WNS 缺口 25%，setup TNS 缺口 20%，实例面积 10%，实际线长 10%，电容、转换时间和扇出违规网数之和 10%。'
        '同一网可同时违反两种电气约束。setup 未收敛的候选只作研发比较。','',
        '[全体候选逐项 CSV](metrics.csv) · [首选原始时序、功耗与 DRC 回执](postroute/'+best['slot']+'.json) · [首选源码补丁](patches/'+best['slot']+'.patch)','',
        '## 各轮反馈','', '| 轮次 | 交叉（分数 / DRC / 偏格宏） | 变异（分数 / DRC / 偏格宏） | 轮末首选 | 首选功耗 mW | 首选 WNS ns | 首选 TNS ns |',
        '|---:|---|---|---|---:|---:|---:|']
    elite=source_best
    for i in range(0,len(new)-1,2):
        pair=new[i:i+2];elite=min([elite,*pair],key=rank)
        lines.append(f"| {pair[0]['round']} | "+' | '.join(f"[{t['slot']}](postroute/{t['slot']}.json) · {t['score']:.4f} / {t['ppa']['drc_count']} / {t['ppa']['grid_off_macros']}" for t in pair)+
                     f" | {elite['slot']} | {elite['ppa']['power_mw']:.4f} | {elite['ppa']['setup_wns']:.3f} | {elite['ppa']['setup_tns']:.3f} |")
    if new:
        lines+=['','每轮的短期反思、长期反思、父代和待检验假设可在[提案记录](proposals/)与[完整谱系](campaign.json)中核对。']
    if congestion:
        lines+=['','[全局布线拥塞原始行与逐版日志指纹](routing-congestion.json)。H/V overflow 采用工具输出的百分比精度。含阻挡区的单层热点单独记录。']
    if (path/'verification.json').exists():
        lines+=['','[完成后的逐版证据与谱系核验](verification.json) · [核验脚本](verify_run.py)']
    if (path/'ppa-tradeoffs.png').exists():
        lines+=['','![功耗与 setup 时序的权衡，以及新增轮次的综合分](ppa-tradeoffs.png)']
    (path/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    keys=list(base['ppa'])
    with (path/'metrics.csv').open('w',encoding='utf-8-sig',newline='') as f:
        route_keys=['overflow_h_pct','overflow_v_pct','worst_hotspot_layer','max_hotspot','hotspot_total_layer','max_layer_total_hotspot']
        w=csv.DictWriter(f,['slot','job','score',*keys,*route_keys]);w.writeheader()
        for t in rows:
            extra=congestion.get(t['slot'],{})
            w.writerow(dict(slot=t['slot'],job=t['job_id'],score=t['score'],**t['ppa'],**{k:extra.get(k) for k in route_keys}))
