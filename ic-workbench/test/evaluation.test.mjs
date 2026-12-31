import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {evaluationRuns,evaluationReport,toyCases,generalizeRetest,syncReceipts} from '../evaluation.mjs';
import {createServer} from '../server.mjs';

const root=path.dirname(path.dirname(fileURLToPath(import.meta.url)));
if(process.platform!=='win32')process.env.SILICON_PYTHON='python3';

async function makeRun(dir,name){
  const run=path.join(dir,name);
  const job=path.join(run,'algorithm','req_'+'a'.repeat(24));
  await fs.mkdir(job,{recursive:true});
  await fs.writeFile(path.join(job,'job.json'),JSON.stringify({
    request:{request_id:'req_'+'a'.repeat(24),capability_gap:'布局质量'},
    status:'delivered',model_calls:1,code_attempts:1,
    tool_package:{tool_id:'generated_test',source_hash:'abc'}}));
  await fs.writeFile(path.join(job,'response-1.json'),JSON.stringify({
    result:{},usage:{model:'fixture',total_tokens:500}}));
  await fs.writeFile(path.join(job,'validation-1.json'),JSON.stringify({
    execution_ok:true,legal:true,improved:true,elapsed_seconds:0.25,
    generalization_tested:false,
    records:[{legal:true,improved:true,before:{weighted_hpwl:100},after:{weighted_hpwl:90}}]}));
  return run;
}

test('evaluation lists only runs with algorithm jobs, native experiments, tiered evidence, dispatch, or evolution',async()=>{
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'eval-runs-'));
  await makeRun(dir,'run-a');
  await fs.mkdir(path.join(dir,'run-native','decision-experiments'),{recursive:true});
  await fs.mkdir(path.join(dir,'run-archived','native-experiments'),{recursive:true});
  await fs.mkdir(path.join(dir,'run-tiered','tiered-evidence'),{recursive:true});
  await fs.mkdir(path.join(dir,'run-dispatch'),{recursive:true});
  await fs.writeFile(path.join(dir,'run-dispatch','dispatch-report.json'),'{}');
  await fs.mkdir(path.join(dir,'run-evo'),{recursive:true});
  await fs.writeFile(path.join(dir,'run-evo','evolution.json'),'{}');
  await fs.mkdir(path.join(dir,'run-custom-camp'),{recursive:true});
  await fs.writeFile(path.join(dir,'run-custom-camp','campaign.json'),JSON.stringify({case:'tinyram',search_metric:'postroute_ppa',trials:[]}));
  await fs.mkdir(path.join(dir,'run-empty'),{recursive:true});
  const {runs}=await evaluationRuns(dir);
  assert.deepEqual(runs.map(r=>r.id).sort(),['run-a','run-archived','run-custom-camp','run-dispatch','run-evo','run-native','run-tiered']);
});

test('evaluation report aggregates a job in UTF-8, uses read-only cache, and omits advice from an older measurement',async()=>{
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'eval-report-'));
  const run=await makeRun(dir,'run-a');
  await fs.writeFile(path.join(run,'tool-judgment.json'),JSON.stringify({
    status:'completed',report_hash:'older-measurement',summary:'Previous assessment',verdicts:[]
  }));
  const first=await evaluationReport('run-a',dir);
  assert.equal(first.cached,false);
  assert.equal(first.report.schema_version,'tool-evaluation-v2');
  assert.equal(first.report.totals.requests,1);
  assert.equal(first.report.totals.delivered,1);
  assert.equal(first.report.totals.total_tokens,500);
  assert.equal(first.report.requests[0].efficiency.sandbox_seconds,0.25);
  assert.equal(first.report.requests[0].capability_gap,'布局质量');
  assert.equal(first.report.requests[0].cost_effectiveness.best_improvement_ratio,0.1);
  assert.equal(first.judgment,null);
  assert.ok((await fs.stat(path.join(dir,'run-a','tool-evaluation.json'))).isFile());
  const second=await evaluationReport('run-a',dir);
  assert.equal(second.cached,true);
  assert.equal(second.judgment,null);
  assert.equal(second.report.generated_at,first.report.generated_at);
  const refreshed=await evaluationReport('run-a',dir,{refresh:true});
  assert.equal(refreshed.cached,false);
});

