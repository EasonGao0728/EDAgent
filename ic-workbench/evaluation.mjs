import fs from 'node:fs/promises';
import path from 'node:path';
import {createHash} from 'node:crypto';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';

const here=path.dirname(fileURLToPath(import.meta.url));
const root=path.dirname(here);
const runsRoot=path.join(root,'runs');
const python=()=>process.env.SILICON_PYTHON||(process.platform==='win32'?path.join(root,'.venv-agent','Scripts','python.exe'):'python3');
const RUN_ID=/^[A-Za-z0-9_.-]+$/;
const EXPECTED_SCHEMA='tool-evaluation-v2';

const SCRIPT=`import json,sys
from pathlib import Path
from macro_agent.tool_evaluation import evaluate_run,report_hash
run=Path(sys.argv[1])
report=evaluate_run(run)
judgment=None
p=run/'tool-judgment.json'
if p.exists():
    stored=json.loads(p.read_text(encoding='utf-8'))
    if stored.get('report_hash')==report_hash(report): judgment=stored
print(json.dumps({'report':report,'judgment':judgment},ensure_ascii=False))
`;

function canonicalJson(v){
  if(Array.isArray(v))return '['+v.map(canonicalJson).join(',')+']';
  if(v&&typeof v==='object')return '{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonicalJson(v[k])).join(',')+'}';
  return JSON.stringify(v);
}
function reportHash(report){
  const copy={...report};
  delete copy.generated_at;
  return createHash('sha256').update(canonicalJson(copy),'utf8').digest('hex');
}

async function newestInputMtime(run){
  let newest=0;
  const check=async p=>{
    const st=await fs.stat(p).catch(()=>null);
    if(!st)return;
    if(st.mtimeMs>newest)newest=st.mtimeMs;
    if(st.isDirectory()){
      const entries=await fs.readdir(p,{withFileTypes:true}).catch(()=>[]);
      for(const e of entries)await check(path.join(p,e.name));
    }
  };
  for(const sub of ['algorithm','decision-experiments','native-experiments','tiered-evidence','qualification','placement-maker-ppa','campaign.json','quality-review.json','quality-review-evidence.json','hpwl-audit.json','receipt-sync.json','task.json','dispatch-report.json','evolution.json']){
    await check(path.join(run,sub));
  }
  return newest;
}

export async function evaluationRuns(dir=runsRoot){
  const names=await fs.readdir(dir).catch(()=>[]);
  const runs=[];
  for(const name of names){
    if(!RUN_ID.test(name))continue;
    const run=path.join(dir,name);
    const stat=await fs.stat(run).catch(()=>null);
    if(!stat?.isDirectory())continue;
    const markers=await Promise.all([
      fs.readdir(path.join(run,'algorithm')).catch(()=>null),
      fs.readdir(path.join(run,'decision-experiments')).catch(()=>null),
      fs.readdir(path.join(run,'native-experiments')).catch(()=>null),
      fs.readdir(path.join(run,'tiered-evidence')).catch(()=>null),
      fs.readdir(path.join(run,'qualification')).catch(()=>null),
      fs.stat(path.join(run,'quality-review.json')).catch(()=>null),
      fs.stat(path.join(run,'hpwl-audit.json')).catch(()=>null),
      fs.stat(path.join(run,'dispatch-report.json')).catch(()=>null),
      fs.stat(path.join(run,'evolution.json')).catch(()=>null),
    ]);
    let placement=null;
    for(const relative of ['campaign.json','placement-maker-ppa/campaign.json']){
      try{
        const state=JSON.parse(await fs.readFile(path.join(run,relative),'utf8'));
        if(state.search_metric==='postroute_ppa' && Array.isArray(state.trials)){
          placement={case:state.case,measured:state.trials.filter(t=>t.status==='completed' && t.ppa).length};
          break;
        }
      }catch(e){if(e.code!=='ENOENT' && !(e instanceof SyntaxError))throw e;}
    }
    if(!markers.some(Boolean)&&!placement)continue;
    let totals=null,validation_level=null,schema_version=null;
    try{
      const parsed=JSON.parse(await fs.readFile(path.join(run,'tool-evaluation.json'),'utf8'));
      totals=parsed.totals;
      validation_level=parsed.validation_level||null;
      schema_version=parsed.schema_version||null;
    }catch{}
    runs.push({id:name,has_report:totals!==null,schema_version,validation_level,totals,placement,updated:stat.mtimeMs});
  }
  return {runs:runs.sort((a,b)=>b.updated-a.updated)};
}

