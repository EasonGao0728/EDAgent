import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer} from '../server.mjs';
import {available} from '../evaluation-lab.mjs';
import {allGraph, reflectionMarkup} from '../public/lineage.js';

test('evaluation links open the human dispatcher and viewing a run cannot start one',async()=>{
  const server=createServer();
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const base='http://127.0.0.1:'+server.address().port;
  try {
    const old=await fetch(base+'/?evaluation=test-fixture&candidate=seed',{redirect:'manual'});
    assert.equal(old.status,302);
    assert.equal(old.headers.get('location'),'/evaluation?evaluation=test-fixture&candidate=seed');
    const page=await fetch(base+'/evaluation');
    assert.match(await page.text(),/全流程调度[\s\S]+测评报告[\s\S]+分层评测与泛化[\s\S]+算法演化/);
    const evo=await fetch(base+'/evolution');
    assert.match(await evo.text(),/演化任务[\s\S]+跨任务经验[\s\S]+历史演化谱系/);
    const previous=await fetch(base+'/evaluation?view=maker&evaluation=history&candidate=r2-mutation',{redirect:'manual'});
    assert.equal(previous.headers.get('location'),'/evolution/archive?evaluation=history&candidate=r2-mutation');
    assert.equal((await fetch(base+'/api/lab/evolution/evolution-'+'f'.repeat(32)+'/resume')).status,404);
    const wrongMethod=await fetch(base+'/api/lab/runs/dispatch-'+'f'.repeat(32)+'/resume');
    assert.equal(wrongMethod.status,404);
    const crossOrigin=await fetch(base+'/api/lab/runs',{method:'POST',headers:{Origin:'https://other.invalid'}});
    assert.equal(crossOrigin.status,403);
    const bad=await fetch(base+'/api/lab/runs',{method:'POST',headers:{'Content-Type':'application/json'},body:'{"id":"unknown"}'});
    assert.equal(bad.status,400);
  } finally {await new Promise(resolve=>server.close(resolve));}
});

test('overview shows a carried elite and reflection displays the original text safely',()=>{
  const history={rounds:[{round:0,slots:['baseline'],after:'baseline'},
    {round:1,slots:['r1-crossover'],after:'r1-crossover'},
    {round:2,slots:['r2-mutation'],after:'r1-crossover'}],
    nodes:[{slot:'baseline',operator:'seed',parents:[]},{slot:'r1-crossover',operator:'crossover',parents:['baseline']},
      {slot:'r2-mutation',operator:'mutation',parents:['r1-crossover']}]};
  const graph=allGraph(history,'r1-crossover');
  assert.match(graph,/沿用精英/);
  assert.match(graph,/data-node="r2-mutation"/);
  const memo=reflectionMarkup({mutation:{reflection:'compare A < B',parents:['r1-crossover'],source:'campaign.json'}});
  assert.match(memo,/compare A &lt; B/);
  assert.match(memo,/本轮未留存该阶段记录/);
});

test('dual SRAM can use its own live worker when the separate full-backend probe times out',()=>{
  const p={case:'sky130_sram_pair',native_online:true,stages:[{tools:[{available:true}]}]};
  assert.equal(available(p,{online:false}),true);
  assert.equal(available({...p,stages:[{tools:[{available:false}]}]},{online:true}),false);
  assert.equal(available({case:'tinyram'},{online:true,runnable_cases:[]}),false);
});