test('evaluation refuses path traversal and invalid run ids',async()=>{
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'eval-guard-'));
  await assert.rejects(()=>evaluationReport('..',dir),/invalid run id/);
  await assert.rejects(()=>evaluationReport('a/b',dir),/invalid run id/);
  await assert.rejects(()=>evaluationReport('../outside',dir),/invalid run id/);
});

test('evaluation HTTP endpoints serve the list and reject unknown routes',async()=>{
  const server=createServer();await new Promise(r=>server.listen(0,'127.0.0.1',r));
  const base='http://127.0.0.1:'+server.address().port;
  try{
    const list=await fetch(base+'/api/evaluation');
    assert.equal(list.status,200);
    assert.ok(Array.isArray((await list.json()).runs));
    assert.equal((await fetch(base+'/api/evaluation/a%2Fb')).status,404);
    assert.equal((await fetch(base+'/api/evaluation',{method:'POST'})).status,404);
  }finally{await new Promise(r=>server.close(r));}
});

test('toyCases lists the registered toy snapshots',async()=>{
  const {cases}=await toyCases();
  const ids=cases.map(c=>c.id);
  assert.ok(ids.includes('connected_groups_variant'));
  assert.ok(ids.includes('blocked_channel'));
  for(const c of cases){assert.ok(c.case_id);assert.ok(c.macros>0);}
});

test('generalizeRetest rejects invalid ids, seeds and unregistered cases before any execution',async()=>{
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'eval-retest-guard-'));
  await assert.rejects(()=>generalizeRetest('..','generated_x','connected_groups_variant',dir),/invalid run id/);
  await assert.rejects(()=>generalizeRetest('run-a','../../x','connected_groups_variant',dir),/invalid tool id/);
  await assert.rejects(()=>generalizeRetest('run-a','generated_x','../toy',dir),/invalid case id/);
  await assert.rejects(()=>generalizeRetest('run-a','generated_x','no_such_case',dir),/只能选择登记的 toy 案例/);
  await assert.rejects(()=>generalizeRetest('run-a','generated_x','connected_groups_variant',dir,{seeds:[7,7]}),/不能重复/);
  await assert.rejects(()=>generalizeRetest('run-a','generated_x','connected_groups_variant',dir,{seeds:[]}),/1 到 10 个整数/);
});

test('syncReceipts rejects invalid run and task ids before any execution',async()=>{
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'eval-sync-guard-'));
  const task='remote-'+'a'.repeat(24);
  await assert.rejects(()=>syncReceipts('..',task,dir),/invalid run id/);
  await assert.rejects(()=>syncReceipts('a/b',task,dir),/invalid run id/);
  await assert.rejects(()=>syncReceipts('run-a','../'+task,dir),/invalid task id/);
  await assert.rejects(()=>syncReceipts('run-a','plan-'+'b'.repeat(24),dir),/invalid task id/);
});

test('generalize HTTP endpoint validates input and serves the case list',async()=>{
  const server=createServer();await new Promise(r=>server.listen(0,'127.0.0.1',r));
  const base='http://127.0.0.1:'+server.address().port;
  try{
    const cases=await fetch(base+'/api/evaluation/cases');
    assert.equal(cases.status,200);
    assert.ok((await cases.json()).cases.some(c=>c.id==='connected_groups_variant'));
    const bad=await fetch(base+'/api/evaluation/run-x/generalize',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({tool_id:'generated_x',case_id:'no_such_case'})});
    assert.equal(bad.status,400);
    assert.match((await bad.json()).error,/只能选择登记的 toy 案例/);
    const noJson=await fetch(base+'/api/evaluation/run-x/generalize',{method:'POST',body:'{}'});
    assert.equal(noJson.status,400);
  }finally{await new Promise(r=>server.close(r));}
});