async function readCachedEvaluation(run){
  const reportPath=path.join(run,'tool-evaluation.json');
  const st=await fs.stat(reportPath).catch(()=>null);
  if(!st?.isFile())return null;
  const newest=await newestInputMtime(run);
  if(newest>st.mtimeMs)return null;
  try{
    const report=JSON.parse(await fs.readFile(reportPath,'utf8'));
    if(report?.schema_version!==EXPECTED_SCHEMA)return null;
    let judgment=null;
    try{
      const j=JSON.parse(await fs.readFile(path.join(run,'tool-judgment.json'),'utf8'));
      if(j&&j.report_hash===reportHash(report))judgment=j;
    }catch{}
    return {report,judgment,cached:true};
  }catch{return null;}
}

export async function evaluationReport(name,dir=runsRoot,{refresh=false}={}){
  if(!RUN_ID.test(name))throw Error('invalid run id');
  const run=path.resolve(dir,name);
  if(path.dirname(run)!==path.resolve(dir))throw Error('invalid run id');
  if(!refresh){
    const cached=await readCachedEvaluation(run);
    if(cached)return cached;
  }
  return await new Promise((resolve,reject)=>{
    const child=spawn(python(),['-X','utf8','-c',SCRIPT,run],{cwd:root,windowsHide:true,stdio:['ignore','pipe','pipe']});
    let output='',stderr='';
    const timer=setTimeout(()=>{child.kill();reject(Error('evaluation_timeout'));},60000);
    child.stdout.setEncoding('utf8');
    child.stdout.on('data',data=>{output+=data;if(output.length>400000){child.kill();reject(Error('evaluation_too_large'));}});
    child.stderr.on('data',data=>{stderr+=data;});
    child.on('error',()=>{clearTimeout(timer);reject(Error('evaluation_runtime_unavailable'));});
    child.on('close',code=>{clearTimeout(timer);
      if(code)return reject(Error('evaluation_failed: '+stderr.slice(-400)));
      try{resolve({...JSON.parse(output),cached:false});}catch{reject(Error('invalid_evaluation_response'));}});
  });
}

const SYNC_SCRIPT=`import json,sys
from pathlib import Path
from macro_agent.receipt_sync import sync_experiments
print(json.dumps(sync_experiments(Path(sys.argv[1]),sys.argv[2]),ensure_ascii=False))
`;
let syncing=false;
export async function syncReceipts(name,taskId,dir=runsRoot){
  if(!RUN_ID.test(name))throw Error('invalid run id');
  const run=path.resolve(dir,name);
  if(path.dirname(run)!==path.resolve(dir))throw Error('invalid run id');
  if(typeof taskId!=='string'||!/^remote-[a-f0-9]{24}$/.test(taskId))throw Error('invalid task id');
  if(syncing)throw Error('已有收据同步进行中，请稍候');
  syncing=true;
  try{
    return await new Promise((resolve,reject)=>{
      const child=spawn(python(),['-X','utf8','-c',SYNC_SCRIPT,run,taskId],{cwd:root,windowsHide:true,stdio:['ignore','pipe','pipe']});
      let output='',stderr='';
      const timer=setTimeout(()=>{child.kill();reject(Error('sync_timeout'));},180000);
      child.stdout.setEncoding('utf8');
      child.stdout.on('data',data=>{output+=data;if(output.length>400000){child.kill();reject(Error('sync_response_too_large'));}});
      child.stderr.on('data',data=>{stderr+=data;});
      child.on('error',()=>{clearTimeout(timer);reject(Error('sync_runtime_unavailable'));});
      child.on('close',code=>{clearTimeout(timer);
        if(code)return reject(Error('sync_failed: '+stderr.slice(-400)));
        try{resolve(JSON.parse(output));}catch{reject(Error('invalid_sync_response'));}});
    });
  }finally{syncing=false;}
}

