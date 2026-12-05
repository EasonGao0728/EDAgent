import fs from 'node:fs/promises';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';

const here=path.dirname(fileURLToPath(import.meta.url));
const root=path.dirname(here);
const runsRoot=path.join(root,'runs');
const python=()=>process.env.SILICON_PYTHON||(process.platform==='win32'?path.join(root,'.venv-agent','Scripts','python.exe'):'python3');
const RUN_ID=/^[A-Za-z0-9_.-]+$/;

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

export async function evaluationRuns(dir=runsRoot){
  const names=await fs.readdir(dir).catch(()=>[]);
  const runs=[];
  for(const name of names){
    if(!RUN_ID.test(name))continue;
    const run=path.join(dir,name);
    const stat=await fs.stat(run).catch(()=>null);
    if(!stat?.isDirectory())continue;
    const jobs=await fs.readdir(path.join(run,'algorithm')).catch(()=>null);
    const native=await fs.readdir(path.join(run,'decision-experiments')).catch(()=>null);
    let placement=null;
    for(const relative of ['campaign.json','placement-maker-ppa/campaign.json']){
      try{
        const state=JSON.parse(await fs.readFile(path.join(run,relative),'utf8'));
        if(state.case==='sky130_sram_pair' && state.search_metric==='postroute_ppa'){
          placement={measured:state.trials.filter(t=>t.status==='completed' && t.ppa).length};
          break;
        }
      }catch(e){if(e.code!=='ENOENT' && !(e instanceof SyntaxError))throw e;}
    }
    if(!jobs&&!native&&!placement)continue;
    let totals=null;
    try{totals=JSON.parse(await fs.readFile(path.join(run,'tool-evaluation.json'),'utf8')).totals;}catch{}
    runs.push({id:name,has_report:totals!==null,totals,placement,updated:stat.mtimeMs});
  }
  return {runs:runs.sort((a,b)=>b.updated-a.updated)};
}

export function evaluationReport(name,dir=runsRoot){
  if(!RUN_ID.test(name))return Promise.reject(Error('invalid run id'));
  const run=path.resolve(dir,name);
  if(path.dirname(run)!==path.resolve(dir))return Promise.reject(Error('invalid run id'));
  return new Promise((resolve,reject)=>{
    const child=spawn(python(),['-X','utf8','-c',SCRIPT,run],{cwd:root,windowsHide:true,stdio:['ignore','pipe','pipe']});
    let output='',stderr='';
    const timer=setTimeout(()=>{child.kill();reject(Error('evaluation_timeout'));},60000);
    child.stdout.setEncoding('utf8');
    child.stdout.on('data',data=>{output+=data;if(output.length>400000){child.kill();reject(Error('evaluation_too_large'));}});
    child.stderr.on('data',data=>{stderr+=data;});
    child.on('error',()=>{clearTimeout(timer);reject(Error('evaluation_runtime_unavailable'));});
    child.on('close',code=>{clearTimeout(timer);
      if(code)return reject(Error('evaluation_failed: '+stderr.slice(-400)));
      try{resolve(JSON.parse(output));}catch{reject(Error('invalid_evaluation_response'));}});
  });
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
record=retest_generalization(run,{'case':load_case(Path(sys.argv[3]))},sys.argv[2])
evaluate_run(run)
print(json.dumps(record,ensure_ascii=False))
`;
let retesting=false;
export async function generalizeRetest(name,toolId,caseId,dir=runsRoot){
  if(!RUN_ID.test(name))throw Error('invalid run id');
  const run=path.resolve(dir,name);
  if(path.dirname(run)!==path.resolve(dir))throw Error('invalid run id');
  if(typeof toolId!=='string'||!/^[A-Za-z0-9_]{1,80}$/.test(toolId))throw Error('invalid tool id');
  if(typeof caseId!=='string'||!/^[A-Za-z0-9_-]{1,80}$/.test(caseId))throw Error('invalid case id');
  const {cases}=await toyCases();
  if(!cases.some(c=>c.id===caseId))throw Error('只能选择登记的 toy 案例');
  if(retesting)throw Error('已有泛化复测进行中，请稍候');
  retesting=true;
  try{
    return await new Promise((resolve,reject)=>{
      const child=spawn(python(),['-X','utf8','-c',RETEST_SCRIPT,run,toolId,path.join(casesRoot,caseId+'.json')],{cwd:root,windowsHide:true,stdio:['ignore','pipe','pipe']});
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