const FIXTURE_SOURCE="def propose_moves(context, budget, rng):\n    candidates=[]\n    step=context.summary()['grid']*5\n    for m in context.macros(budget['target_macro_ids']):\n        for dx,dy in [(step,0),(0,step),(-step,0),(0,-step)]:\n            moves=[{'macro_id':m['id'],'x':m['x']+dx,'y':m['y']+dy}]\n            if context.is_legal(moves):\n                candidates.append((context.hpwl(moves),moves))\n    candidates.sort(key=lambda item:item[0])\n    return [{'moves':item[1]} for item in candidates[:budget['max_candidates']]]\n";
const sha256=s=>createHash('sha256').update(s,'utf8').digest('hex');
const canonical=v=>{
  if(Array.isArray(v))return '['+v.map(canonical).join(',')+']';
  if(v&&typeof v==='object')return '{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}';
  return JSON.stringify(v);
};

test('generalize retest runs a delivered fixture tool in the real sandbox and updates the report',{skip:process.platform!=='win32'},async()=>{
  const runsDir=path.join(path.dirname(root),'runs');
  await fs.mkdir(runsDir,{recursive:true});
  const run=await fs.mkdtemp(path.join(runsDir,'eval-gen-'));
  const name=path.basename(run);
  const rid='req_'+'b'.repeat(24);
  const spec={metric:'weighted_macro_center_hpwl',units:'abstract_units',note:'OFFLINE TEST FIXTURE, not LLM-generated'};
  try{
    const job=path.join(run,'algorithm',rid);
    await fs.mkdir(job,{recursive:true});
    await fs.writeFile(path.join(job,'code.json'),JSON.stringify({description:'OFFLINE TEST FIXTURE, not LLM-generated',source:FIXTURE_SOURCE}));
    await fs.writeFile(path.join(job,'job.json'),JSON.stringify({
      request:{request_id:rid,base_state_id:'0'.repeat(64),metric:'weighted_macro_center_hpwl',units:'abstract_units',target_ids:['a','b'],capability_gap:'node e2e fixture'},
      status:'delivered',model_calls:2,code_attempts:1,model_spec:spec,
      tool_package:{tool_id:'generated_fixture0000000000',version:1,source_hash:sha256(FIXTURE_SOURCE),request_id:rid,
        metric:'weighted_macro_center_hpwl',units:'abstract_units',adapter:'toy',target_ids:['a','b'],
        model_spec_hash:sha256(canonical(spec)),status:'tested_on_request_snapshot',cross_design_reuse_certified:false}}));
    await fs.writeFile(path.join(job,'response-1.json'),JSON.stringify({result:{},usage:{model:'fixture',total_tokens:400}}));
    const server=createServer();await new Promise(r=>server.listen(0,'127.0.0.1',r));
    const base='http://127.0.0.1:'+server.address().port;
    try{
      const res=await fetch(base+`/api/evaluation/${name}/generalize`,{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({tool_id:'generated_fixture0000000000',case_id:'connected_groups_variant'})});
      assert.equal(res.status,200);
      const record=await res.json();
      assert.equal(record.status,'completed');
      assert.equal(record.cross_design_reuse_certified,true);
      assert.equal(record.main_design_changed,false);
      assert.ok((await fs.stat(path.join(job,'generalization-1.json'))).isFile());
      const report=await fetch(base+`/api/evaluation/${name}`);
      assert.equal(report.status,200);
      const {report:agg}=await report.json();
      assert.equal(agg.requests[0].generalization.tested,true);
      assert.equal(agg.requests[0].generalization.cross_design_reuse_certified,true);
    }finally{await new Promise(r=>server.close(r));}
  }finally{await fs.rm(run,{recursive:true,force:true});}
});