const casesRoot=path.join(root,'cases','toy');
export async function toyCases(dir=casesRoot){
  const names=(await fs.readdir(dir).catch(()=>[])).filter(n=>/^[A-Za-z0-9_-]{1,80}\.json$/.test(n)).sort();
  const cases=[];
  for(const name of names){
    try{const c=JSON.parse(await fs.readFile(path.join(dir,name),'utf8'));
      cases.push({id:name.slice(0,-5),case_id:c.case_id,description:c.description||'',macros:(c.macros||[]).length});
    }catch{}
  }
  return {cases};
}

const RETEST_SCRIPT=`import json,sys
from pathlib import Path
from macro_agent.adapters.toy import load_case
from macro_agent.algorithm_agent import retest_generalization
from macro_agent.tool_evaluation import evaluate_run
run=Path(sys.argv[1])
seeds=json.loads(sys.argv[4]) if len(sys.argv)>4 and sys.argv[4] else None
record=retest_generalization(run,{'case':load_case(Path(sys.argv[3]))},sys.argv[2],seeds=seeds)
evaluate_run(run)
print(json.dumps(record,ensure_ascii=False))
`;

function validateSeeds(seeds){
  if(seeds===undefined||seeds===null)return null;
  if(!Array.isArray(seeds)||seeds.length<1||seeds.length>10)throw Error('seeds 需为 1 到 10 个整数');
  const seen=new Set();
  for(const s of seeds){
    if(!Number.isInteger(s)||s<0||s>100000)throw Error('每个 seed 需为 0..100000 的整数');
    if(seen.has(s))throw Error('seeds 不能重复');
    seen.add(s);
  }
  return seeds;
}

let retesting=false;
export async function generalizeRetest(name,toolId,caseId,dir=runsRoot,{seeds=null}={}){
  if(!RUN_ID.test(name))throw Error('invalid run id');
  const run=path.resolve(dir,name);
  if(path.dirname(run)!==path.resolve(dir))throw Error('invalid run id');
  if(typeof toolId!=='string'||!/^[A-Za-z0-9_]{1,80}$/.test(toolId))throw Error('invalid tool id');
  if(typeof caseId!=='string'||!/^[A-Za-z0-9_-]{1,80}$/.test(caseId))throw Error('invalid case id');
  const validSeeds=validateSeeds(seeds);
  const {cases}=await toyCases();
  if(!cases.some(c=>c.id===caseId))throw Error('只能选择登记的 toy 案例');
  if(retesting)throw Error('已有泛化复测进行中，请稍候');
  retesting=true;
  try{
    const args=['-X','utf8','-c',RETEST_SCRIPT,run,toolId,path.join(casesRoot,caseId+'.json')];
    if(validSeeds)args.push(JSON.stringify(validSeeds));
    return await new Promise((resolve,reject)=>{
      const child=spawn(python(),args,{cwd:root,windowsHide:true,stdio:['ignore','pipe','pipe']});
      let output='',stderr='';
      const timer=setTimeout(()=>{child.kill();reject(Error('retest_timeout'));},90000);
      child.stdout.setEncoding('utf8');
      child.stdout.on('data',data=>{output+=data;if(output.length>400000){child.kill();reject(Error('retest_response_too_large'));}});
      child.stderr.on('data',data=>{stderr+=data;});
      child.on('error',()=>{clearTimeout(timer);reject(Error('retest_runtime_unavailable'));});
      child.on('close',code=>{clearTimeout(timer);
        if(code)return reject(Error('retest_failed: '+stderr.slice(-400)));
        try{resolve(JSON.parse(output));}catch{reject(Error('invalid_retest_response'));}});
    });
  }finally{retesting=false;}
}
