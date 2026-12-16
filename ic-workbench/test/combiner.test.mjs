import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import {existsSync} from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import {AgentHub} from '../agent-runtime.mjs';
import {root} from '../../dsh/runtime.mjs';
import {taskRun} from '../../dsh/main-task-tools.mjs';
import {selectionFolder,visibleToolNames} from '../../dsh/tool-library.mjs';

async function session(t,adapter){
  const directory=await fs.mkdtemp(path.join(os.tmpdir(),'combiner-'));
  const hub=await new AgentHub({directory,adapter}).init();
  const {id}=await hub.create(),s=hub.session(id);
  const task=taskRun(hub.agent(s)),run=path.dirname(task);
  t.after(async()=>{
    // Only remove the fresh session created by this test.
    assert.equal(path.dirname(run),path.join(root,'runs'));
    assert.match(path.basename(run),/^dsh-desktop-[a-f0-9]{16}$/);
    for(const folder of [selectionFolder(task),run,directory]){
      await fs.rm(folder,{recursive:true,force:true});
    }
  });
  return {hub,s,task,run};
}

const call=(name,args,id=name)=>({type:'tool-call',name,id,arguments:JSON.stringify(args)});
const request={reason:'offline comparison',algorithms:['neighbor_v1','swap_v1'],total_budget:40};

test('combiner requires a loaded card, a toy snapshot and an independent teaching session',async t=>{
  const {hub,s,task}=await session(t);
  const combine=call('mp_combine',{...request,state_id:'unknown'});
  assert.ok(!(await visibleToolNames(task)).has('mp_combine'));
  await assert.rejects(hub.execute(s,combine),/toy-combination/);
  const found=await hub.execute(s,call('mp_tools_search',{query:'教学宏布局 多算法组合择优',stage:'optimization'}));
  assert.ok(found.candidates.some(c=>c.id==='toy-combination'&&c.execution==='local'));
  assert.ok((await visibleToolNames(task)).has('mp_combine'));
  await assert.rejects(hub.execute(s,combine),/mp_start/);
  for(const design of [{inputPackage:'tinyram'},{task:{state_id:'native'}},{qualification:{run:'native'}},
                       {messages:[{role:'user',content:[{type:'file'}]}]}]){
    await assert.rejects(hub.execute({...s,...design},combine),/独立教学/);
  }
});

// The desktop bridge launches the Windows project interpreter. Only the model
// decisions are scripted. The context, tool dispatch and evaluator are real.
const missingRuntime=!existsSync(path.join(root,'.venv-agent/Scripts/python.exe'));
for(const [caseId,before,after,winner,spent,relay] of [
  ['connected_groups',2145,2037,'swap_v1',40],
  ['blocked_channel',1157,1107,'neighbor_v1',30],
  ['connected_groups',2145,1945,null,40,{rounds:1,algorithms:['neighbor_v1','swap_v1']}],
  ['blocked_channel',1157,928,null,40,{rounds:2,algorithms:['swap_v1','neighbor_v1']}]
]){
  test('workbench loop replays '+caseId+(relay?' in relay mode':' in independent mode'),
    {skip:missingRuntime?'Windows desktop Python environment required':false},async t=>{
      let step=0, parent, result;
      const adapter={async *stream({tools,messages}){
        const names=tools.map(tool=>tool.name);
        const last=messages.findLast(m=>m.role==='tool');
        const value=last&&JSON.parse(last.content[0].text);
        let block;
        switch(++step){
          case 1:
            assert.ok(!names.includes('mp_combine'));
            block=call('mp_tools_load',{ids:['toy-combination']});
            break;
          case 2:
            assert.ok(names.includes('mp_combine')&&names.includes('mp_start'));
            block=call('mp_start',{case_id:caseId});
            break;
          case 3:
            assert.equal(value.metrics.weighted_hpwl,before);
            parent=value.state_id;
            block=call('mp_combine',{...request,state_id:parent,order:'guided',seed:7,
              ...(relay?{mode:'relay',...relay}:{})});
            break;
          case 4:
            result=value;
            assert.equal(result.parent_state_id,parent);
            if(relay){
              assert.equal(result.mode,'relay');
              assert.equal(result.accepted,true);
              assert.equal(result.remaining_evaluations,160-spent);
              assert.deepEqual(result.accepted_path,Array(relay.rounds).fill(relay.algorithms).flat());
              let previous=parent;
              for(const stage of result.stages){
                assert.equal(stage.parent_state_id,previous);
                previous=stage.state_id;
              }
              assert.equal(result.state_id,previous);
            }else assert.equal(result.winner,winner);
            assert.equal(result.evaluated,spent);
            assert.equal(result.after.weighted_hpwl,after);
            assert.equal(result.after.stage,'toy_macro_center_proxy');
            block=call('mp_finish',{state_id:result.state_id,reason:'done',query:'',tool_id:'',offset:0,limit:1});
            break;
          case 5:
            assert.equal(value.best.weighted_hpwl,after);
            assert.equal(value.goal_certified,false);
            block={type:'text',text:'教学布局加权 HPWL '+after};
            break;
          default: assert.fail('unexpected model step');
        }
        yield {type:'block-end',block};
      }};
      const {hub,s,run}=await session(t,adapter);
      const goal=relay?'按 '+relay.algorithms.join(' → ')+' 接力 '+relay.rounds+' 轮':'比较移动和交换';
      s.messages.push({role:'user',content:[{type:'text',text:'在教学案例 '+caseId+' '+goal+'，总预算 40 次。'}]});
      await hub.loop(s,new AbortController().signal);
      assert.equal(step,5);
      assert.equal(s.status.phase,'completed');
      const saved=JSON.parse(await fs.readFile(path.join(run,'checkpoint.json'),'utf8'));
      assert.equal(saved.counts.evaluations,spent);
      assert.equal(saved.receipts.mp_combine.result.state_id,result.state_id);
      assert.equal(saved.status,'stopped_with_best');
    });
}
