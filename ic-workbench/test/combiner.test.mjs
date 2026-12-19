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
for(const [caseId,before,after,winner,spent,options] of [
  ['connected_groups',2145,2037,'swap_v1',40],
  ['blocked_channel',1157,1107,'neighbor_v1',30],
  ['connected_groups',2145,1945,null,40,{mode:'relay',rounds:1,algorithms:['neighbor_v1','swap_v1']}],
  ['blocked_channel',1157,928,null,40,{mode:'relay',rounds:2,algorithms:['swap_v1','neighbor_v1']}],
  ['connected_groups',2145,1090,null,40,{mode:'adaptive'}],
  ['blocked_channel',1157,779,null,40,{mode:'adaptive'}],
  ['connected_groups',2145,950,null,40,{mode:'adaptive',policy:'budget_aware'}],
  ['blocked_channel',1157,734,null,40,{mode:'adaptive',policy:'budget_aware'}],
  ['coupled_rows',3456,3036,null,40,{mode:'regional',region_size:2}],
  ['coupled_rows',3456,2316,null,40,{mode:'regional',region_size:2,region_policy:'gain'}],
  ['blocked_channel',1157,465,null,32,{mode:'regional',region_policy:'gain'}],
  ['blocked_channel',1157,639,null,40,{mode:'regional'}]
]){
  const mode=options?.mode??'independent';
  const limited=options?.policy==='budget_aware';
  const gain=options?.region_policy==='gain';
  test('workbench loop replays '+caseId+' in '+(options?.region_policy??options?.policy??mode)+' mode',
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
            block=call('mp_combine',{...request,state_id:parent,order:'guided',seed:7,...options});
            break;
          case 4:
            result=value;
            assert.equal(result.parent_state_id,parent);
            if(mode==='regional'){
              assert.equal(result.mode,mode);
              assert.equal(result.version,gain?'0.4.1':'0.4');
              assert.equal(Object.keys(result.regions).length,2);
              assert.equal(result.couplings.length,1);
              assert.equal(result.remaining_evaluations,160-spent);
              assert.equal(result.stages.reduce((sum,s)=>sum+s.evaluated,0),spent);
              if(!gain||caseId==='coupled_rows')assert.ok(result.joint_accepted>0);
              assert.ok(!('attempts' in result.stages[0]));
              if(gain){
                assert.equal(result.region_policy,'gain');
                assert.equal(result.joint_rule,'local_first');
                assert.equal(result.joint_evaluated,caseId==='coupled_rows'?7:3);
                assert.equal(result.joint_accepted,caseId==='coupled_rows'?7:0);
                assert.equal(result.stages.length,spent);
                assert.equal(result.stop_reason,spent<40?'no_projected_gain':'evaluation_budget');
                assert.ok(result.generated>spent);
              }else if(caseId==='coupled_rows')assert.ok(result.local_only_rejected>0);
            }else if(mode==='adaptive'){
              assert.equal(result.mode,mode);
              assert.equal(result.tool_version,'0.4.1');
              assert.equal(result.policy,options?.policy??'adaptive');
              assert.equal(result.remaining_evaluations,160-spent);
              assert.equal(result.stages.reduce((sum,s)=>sum+s.evaluated,0),spent);
              assert.equal(result.stages.at(-1).after_weighted_hpwl,after);
              const moves=caseId==='blocked_channel'?(limited?28:22):(limited?34:30);
              assert.deepEqual(result.evaluations_by_algorithm,{neighbor_v1:moves,swap_v1:spent-moves});
              assert.equal(result.stages[0].algorithm,result.probe_order[0]);
              assert.ok(result.stages.some(s=>s.reason===(limited?'budget_score':'discounted_score')));
              assert.ok(result.stages.every(s=>s.reason!=='budget_probe'||s.evaluated<=2));
              assert.ok(!('scores' in result.stages[2]));
            }else if(mode==='relay'){
              assert.equal(result.mode,'relay');
              assert.equal(result.accepted,true);
              assert.equal(result.remaining_evaluations,160-spent);
              assert.deepEqual(result.accepted_path,Array(options.rounds).fill(options.algorithms).flat());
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
      const goal=mode==='relay'?'按 '+options.algorithms.join(' → ')+' 接力 '+options.rounds+' 轮':
        gain?'按预计收益协调耦合邻区':mode==='regional'?'按连接分区并协调耦合邻区':limited?'用 V0.3.1 自适应调度并限制探索预算':
        mode==='adaptive'?'自适应调度移动和交换':'比较移动和交换';
      s.messages.push({role:'user',content:[{type:'text',text:'在教学案例 '+caseId+' '+goal+'，总预算 40 次。'}]});
      await hub.loop(s,new AbortController().signal);
      assert.equal(step,5);
      assert.equal(s.status.phase,'completed');
      const saved=JSON.parse(await fs.readFile(path.join(run,'checkpoint.json'),'utf8'));
      assert.equal(saved.counts.evaluations,spent);
      assert.equal(saved.receipts.mp_combine.result.state_id,result.state_id);
      if(mode==='regional'){
        const full=saved.receipts.mp_combine.result;
        assert.ok(full.stages[0].attempts.length);
        assert.ok(full.couplings[0].endpoints.length);
        assert.equal(full.stages.at(-1).state_id,result.state_id);
        if(gain)assert.ok(full.stages.every(s=>s.projected_gain>0));
      }
      if(mode==='adaptive'){
        const full=saved.receipts.mp_combine.result.stages;
        assert.equal(full.length,result.stages.length);
        assert.ok(full[2].scores[full[2].algorithm].bonus>0);
        assert.equal(full.at(-1).state_id,result.state_id);
      }
      assert.equal(saved.status,'stopped_with_best');
    });
}
