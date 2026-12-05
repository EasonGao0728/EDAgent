import {spawn} from 'node:child_process';
import {createReadStream} from 'node:fs';
import {readFile, readdir, stat} from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {evaluationRuns} from './evaluation.mjs';
import {remoteStatus} from './remote-status.mjs';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const runs = path.join(root, 'runs');
const runId = /^dispatch-[0-9a-f]{32}$/;
const campaignId = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,159}$/;
const published = new Set(['dispatch-report.json','dispatch-report.html','metrics.json','acceptance.json','report.html',
  'final.def','final.gds','final.v','benchmark-receipt.json','receipts/configured.json','postroute/configured.json','audits/configured.json',
  'routing-congestion.json','native-reports.json','stage-receipts.json','artifacts/configured/iPL_result.def','patches/configured.patch']);

function bridge(op, payload) {
  const python = process.env.SILICON_PYTHON || (process.platform === 'win32' ? path.join(root,'.venv-agent','Scripts','python.exe') : 'python3');
  return new Promise((resolve, reject) => {
    const child = spawn(python, ['-X','utf8','-m','macro_agent.workbench_dispatch',op],
      {cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe']});
    let output = '', error = '';
    const timer = setTimeout(() => {child.kill(); reject(Error('读取测评超时，请使用同一提交编号查询'));},90000);
    child.stdout.setEncoding('utf8'); child.stderr.setEncoding('utf8');
    child.stdout.on('data', part => {
      output += part;
      if (output.length > 8_000_000) {child.kill();reject(Error('测评响应超过限制'));}
    });
    child.stderr.on('data', part => {error = (error + part).slice(-2000);});
    child.on('error', e => {clearTimeout(timer);reject(e);});
    child.on('close', code => {
      clearTimeout(timer);
      if (code) return reject(Error(error.trim().split('\n').at(-1) || '测评运行失败'));
      try {resolve(JSON.parse(output));} catch {reject(Error('测评返回格式错误'));}
    });
    child.stdin.on('error', () => {});
    child.stdin.end(JSON.stringify(payload));
  });
}

async function body(req) {
  if (req.headers['content-type']?.split(';')[0] !== 'application/json') throw Error('需要 JSON 配置');
  const parts = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > 16384) throw Error('配置过长');
    parts.push(chunk);
  }
  return JSON.parse(Buffer.concat(parts).toString('utf8'));
}

async function state(id) {
  if (!runId.test(id)) throw Error('无效调度编号');
  return JSON.parse(await readFile(path.join(runs,id,'dispatch.json'),'utf8'));
}

function summary(s) {
  return {id:s.id,case:s.plan.case,status:s.status,created:s.created,updated:s.updated,
    stage:s.stage,completed:s.completed,total:s.plan.stages.length,error:s.error};
}

async function recent() {
  const entries = await readdir(runs).catch(error => {if (error.code === 'ENOENT') return []; throw error;});
  const rows = await Promise.all(entries.filter(id => runId.test(id)).map(async id => {
    try {return summary(await state(id));} catch (error) {if (error.code === 'ENOENT') return null; throw error;}
  }));
  return rows.filter(Boolean).sort((a,b) => b.created-a.created);
}

async function serveFile(res, file, download) {
  const ext = path.extname(file);
  const type = {'.html':'text/html; charset=utf-8','.json':'application/json; charset=utf-8','.patch':'text/plain; charset=utf-8'};
  const info = await stat(file);
  res.writeHead(200, {'Content-Type':type[ext] || 'application/octet-stream','Content-Length':info.size,
    'Cache-Control':'no-store','Content-Security-Policy':"sandbox; default-src 'none'; style-src 'unsafe-inline'",
    'Content-Disposition':(download || !type[ext]?'attachment':'inline')+'; filename="'+path.basename(file)+'"'});
  const stream = createReadStream(file);
  res.on('close',()=>stream.destroy()); stream.on('error',error=>res.destroy(error)); stream.pipe(res);
}

export function available(profile, remote) {
  if(profile.registered===false)return false;
  if (profile.case === 'sky130_sram_pair') return !!(profile.native_online || remote.online) && (!profile.stages || profile.stages.every(s=>s.tools.some(t=>t.available!==false)));
  return !!remote.online && (remote.runnable_cases || []).includes(profile.case);
}

