"""Local model-guided crossover and mutation for the bounded placement operators."""
from dataclasses import asdict
import itertools
import random
import time

from .common import read_json, write_json
from .placement_maker import context, operate
from .placement_policy import Policy
from .providers import OllamaProvider


def options(state, ctx):
    keys = list(asdict(Policy()))
    limits = [(-100,100),(-100,100),(0,100),(1,100)]
    rng = random.Random(ctx['round']*2+(ctx['action']=='mutation'))
    used = {tuple(t['policy'][k] for k in keys) for t in state['trials']}
    parents = [tuple(t['policy'][k] for k in keys) for t in ctx['parents']]
    elite = parents[0]
    pool = set()
    def add(values):
        p=tuple(max(lo,min(hi,round(v))) for v,(lo,hi) in zip(values,limits))
        if p not in used:
            pool.add(p)
    if ctx['action']=='crossover':
        second = parents[1]
        for row in itertools.product(*zip(elite,second)):
            add(row)
        for blend in (-.5,-.25,.25,.5,.75,1.25,1.5):
            add([a+(b-a)*blend for a,b in zip(elite,second)])
        for i in range(4):
            for step in (-25,15,35):
                row=[elite[j] if j%2==i%2 else second[j] for j in range(4)]
                row[i]+=step
                add(row)
    else:
        for i in range(4):
            for step in (-45,-20,-8,-3,3,8,20,45):
                row=list(elite)
                row[i]+=step
                add(row)
    pool=sorted(pool)
    if not pool:
        raise ValueError('No new placement proposal')
    # Offer diverse candidates for all four knobs, including interpolation and extrapolation.
    rng.shuffle(pool)
    selected=[]
    if ctx['action']=='mutation':
        for i in range(4):
            selected.extend([p for p in pool if p[i]!=elite[i]][:3])
    else:
        selected=pool[:12]
    # After three full rounds with <0.1% net improvement, spend one batch on
    # under-sampled coordinates. Keep the scoring protocol and parents fixed.
    history=[t for t in state['trials'] if 'score' in t]
    before=[t for t in history if t['round']<ctx['round']-3]
    if before and state.get('search_metric')=='postroute_ppa':
        from .placement_ppa import gates,rank
        current=min(history,key=rank)
        reference=min(before,key=rank)
        stalled=gates(current)==gates(reference) and current['score']>=.999*reference['score']
    else:
        stalled=bool(before) and min(t['score'] for t in history)>=.999*min(t['score'] for t in before)
    if stalled:
        def distance(point):
            return min(sum(((a-b)/(hi-lo))**2 for a,b,(lo,hi) in zip(point,other,limits)) for other in used)
        selected=sorted(pool,key=distance,reverse=True)[:8]
    if state.get('search_metric')=='postroute_ppa':
        # Preserve measured manufacturing-grid eligibility when recombining axes.
        good=[{t['policy'][keys[i]] for t in history if all(b[i]%5==0 for b in t['boxes'])} for i in (0,1)]
        legal=[q for q in pool if q[0] in good[0] and q[1] in good[1]]
        for x in sorted(good[0]):
            for y in sorted(good[1]):
                q=(x,y,*elite[2:])
                if q not in used and (ctx['action']=='crossover' or sum(a!=b for a,b in zip(q,elite))==1):
                    legal.append(q)
        rng.shuffle(legal)
        selected=list(dict.fromkeys([*legal[:9],*selected]))[:12]
    return [dict(zip(keys,p)) for p in selected]


def evolve(path, model='qwen3.5:4b'):
    provider=OllamaProvider(model)
    while True:
        state=read_json(path/'campaign.json')
        ctx=context(state)
        if ctx['action']=='finished':
            return ctx
        if ctx['action'] in ('seed','sync'):
            operate(path,'sync')
            time.sleep(2)
            continue
        if state.get('search_metric') not in ('multi_qor','postroute_ppa') or ctx['action'] not in ('mutation','crossover'):
            raise ValueError('Expected a running multi-objective continuation')
        choices=options(state,ctx)
        def facts(t):
            if state.get('search_metric')=='postroute_ppa':
                m=t['ppa']
                return {'slot':t['slot'],'policy':t['policy'],'score':round(t['score'],5),
                        **{k:m[k] for k in ('power_mw','setup_wns','setup_tns','hold_tns','cell_area_um2',
                                             'wire_um','drc_count','grid_off_macros','drv_nets_sum')}}
            return {k:t.get(k) for k in ('slot','policy','def_hpwl_dbu','chain_delay_ns','rudy_hot5','score')}
        prompt={'operator':ctx['action'], 'round':ctx['round'], 'parents':[facts(t) for t in ctx['parents']],
                'previous_long':ctx['previous_long_reflection'], 'latest_reflection':state['trials'][-1].get('reflection',''),
                'recent':[facts(t) for t in state['trials'][-4:]],'baseline':facts(state['trials'][0]),
                'alternatives':dict(enumerate(choices)), 'weight':state['weights']}
        schema={'type':'object','properties':{'choice':{'type':'integer','enum':list(range(len(choices)))},
                'reflection':{'type':'string'},'hypothesis':{'type':'string'}},
                'required':['choice','reflection','hypothesis'],'additionalProperties':False}
        system=('你是布局算法研发者。按 baseline 归一化，三项都越低越好。macro_x/y 为剩余空间百分比，另外两项是标准单元动量参数。'
                '从 alternatives 选一个未测试的版本。交叉时比较两个实测父代，变异时综合上一条长期反思、本轮交叉的实际反馈，'
                '只改精英的一个域。探索未测试的方向，尤其避免持续只变动一个参数。中文各写一句反思和可证伪的假设。'
                'rudy_hot5 是布线需求，不是温度。评语只讨论实测的 HPWL、路径延迟、布线需求和综合分，'
                '不讨论功耗或面积，不把新候选预期写成事实。')
        if state.get('search_metric')=='postroute_ppa':
            system=('你是布局算法研发者。使用详细布线后的实测回执。先比较 DRC，然后原始宏偏格数、hold 缺口，最后综合分越小越好。'
                    '功耗是 mW，setup/hold 为 ns，负裕量越接近零越好。实例面积固定。比较实测父代，结合上一轮长期记忆、最近回执做交叉或精英变异。'
                    '从 alternatives 选一个新版本，中文分别写一句短期或长期反思及待检验假设。不要虚构测量或签核。')
        row,usage=provider.generate(system,prompt,schema,ctx['round'])
        pick=row['choice']
        if type(pick) is not int or pick not in range(len(choices)):
            raise ValueError('Bad proposal selection')
        row.update(policy=choices[pick],author=model,context_id=ctx['context_id'])
        slot=f"r{ctx['round']}-{ctx['action']}"
        write_json(path/'proposals'/(slot+'.json'),{**row,'alternatives':choices,'usage':usage})
        operate(path,'submit',proposal=row)
        print(slot,choices[pick],flush=True)