export async function evaluationLab(req, res, url, json) {
  const parts = url.pathname.slice('/api/lab/'.length).split('/');
  const [area,id,op] = parts;
  try {
    if (area==='evolution') {
      if(req.method==='GET' && parts.length===2 && ['catalog','list','knowledge','reference'].includes(id))
        return json(res,200,await bridge('evolution-'+id,{case:url.searchParams.get('case'),refresh:url.searchParams.get('refresh')==='1'}));
      if(req.method==='POST' && parts.length===1)return json(res,202,await bridge('evolution-create',await body(req)));
      if(/^evolution-[a-f0-9]{32}$/.test(id||'')){
        if(req.method==='GET' && parts.length===2)return json(res,200,await bridge('evolution-get',{id}));
        if(req.method==='POST' && parts.length===3 && ['resume','cancel'].includes(op)){
          await body(req);return json(res,202,await bridge('evolution-'+op,{id}));
        }
      }
      return json(res,404,{error:'没有这个演化资源'});
    }
    if (req.method === 'GET' && area === 'seed-source' && parts.length === 2 && ['macro','standard'].includes(id))
      return json(res,200,await bridge('seed-source',{stage:id,seed:url.searchParams.get('seed')}));
    if (req.method === 'GET' && area === 'index' && parts.length === 1) {
      const [records,dispatches] = await Promise.all([evaluationRuns(),recent()]);
      return json(res,200,{campaigns:records.runs.filter(r=>r.placement),dispatches});
    }
    if (req.method === 'GET' && area === 'catalog' && parts.length === 1) {
      const [data,remote] = await Promise.all([bridge('catalog',{campaign:url.searchParams.get('campaign')}),remoteStatus()]);
      return json(res,200,{...data,online:remote.online || data.profiles.some(p=>p.native_online),pending:!!remote.catalogPending,profiles:data.profiles.map(p=>({...p,available:available(p,remote)}))});
    }
    if (req.method === 'GET' && area === 'archive' && campaignId.test(id || '')) {
      if (parts.length === 2) return json(res,200,await bridge('archive',{campaign:id}));
      if (parts.length === 4 && op === 'reflection' && /^\d{1,6}$/.test(parts[3]))
        return json(res,200,await bridge('reflections',{campaign:id,round:Number(parts[3])}));
      if (parts.length === 5 && op === 'evidence' && /^[a-zA-Z0-9_-]{1,100}$/.test(parts[3])) {
        const slot = parts[3];
        const names = {patch:'patches/'+slot+'.patch',native:'receipts/'+slot+'.json',postroute:'postroute/'+slot+'.json',hpwl:'audits/'+slot+'.json'};
        if (!Object.hasOwn(names, parts[4])) throw Error('未登记的证据类型');
        let folder = path.join(runs,id);
        try {await stat(path.join(folder,'campaign.json'));} catch(e) {if(e.code!=='ENOENT')throw e;folder=path.join(folder,'placement-maker-ppa');}
        return await serveFile(res,path.join(folder,names[parts[4]]),false);
      }
    }
    if (area === 'runs') {
      if (req.method === 'GET' && parts.length === 1) return json(res,200,{runs:await recent()});
      if (req.method === 'POST' && parts.length === 1) {
        const plan = await body(req);
        if (!runId.test(plan.id || '')) throw Error('无效调度编号');
        let existing;
        try {existing = await state(plan.id);} catch(e) {if(e.code!=='ENOENT')throw e;}
        const stageDispatch=plan.case==='sky130_sram_pair' && Object.values(plan.tools||{}).some(id=>typeof id==='string' && /^(ieda|innovus)\./.test(id));
        if (!existing && plan.mode!=='layout' && !stageDispatch && !available({case:plan.case},await remoteStatus())) throw Error('服务器未就绪或该案例尚未获全流程准入，请刷新案例目录');
        return json(res,202,await bridge('submit',plan));
      }
      if (id && runId.test(id)) {
        if (req.method === 'GET' && parts.length === 2) return json(res,200,await state(id));
        if (req.method === 'GET' && op === 'file' && published.has(parts.slice(3).join('/')))
          return await serveFile(res,path.join(runs,id,...parts.slice(3)),url.searchParams.has('download'));
        if (req.method === 'POST' && parts.length === 3 && ['resume','cancel','retry'].includes(op)) {
          await body(req);
          return json(res,202,await bridge(op,{id}));
        }
      }
    }
    return json(res,404,{error:'没有这个测评资源'});
  } catch (error) {
    return json(res,error.code === 'ENOENT'?404:400,{error:error.message});
  }
}
