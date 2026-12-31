import './layout-picker.js';
import {esc, roundGraph, allGraph, detail, reflectionMarkup} from './lineage.js';

const $ = id => document.getElementById(id);
const space = $('space'), dialog = $('inspection');
const url = new URL(location.href);
const query = url.searchParams;
const labels = {queued:'已排队',running:'执行中',paused:'等待重连',failed:'失败',completed:'已完成',cancelled:'已取消'};
const archivePage=location.pathname==='/evolution/archive';
const views = ['layout','dispatch','reports','tiered','maker'];
const state = {view:archivePage?'maker':views.includes(query.get('view'))?query.get('view'):(query.has('evaluation')?'reports':'dispatch'),
  campaigns:[],recent:[],campaign:query.get('evaluation')||'',slot:query.get('candidate')||'',baseline:'baseline',
  run:query.get('run')||'',record:null,receipt:null,catalog:null,archive:null,case:query.get('case')||'',tools:{},requestId:null,
  submitting:false,round:Number.NaN,overview:false,source:'archive',error:'',
  evalRuns:[],evalCases:[],evalRunId:query.get('eval_run')||'',evalData:null,evalBusy:false,
  evalTool:'',evalCase:'',evalSeeds:'7',evalRetest:{busy:false,result:null,error:''},
  evalTask:'',evalSync:{busy:false,result:null,error:''}};
let archiveVersion=0, jobVersion=0, memoVersion=0, catalogVersion=0, refreshing=false;
const enc=encodeURIComponent;
const reportUrl=(id,file) => '/api/lab/runs/'+enc(id)+'/file/'+file;
const archived=(slot,kind)=>'/api/lab/archive/'+enc(state.campaign)+'/evidence/'+enc(slot)+'/'+kind;
const profile=()=>state.catalog?.profiles.find(p=>p.case===state.case);
const opt=(id,label,selected,disabled=false)=>`<option value="${esc(id)}" ${id===selected?'selected':''} ${disabled?'disabled':''}>${esc(label)}</option>`;
const num=v=>typeof v==='boolean'?(v?'通过':'未通过'):v==null?'未测':typeof v==='number'?v.toLocaleString('en-US',{maximumFractionDigits:8}):String(v);
const title=(name,sub,other='')=>`<div class="lead"><div><h1>${esc(name)}</h1><p>${esc(sub)}</p></div>${other}</div>`;
async function api(path,body) {
  const r=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const v=await r.json();
  if(!r.ok) throw Error(v.error||'请求失败');
  return v;
}
function message(e) {
  state.error=e.message || String(e);
  $('notice').textContent=state.error;
  render();
}
function syncUrl() {
  const p=new URLSearchParams({view:state.view});
  if(state.campaign && state.view!=='dispatch' && state.view!=='tiered')p.set('evaluation',state.campaign);
  if(state.slot && state.view!=='dispatch' && state.view!=='tiered')p.set('candidate',state.slot);
  if(state.run && (state.view==='dispatch'||state.view==='reports'&&state.source==='dispatch'))p.set('run',state.run);
  if(state.evalRunId && state.view==='tiered')p.set('eval_run',state.evalRunId);
  if(state.view==='maker'){p.delete('view');history.replaceState(null,'','/evolution/archive?'+p);}else history.replaceState(null,'','/evaluation?'+p);
}
function download(name,data) {
  const href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
  const a=document.createElement('a');a.href=href;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(href),1000);
}
function renderRail() {
  document.querySelectorAll('[data-view]').forEach(b=>b.setAttribute('aria-current',b.dataset.view===state.view?'page':'false'));
  $('recent').innerHTML=state.recent.length?state.recent.slice(0,6).map(r=>
    `<button class="recent" aria-current="${r.id===state.run}" data-run="${esc(r.id)}">${esc(r.case)}<small>${esc(labels[r.status]||r.status)} · ${esc(r.id.slice(-8))}</small></button>`).join(''):'<p class="muted">尚无调度记录</p>';
}
function render() {
  renderRail();
  const error=state.error?`<div class="banner error" role="alert">${esc(state.error)}　<button data-do="retry">重新读取</button></div>`:'';
  if(state.view==='layout' && space.querySelector('layout-picker') && !error)return;
  space.innerHTML=error+(state.view==='layout'?title('布局工具测评','选择案例和布局工具，按同一配置在服务器测量一次。')+'<layout-picker mode="evaluate"></layout-picker>':state.view==='dispatch'?dispatchPage():state.view==='tiered'?tieredPage():state.view==='maker'?makerPage():reportPage());
}
function archiveMenu() {
  return `<label>实验档案<select id="campaign" class="archive-select">${state.campaigns.map(c=>opt(c.id,c.id+' · '+c.placement.measured+' 份',state.campaign)).join('')}</select></label>`;
}
function jobMenu() {
  return `<label>调度记录<select id="job-choice">${opt('','选择一份调度记录',state.run)}${state.recent.map(r=>opt(r.id,r.case+' · '+labels[r.status]+' · '+r.id.slice(-8),state.run)).join('')}</select></label>`;
}
function dispatchPage() {
  const cat=state.catalog;
  const header=title('流程调度','选择案例和各阶段工具，按冻结配置在服务器上执行。',cat?`<span class="status ${cat.online?'':'warn'}">${cat.online?'服务器在线':'服务器离线'}</span>`:'');
  if(!cat)return header+'<p class="muted">正在读取可执行案例…</p>';
  const p=profile();
  const menu=`<label class="form-field">设计案例<select id="case">${cat.profiles.map(o=>opt(o.case,o.name+(o.available?'':' · 未就绪'),state.case)).join('')}</select></label>`;
  const rows=(p?.stages||[]).map((s,i)=>`<div class="stage"><span class="num">${String(i+1).padStart(2,'0')}</span><label for="tool-${esc(s.id)}">${esc(s.label)}</label><select id="tool-${esc(s.id)}" data-tool="${esc(s.id)}" ${state.submitting?'disabled':''}>${s.tools.map(o=>opt(o.id,o.label+(o.available===false?' · '+o.reason:''),state.tools[s.id],o.available===false)).join('')}</select></div>`).join('');
  return header+`<div class="split"><section class="sheet"><div class="sheet-head"><h2>阶段与工具</h2><small>${p?.stages.length??0} 个阶段</small></div>${rows || '<p class="pad">此案例尚无已登记的全流程阶段。</p>'}</section>
   <aside class="sheet brief"><div class="pad"><h2>执行配置</h2><hr class="rule">${menu}
   ${state.case==='sky130_sram_pair'&&state.campaigns.length?`<div class="toolbar">${archiveMenu()}</div>`:''}
   ${p?.layout_ready?`<a href="/evaluation?view=layout&case=${enc(p.case)}">用此案例做布局测评</a>`:''}<p>${esc(p?.scope)}。${p?.case==='sky130_sram_pair'?'七个阶段分别选择 iEDA 或 Innovus。每步使用上一步的 DEF，报告保留工具和交接记录。':'每步沿用该案例获准的工具与输入。'}</p>
   ${p&&!p.available?`<p class="warn">${cat.pending?'服务器准入清单正在核对。':'此案例当前缺少可用的服务器准入证据。'} <button data-do="catalog">刷新</button></p>`:''}
   <button class="action" data-do="submit" ${!p?.available||state.submitting||p.stages.some(s=>!s.tools.some(o=>o.id===state.tools[s.id]&&o.available!==false))?'disabled':''}>${state.submitting?'正在冻结配置…':'运行服务器全流程'}</button></div></aside></div>
   <section><div class="section-heading"><h2>运行状态</h2><div class="toolbar">${jobMenu()}</div></div><div id="job-status-region">${jobPanel()}</div></section>`;
}
function jobPanel() {
  const r=state.record;
  if(!r)return '<p class="note">提交后可在这里查看阶段、服务器作业编号与报告。</p>';
  const complete=r.completed.length, total=r.plan.stages.length, terminal=['completed','cancelled','failed'].includes(r.status);
  const native=r.plan.family==='dual-sram-stage-dispatch-v1';
  const receiptNote=native?'每个阶段分别记录所选原生工具及其输入、输出 DEF 的哈希。':
    r.plan.case==='sky130_sram_pair'?'存档协议以两组回执记录布局阶段和布线后测评。':'';
  const steps=r.plan.stages.map((s,i)=>{
    const finished=r.completed.includes(s.id);
    const active=r.stage===s.id&&!finished;
    const status=r.reused?.includes(s.id)?'已核验沿用':finished?'已验收':active?labels[r.status]:'待执行';
    return `<tr><td>${i+1}</td><th class="rowlabel">${esc(s.label)}</th><td>${esc(s.tool)}</td><td class="${finished?'success':active?'warn':''}">${esc(status)}</td></tr>`;
  }).join('');
  const ids=Object.entries(r.jobs).map(([k,v])=>esc(k)+' · '+esc(v)).join('<br>');
  return `<div class="sheet pad" id="job-detail"><div class="section-heading"><h3>${esc(r.plan.case)}</h3><span class="status ${r.status==='completed'?'':'warn'}">${esc(labels[r.status])} · ${complete} / ${total}</span></div><div class="stages-progress"><i style="width:${100*complete/total}%"></i></div><p class="note mono">${esc(r.id)}</p>
  ${r.waiting?`<p class="note">${esc(r.waiting)}</p>`:''}${r.error?`<p class="error">${esc(r.error)}</p>`:''}<div class="actions">
  ${r.status==='completed'?'<button data-do="job-report">打开测评报告</button>':''}
  ${!terminal?'<button data-do="refresh-job">刷新状态</button><button data-do="resume">连接同一作业</button><button data-do="cancel">取消剩余流程</button>':''}
  ${native&&r.status==='failed'&&r.jobs.flow?'<button data-do="retry-stages">从失败阶段重试</button>':''}</div>
  <details class="sources" id="job-evidence"><summary>冻结配置与阶段进度</summary><p class="note">配置 SHA-256 · <code>${esc(r.plan_hash)}</code></p>${receiptNote?`<p class="note">${esc(receiptNote)}</p>`:''}<table>${steps}</table><p class="note mono">${ids}</p></details></div>`;
}
function metricTable(values,base,baseLabel) {
  if(!state.catalog)return '';
  let prev='';
  return `<div class="table-wrap sheet"><table class="metric"><thead><tr><th>指标</th><th>单位</th><th>当前值</th>${base?'<th>'+esc(baseLabel)+'</th><th>差值</th>':''}</tr></thead><tbody>`+
    state.catalog.fields.map(([k,label,unit,group])=>{
      const head=prev!==group?`<tr class="group"><th colspan="${base?5:3}">${esc(group)}</th></tr>`:'';
      prev=group;
      const v=values[k], b=base?.[k], diff=typeof v==='number'&&typeof b==='number'?v-b:null;
      return head+`<tr><th scope="row" class="rowlabel">${esc(label)}</th><td>${esc(unit||'—')}</td><td class="numval">${esc(num(v))}</td>${base?`<td class="numval">${esc(num(b))}</td><td class="numval">${diff===null?'—':esc((diff>0?'+':'')+num(diff))}</td>`:''}</tr>`;
    }).join('')+'</tbody></table></div>';
}
function sources() {
  return `<details class="sources"><summary>指标与方法的文献依据</summary><ul>${(state.catalog?.papers||[]).map(p=>`<li>${esc(p.use)} · <a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.title)}</a> · ${esc(p.pages)}</li>`).join('')}</ul><p class="note">综合分的权重与准入顺序由本项目协议定义。</p></details>`;
}
function values(c) {return {...c.ppa,...c.hpwl,...c.congestion,macro_s:c.stage_seconds?.macro,standard_s:c.stage_seconds?.standard,score:c.score};}
function reportPage() {
  const head=title('测评报告','按测量阶段核对 HPWL、PPA、布线质量与 DRC。');
  const toolbar=`<div class="toolbar"><label>报告来源<select id="source">${opt('archive','历史 Tool Maker 实验',state.source)}${opt('dispatch','共享测评器 · 人工与演化任务',state.source)}</select></label>${state.source==='archive'?archiveMenu():jobMenu()}</div>`;
  if(state.source==='dispatch'){
    const r=state.receipt;
    if(!r)return head+toolbar+jobPanel();
    const sram=r.plan.case==='sky130_sram_pair';
    const bench=r.plan.family==='ibench-ipl-refinement-v1', mixed=r.plan.family==='dual-sram-stage-dispatch-v1';
    const downloads=[...new Set(['dispatch-report.html','dispatch-report.json',...(r.evidence.files||[]),...(mixed?[]:sram?['artifacts/configured/iPL_result.def','patches/configured.patch']:bench?[]:['final.def','final.v','final.gds'])])];
    const summary=[r.values.drc_count!=null?'最终 DRC '+num(r.values.drc_count)+' 个':'',r.values.setup_wns!=null?'Setup 最差裕量 '+num(r.values.setup_wns)+' ns':'',r.values.routed_nets!=null?'已布网络 '+num(r.values.routed_nets)+' / '+num(r.values.route_nets):''].filter(Boolean);
    const baseline=r.reference||r.plan.baseline||null;
    return head+toolbar+`<h2>${esc(r.plan.case)}</h2><p>${esc(summary.join('　·　'))}</p><p class="note">${esc(r.scope)}</p><div class="evidence">${downloads.map(f=>`<a href="${reportUrl(r.id,f)}" target="_blank" rel="noopener">${esc(f)}</a>`).join('')}</div>`+metricTable(r.values,baseline,'原始基线')+sources();
  }
  if(!state.archive)return head+toolbar+`<p class="note">${state.campaign?'正在核对原生回执…':'暂无已登记的布线后实验。'}</p>`;
  const p=state.archive.report, c=p.candidates.find(c=>c.slot===state.slot);
  if(!c)return head+toolbar+'<p class="note">尚无已完成的候选回执。</p>';
  const b=p.candidates.find(c=>c.slot===state.baseline);
  const items=[...p.candidates].reverse();
  return head+toolbar+`<div class="section-heading"><h2>${esc(c.slot)}</h2><span class="status">${esc(p.case)} · ${p.candidates.length} 份实测</span></div>
  <p class="note">${esc(state.archive.history.scope)}</p><div class="toolbar"><label>候选版本<select id="candidate">${items.map(o=>opt(o.slot,o.slot,c.slot)).join('')}</select></label><label>对照版本<select id="baseline">${items.map(o=>opt(o.slot,o.slot,state.baseline)).join('')}</select></label></div>
  <p class="note">按当前布线后协议重排 · 测前 ${esc(c.selection.before||'—')} → 测后 ${esc(c.selection.after)}。先比较引擎错误、连通、未布网、DRC、宏偏格、Hold TNS，再比较归一化综合分。</p>
  <div class="evidence"><a href="${archived(c.slot,'postroute')}" target="_blank" rel="noopener">布线后回执</a><a href="${archived(c.slot,'native')}" target="_blank" rel="noopener">iPL 回执</a>${c.hpwl?.def_hpwl_um!=null?`<a href="${archived(c.slot,'hpwl')}" target="_blank" rel="noopener">引脚 HPWL 复算</a>`:''}<button data-do="export">导出候选报告</button><button data-do="to-maker">查看该轮谱系</button></div>
  ${metricTable(values(c),b?values(b):null,b?.slot)}<details class="sources"><summary>QoR 权重与 DRC 分类</summary><p>功耗 25%，Setup WNS 缺口 25%，Setup TNS 缺口 20%，实例面积 10%，实际布线长 10%，电气违规网数之和 10%。各分量以原始基线归一化。</p><p>DRC 分类 · ${esc(Object.entries(c.ppa.drc_types||{}).map(([k,v])=>k+' × '+v).join('、')||'无标记')}</p></details>${costLedgerMarkup(p.cost_summary)}${fidelityMarkup(p.proxy_fidelity)}${sources()}`;
}
const pct=v=>v==null?'未测':(v*100).toFixed(2)+'%';
const signedPct=v=>v==null?'未测':((v>=0?'+':'')+(v*100).toFixed(2)+'%');
function costLedgerMarkup(cs){
  if(!cs)return '';
  return `<details class="sources" open><summary>演化性价比账本（Token 与服务器机时）</summary><div class="table-wrap"><table><thead><tr><th>候选数</th><th>提案调用</th><th>总 Token</th><th>原生总耗时 (s)</th><th>最佳 QoR 增益</th><th>每 1% 增益 Token</th><th>每 1% 增益机时 (s)</th></tr></thead><tbody><tr><td>${num(cs.candidate_count)}</td><td>${num(cs.proposal_calls)}</td><td>${num(cs.total_tokens)}</td><td>${num(cs.total_native_seconds)}</td><td>${esc(pct(cs.best_qor_gain_ratio))}</td><td>${num(cs.tokens_per_1pct_qor_gain)}</td><td>${num(cs.native_seconds_per_1pct_qor_gain)}</td></tr></tbody></table></div></details>`;
}
function fidelityMarkup(fid){
  if(!fid||!fid.comparisons?.length)return '';
  return `<details class="sources" open><summary>代理指标 vs 布线后 PPA 排序保真度（N=${fid.candidate_count}）</summary><p class="note">正值表示低代理值对应更优布线后 PPA；Top-1 / Top-3 反映代理筛选对真实最优解的命中能力。</p><div class="table-wrap"><table><thead><tr><th>代理指标</th><th>布线后目标</th><th>N</th><th>Spearman ρ</th><th>Kendall τ-b</th><th>Top-1 命中</th><th>Top-3 命中率</th></tr></thead><tbody>${fid.comparisons.map(r=>`<tr><td><code>${esc(r.proxy_metric)}</code></td><td><code>${esc(r.target_metric)}</code></td><td>${r.n}</td><td>${num(r.spearman_rho)}</td><td>${num(r.kendall_tau_b)}</td><td>${num(r.top_1_match)}</td><td>${esc(pct(r.top_3_hit_rate))}</td></tr>`).join('')}</tbody></table></div></details>`;
}
function parseSeedsList(text){
  const raw=(text||'').trim();
  if(!raw)return null;
  const parts=raw.split(/[\s,，]+/).filter(Boolean);
  if(!parts.length||parts.length>10)throw Error('seeds 需为 1 到 10 个整数（如 7 或 7,11,13）');
  const nums=parts.map(p=>{if(!/^\d+$/.test(p))throw Error('每个 seed 需为非负整数');const n=Number(p);if(n>100000)throw Error('seed 不能超过 100000');return n;});
  if(new Set(nums).size!==nums.length)throw Error('seeds 不能重复');
  return nums;
}
async function loadTieredList(){
  const [runsRes,casesRes]=await Promise.all([api('/api/evaluation'),api('/api/evaluation/cases')]);
  state.evalRuns=runsRes.runs||[];state.evalCases=casesRes.cases||[];
  if(!state.evalRunId||!state.evalRuns.some(r=>r.id===state.evalRunId))state.evalRunId=state.evalRuns[0]?.id||'';
  if(!state.evalCase&&state.evalCases.length)state.evalCase=state.evalCases[0].id;
}
async function loadTieredRun(id,{refresh=false}={}){
  if(!id){state.evalData=null;render();return;}
  state.evalRunId=id;state.evalBusy=true;render();
  try{
    state.evalData=await api('/api/evaluation/'+enc(id)+(refresh?'?refresh=1':''));
    const tools=(state.evalData.report.requests||[]).filter(r=>r.status==='delivered'&&r.tool_id).map(r=>r.tool_id);
    if(!tools.includes(state.evalTool))state.evalTool=tools[0]||'';
    if(!state.evalCases.some(c=>c.id===state.evalCase))state.evalCase=state.evalCases[0]?.id||'';
  }finally{state.evalBusy=false;syncUrl();render();}
}
async function runTieredRetest(){
  if(state.evalRetest.busy||!state.evalRunId||!state.evalTool||!state.evalCase)return;
  let seeds=null;
  try{seeds=parseSeedsList(state.evalSeeds);}catch(e){state.evalRetest={busy:false,result:null,error:e.message};render();return;}
  state.evalRetest={busy:true,result:null,error:''};render();
  try{
    const body={tool_id:state.evalTool,case_id:state.evalCase};if(seeds)body.seeds=seeds;
    state.evalRetest.result=await api('/api/evaluation/'+enc(state.evalRunId)+'/generalize',body);
    await loadTieredRun(state.evalRunId,{refresh:true});
  }catch(e){state.evalRetest.error=e.message;}finally{state.evalRetest.busy=false;render();}
}
async function runTieredSync(){
  if(state.evalSync.busy||!state.evalRunId)return;
  const taskId=(state.evalTask||'').trim();
  if(!/^remote-[a-f0-9]{24}$/.test(taskId)){state.evalSync={busy:false,result:null,error:'任务 ID 格式应为 remote- 加 24 位十六进制'};render();return;}
  state.evalSync={busy:true,result:null,error:''};render();
  try{
    state.evalSync.result=await api('/api/evaluation/'+enc(state.evalRunId)+'/sync',{task_id:taskId});
    await loadTieredRun(state.evalRunId,{refresh:true});
  }catch(e){state.evalSync.error=e.message;}finally{state.evalSync.busy=false;render();}
}
function tieredPage(){
  const header=title('分层评测与泛化','统一查看 L0–L3 物理证据、同快照固定基线对照、多种子泛化复测、演化性价比与代理保真度。');
  const runMenu=`<div class="toolbar"><label>测评记录<select id="tiered-run">${state.evalRuns.length?state.evalRuns.map(r=>opt(r.id,`${r.id} · ${r.validation_level||'未生成'}`,state.evalRunId)).join(''):opt('','暂无本地 run','')}</select></label><button data-do="tiered-refresh" ${!state.evalRunId||state.evalBusy?'disabled':''}>刷新报告</button></div>`;
  if(state.evalBusy)return header+runMenu+'<p class="muted">正在读取测评报告…</p>';
  if(!state.evalData)return header+runMenu+'<p class="note">选择一个本地 run 查看 tool-evaluation-v2 报告。</p>';
  const {report,judgment}=state.evalData, t=report.totals||{};
  const levels=(report.validation_levels||[report.validation_level]).join(' · ');
  const summary=`<section class="sheet pad"><div class="section-heading"><h2>${esc(state.evalRunId)}</h2><span class="status">${esc(report.schema_version)} · ${esc(levels)}</span></div><p class="note">请求 ${t.requests||0}（交付 ${t.delivered||0} / 失败 ${t.failed||0}） · 总 Token ${num(t.total_tokens)} · 原生回放 ${t.native_experiments||0} · L1 ${t.l1_audits||0} / L2 ${t.l2_reviews||0} / L3 ${t.l3_qualifications||0} · 调度 ${t.dispatch_runs||0} · 演化 ${t.evolution_runs||0}</p></section>`;
  const reqTable=report.requests?.length?`<section class="sheet pad"><h3>L0 生成算子与固定基线对照</h3><div class="table-wrap"><table><thead><tr><th>请求</th><th>状态</th><th>调用/尝试</th><th>Token</th><th>合法率</th><th>最佳 HPWL 改进</th><th>相对最优基线</th><th>每 1% 改进 Token</th></tr></thead><tbody>${report.requests.map(r=>`<tr><td><code>${esc(r.request_id)}</code></td><td>${esc(r.status)}</td><td>${r.cost.model_calls}/${r.cost.code_attempts}</td><td>${num(r.cost.total_tokens)}</td><td>${esc(pct(r.efficiency?.overall_legality_rate))}</td><td>${esc(pct(r.cost_effectiveness?.best_improvement_ratio))}</td><td>${esc(signedPct(r.baseline_comparison?.delta_vs_best_baseline))}</td><td>${num(r.cost_effectiveness?.tokens_per_improvement_percent)}</td></tr>`).join('')}</tbody></table></div></section>`:'';
  const genRows=(report.requests||[]).flatMap(r=>(r.generalization?.summary_by_case||[]).map(s=>({rid:r.request_id,...s})));
  const deliveredTools=(report.requests||[]).filter(r=>r.status==='delivered'&&r.tool_id);
  const genSection=(genRows.length||deliveredTools.length)?`<section class="sheet pad"><h3>跨设计多种子泛化复测（按案例去重）</h3>${genRows.length?`<div class="table-wrap"><table><thead><tr><th>案例</th><th>复测(认证)</th><th>Seeds</th><th>状态</th><th>HPWL mean±std</th><th>平均耗时 (s)</th><th>备注</th></tr></thead><tbody>${genRows.map(s=>`<tr><td>${esc(s.case_id)}</td><td>${s.runs_count} (${s.certified_runs})</td><td>${esc((s.seeds_tested||[]).join(',')||'7')}</td><td>${esc(s.latest_status)}</td><td>${s.mean_improvement_ratio!=null?`${(s.mean_improvement_ratio*100).toFixed(2)}% ± ${(s.std_improvement_ratio*100).toFixed(2)}%`:'—'}</td><td>${num(s.mean_sandbox_seconds)}</td><td>${esc(s.missing_target_ids?.length?'缺失: '+s.missing_target_ids.join(', '):s.delta_vs_best_baseline!=null?'vs 基线 '+signedPct(s.delta_vs_best_baseline):'—')}</td></tr>`).join('')}</tbody></table></div>`:'<p class="note">尚无跨设计复测记录。</p>'}${deliveredTools.length?`<div class="toolbar"><label>已交付工具<select id="tiered-tool">${deliveredTools.map(r=>opt(r.tool_id,r.tool_id,state.evalTool)).join('')}</select></label><label>复测案例<select id="tiered-case">${state.evalCases.map(c=>opt(c.id,`${c.case_id||c.id} (${c.macros} 宏)`,state.evalCase)).join('')}</select></label><label>Seeds<input id="tiered-seeds" value="${esc(state.evalSeeds)}" placeholder="7,11,13" maxlength="60"></label><button data-do="tiered-retest" ${state.evalRetest.busy?'disabled':''}>${state.evalRetest.busy?'复测中…':'运行多种子复测'}</button></div>`:''}${state.evalRetest.error?`<p class="error">${esc(state.evalRetest.error)}</p>`:''}</section>`:'';
  const nativeRows=report.native_experiments||[];
  const nativeSection=`<section class="sheet pad"><h3>L3 原生单阶段回放与收据同步</h3>${nativeRows.length?`<div class="table-wrap"><table><thead><tr><th>案例</th><th>实验</th><th>Baseline → 候选 DRC</th><th>Delta</th><th>回退规则</th><th>耗时 (s)</th><th>哈希</th></tr></thead><tbody>${nativeRows.map(n=>`<tr><td>${esc(n.case_id||'—')}</td><td><code>${esc(n.experiment_id||n.plan_id)}</code></td><td>${num(n.baseline_drc_total)} → ${num(n.candidate_drc_total)}</td><td>${n.drc_delta_total!=null?(n.drc_delta_total>=0?'+':'')+n.drc_delta_total:'—'}</td><td>${esc((n.regressed_rule_types||[]).join(', ')||'无')}</td><td>${num(n.native_seconds)}</td><td>${n.artifact_verified===true?'已核验':n.artifact_verified===false?'不匹配':'仅存档'}</td></tr>`).join('')}</tbody></table></div>`:'<p class="note">本 run 尚无原生单阶段回执。</p>'}<div class="toolbar"><label>远程任务 ID<input id="tiered-sync-task" value="${esc(state.evalTask)}" placeholder="remote-&lt;24位十六进制&gt;" maxlength="80"></label><button data-do="tiered-sync" ${state.evalSync.busy?'disabled':''}>${state.evalSync.busy?'同步中…':'同步原生收据'}</button></div>${state.evalSync.error?`<p class="error">${esc(state.evalSync.error)}</p>`:''}</section>`;
  const te=report.tiered_evidence||{};
  const l1=te.l1_pin_audits||[], l2=te.l2_quality_reviews||[], l3=te.l3_full_backend||[];
  const tieredSection=(l1.length||l2.length||l3.length)?`<section class="sheet pad"><h3>L1–L3 分层物理证据</h3>${l1.length?`<div class="table-wrap"><table><thead><tr><th>L1 案例</th><th>一致</th><th>原生 DBU</th><th>独立 DBU</th><th>偏差</th><th>HPWL (µm)</th></tr></thead><tbody>${l1.map(x=>`<tr><td>${esc(x.case_id||'—')}</td><td>${num(x.passed)}</td><td>${num(x.native_dbu)}</td><td>${num(x.independent_dbu)}</td><td>${num(x.difference_dbu)}</td><td>${num(x.hpwl_um)}</td></tr>`).join('')}</tbody></table></div>`:''}${l2.length?`<div class="table-wrap"><table><thead><tr><th>L2 案例</th><th>状态</th><th>门禁选择</th><th>允许布线</th><th>合格/候选</th></tr></thead><tbody>${l2.map(x=>`<tr><td>${esc(x.case_id||'—')}</td><td>${esc(x.status)}</td><td>${esc(x.selected||'无')}</td><td>${num(x.routing_allowed)}</td><td>${x.eligible_count}/${x.candidate_count}</td></tr>`).join('')}</tbody></table></div>`:''}${l3.length?`<div class="table-wrap"><table><thead><tr><th>L3 案例</th><th>状态</th><th>硬宏</th><th>阶段</th><th>布线 (s)</th><th>DRC</th><th>GDS 字节</th><th>DEF 回读</th></tr></thead><tbody>${l3.map(x=>`<tr><td>${esc(x.case_id||'—')}</td><td>${esc(x.status)}</td><td>${num(x.hard_macros)}</td><td>${x.stage_count}</td><td>${num(x.routing_seconds)}</td><td>${num(x.drc_violations)}</td><td>${num(x.gds_bytes)}</td><td>${num(x.routed_readback_semantic_match)}</td></tr>`).join('')}</tbody></table></div>`:''}</section>`:'';
  const evoSection=(report.evolution_runs||[]).length?`<section class="sheet pad"><h3>算法演化性价比与保真度</h3><div class="table-wrap"><table><thead><tr><th>演化任务</th><th>案例</th><th>提案方式</th><th>试验</th><th>精英</th><th>QoR 增益</th><th>总 Token</th><th>机时 (s)</th><th>Token/1%</th></tr></thead><tbody>${report.evolution_runs.map(e=>`<tr><td><code>${esc(e.id)}</code></td><td>${esc(e.case_id)}</td><td>${esc(e.proposer)}</td><td>${e.trials_completed}/${e.trials_total}</td><td>${esc(e.elite||'—')}</td><td>${esc(pct(e.cost_summary?.best_qor_gain_ratio))}</td><td>${num(e.cost_summary?.total_tokens)}</td><td>${num(e.cost_summary?.total_native_seconds)}</td><td>${num(e.cost_summary?.tokens_per_1pct_qor_gain)}</td></tr>`).join('')}</tbody></table></div>${report.evolution_runs.map(e=>fidelityMarkup(e.proxy_fidelity)).join('')}</section>`:'';
  const placementExtra=report.placement?`<section class="sheet pad">${costLedgerMarkup(report.placement.cost_summary)}${fidelityMarkup(report.placement.proxy_fidelity)}</section>`:'';
  const judgeSection=judgment?.status==='completed'?`<section class="sheet pad"><h3>LLM 建议性判断与宿主钳制审计</h3><p class="note">模型 ${esc(judgment.model)} · 仅建议性，不改变宿主验收。</p><div class="table-wrap"><table><thead><tr><th>请求</th><th>建议</th><th>作用域</th><th>宿主钳制</th><th>理由</th></tr></thead><tbody>${(judgment.verdicts||[]).map(v=>`<tr><td><code>${esc(v.request_id)}</code></td><td>${esc(v.recommendation)}</td><td>${esc(v.scope_note||'—')}</td><td>${v.host_clamped?'是':'否'}</td><td>${esc(v.reason)}</td></tr>`).join('')}</tbody></table></div>${judgment.host_clamps?.length?`<ul>${judgment.host_clamps.map(c=>`<li><code>${esc(c.request_id)}</code>：${esc(c.from??'缺失')} → ${esc(c.to)}（${esc(c.rule)}）</li>`).join('')}</ul>`:''}<p class="note">${esc(judgment.summary)}</p></section>`:'';
  return header+runMenu+summary+reqTable+genSection+tieredSection+nativeSection+evoSection+placementExtra+judgeSection+`<p class="note">${esc(report.limitations)}</p>`;
}
function roundComparison(round,report) {
  const rows=[...new Set([round.before,...round.parents.filter(p=>!round.slots.includes(p)),...round.slots].filter(Boolean))];
  return `<details class="sources round-results"><summary>比较本轮父代、子代与选代结果</summary>
  <p class="note">当轮目标值取自当时的选代记录，数值越小越好。右侧物理指标来自同一布线后协议。</p>
  <div class="table-wrap"><table><thead><tr><th>版本</th><th>当轮目标（${esc(round.unit||'未留存')}）</th><th>功耗 mW</th><th>Setup WNS / TNS ns</th><th>实例面积 µm²</th><th>实布线 µm</th><th>DRC</th><th>轮末结果</th></tr></thead><tbody>`+
    rows.map(slot=>{
      const c=report.candidates.find(x=>x.slot===slot);
      const m=c?.ppa||{};
      const outcome=!round.after?'未留存':slot===round.after?'精英':slot===round.before?'被替换':round.slots.includes(slot)?'未选中':'参与交叉';
      return `<tr><th scope="row">${esc(slot)}</th><td>${num(round.selection_values[slot])}</td><td>${num(m.power_mw)}</td><td>${num(m.setup_wns)} / ${num(m.setup_tns)}</td><td>${num(m.cell_area_um2)}</td><td>${num(m.wire_um)}</td><td>${num(m.drc_count)}</td><td>${outcome}</td></tr>`;
    }).join('')+'</tbody></table></div></details>';
}
function makerPage() {
  const intro=title('历史演化谱系','沿父子连线查看种子、算法改动与当轮精英。', '<a class="nav-link" href="/evolution">返回算法演化</a>');
  if(!state.archive)return intro+`<div class="toolbar">${archiveMenu()}</div><p class="note">${state.campaign?'正在读取谱系…':'暂无 Tool Maker 实验。'}</p>`;
  const {history:h,report:p}=state.archive;
  const r=h.rounds.find(a=>a.round===state.round), n=h.nodes.find(v=>v.slot===state.slot);
  if(!r||!n)return intro+'<p>尚无候选。</p>';
  const controls=`<div class="graph-controls"><button data-do="seeds">种子</button><button aria-label="上一轮" data-do="prev" ${r===h.rounds[0]?'disabled':''}>‹</button><label>轮次 <select id="round">${h.rounds.map(o=>opt(String(o.round),o.round?'第 '+o.round+' 轮':'初始种群',String(r.round))).join('')}</select></label><button aria-label="下一轮" data-do="next" ${r===h.rounds.at(-1)?'disabled':''}>›</button></div>`;
  return intro+`<div class="toolbar">${archiveMenu()}</div><section class="sheet"><div class="sheet-head"><h2>${r.round?'第 '+r.round+' 轮':'初始种群'}</h2>${controls}</div>
   <div class="graph-area"><p class="note">当轮目标 · ${esc(r.objective||'未留存')}　 轮末精英 · <strong>${esc(r.after||'未留存')}</strong></p><div class="graph-scroll">${roundGraph(h,r,n.slot)}</div>
   <div class="legend"><span>实际父子关系</span><span>轮末选择</span></div></div><div class="sheet-head actions"><button data-do="reflections" ${r.round?'':'disabled'}>查看历史轮内反思</button><button data-do="overview" aria-expanded="${state.overview}">${state.overview?'收起':'展开'}全程谱系 · ${h.rounds.length-1} 轮</button></div>
   ${state.overview?`<div class="overview">${allGraph(h,n.slot)}</div>`:''}${roundComparison(r,p)}</section>
   ${detail(n,h,p.candidates.find(c=>c.slot===n.slot),kind=>archived(n.slot,kind))}${sources()}`;
}
function setDefaults(id) {
  const p=state.catalog.profiles.find(v=>v.case===id)||state.catalog.profiles.find(v=>v.available)||state.catalog.profiles[0];
  state.case=p?.case||'';
  state.tools=Object.fromEntries((p?.stages||[]).map(s=>[s.id,s.tools.find(o=>o.available!==false)?.id||'']));
  state.requestId=null;
}
async function getCatalog() {
  const version=++catalogVersion, campaign=state.campaign;
  const c=await api('/api/lab/catalog'+(campaign?'?campaign='+enc(campaign):''));
  if(version!==catalogVersion)return;
  state.catalog=c;
  if(!profile()||!Object.keys(state.tools).length)setDefaults(state.case);
  render();
}
async function getArchive(slot) {
  const version=++archiveVersion;
  state.archive=null;
  if(!state.campaign){render();return;}
  const a=await api('/api/lab/archive/'+enc(state.campaign));
  if(version!==archiveVersion)return;
  state.archive=a;
  const n=a.history.nodes.find(n=>n.slot===slot)||a.history.nodes.find(n=>n.slot===a.report.best)||a.history.nodes.at(-1);
  state.slot=n?.slot||'';state.round=n?.round;
  state.baseline=a.report.candidates.some(c=>c.slot===n?.before)?n.before:'baseline';
  render();
}
async function selectJob(id,background=false) {
  const version=++jobVersion;
  state.run=id;
  if(!id){state.record=null;state.receipt=null;render();return;}
  const r=await api('/api/lab/runs/'+enc(id));
  const receipt=r.status==='completed'?await api(reportUrl(id,'dispatch-report.json')):null;
  if(version!==jobVersion)return;
  state.record=r; state.receipt=receipt;
  const open=$('job-evidence')?.open;
  if(background&&state.view==='dispatch'&&$('job-status-region')){
    $('job-status-region').innerHTML=jobPanel();renderRail();
  } else render();
  if(open&&$('job-evidence'))$('job-evidence').open=true;
}
function visit(view) {
  if(archivePage && view!=='maker'){const next=new URLSearchParams({view});if(state.campaign)next.set('evaluation',state.campaign);if(state.slot)next.set('candidate',state.slot);location.assign('/evaluation?'+next);return;}
  state.error='';$('notice').textContent='';state.view=view;syncUrl();render();
  window.scrollTo(0,0);
  if((view==='maker'||view==='reports'&&state.source==='archive')&&!state.archive&&state.campaign)getArchive(state.slot).catch(message);
  if(view==='tiered'){loadTieredList().then(()=>state.evalRunId?loadTieredRun(state.evalRunId):render()).catch(message);}
}
function setRound(number) {
  const r=state.archive.history.rounds.find(q=>q.round===number);
  if(!r)return;
  state.round=number;state.slot=r.slots.includes(r.after)?r.after:r.slots.at(-1);syncUrl();render();
}
async function openMemos() {
  const ver=++memoVersion;
  $('inspection-title').textContent='第 '+state.round+' 轮 · 历史轮内反思';
  $('inspection-body').innerHTML='<p class="note">正在读取提案与上下文…</p>';dialog.showModal();
  try {
    const m=await api('/api/lab/archive/'+enc(state.campaign)+'/reflection/'+state.round);
    if(ver===memoVersion && dialog.open)$('inspection-body').innerHTML='<p class="note">以下为生成候选前保存的反思与假设。各项实际变化见测评回执。</p>'+reflectionMarkup(m);
  } catch(e){if(ver===memoVersion)$('inspection-body').textContent=e.message;}
}
async function refreshList(){state.recent=(await api('/api/lab/runs')).runs; renderRail();}
async function submit() {
  if(state.submitting)return;
  state.submitting=true;state.error='';
  const p=profile();
  const config={case:p.case,tools:{...state.tools},campaign:p.case==='sky130_sram_pair'?state.campaign:null};
  const key='pending-dispatch:'+JSON.stringify(config);
  state.requestId ||= sessionStorage.getItem(key)||'dispatch-'+crypto.randomUUID().replaceAll('-','');
  config.id=state.requestId;
  sessionStorage.setItem(key,config.id);
  render();
  try {
    const r=await api('/api/lab/runs',config);
    state.run=r.id;state.record=r;state.receipt=null;
    state.requestId=null;sessionStorage.removeItem(key);await refreshList();syncUrl();
  } finally {state.submitting=false;render();}
  $('job-detail')?.scrollIntoView({block:'center'});
}
async function interact(e) {
  const b=e.target.closest('[data-view],[data-do],[data-run],[data-node],[data-report-slot],[data-seed-source]');
  if(!b)return;
  if(b.dataset.seedSource){
    const ver=++memoVersion;
    $('inspection-title').textContent='iEDA 种子程序';
    $('inspection-body').textContent='正在核对种子源码与编译回执…';dialog.showModal();
    try {
      const source=await api('/api/lab/seed-source/'+enc(b.dataset.seedSource));
      if(ver===memoVersion&&dialog.open)$('inspection-body').innerHTML=`<p><code>${esc(source.path)}</code></p><p class="note">SHA-256 · ${esc(source.sha256)}</p><pre class="seed-code" tabindex="0"><code>${esc(source.text)}</code></pre>`;
    } catch(error){if(ver===memoVersion)$('inspection-body').textContent=error.message;}
    return;
  }
  if(b.dataset.view){visit(b.dataset.view);return;}
  if(b.dataset.run){state.view='dispatch';await selectJob(b.dataset.run);syncUrl();$('job-detail')?.scrollIntoView({block:'center'});return;}
  if(b.dataset.node){const n=state.archive.history.nodes.find(n=>n.slot===b.dataset.node);state.slot=n.slot;state.round=n.round;syncUrl();render();return;}
  if(b.dataset.reportSlot){state.slot=b.dataset.reportSlot;state.source='archive';visit('reports');return;}
  const op=b.dataset.do;
  if(op==='submit')return submit();
  if(op==='catalog')return getCatalog();
  if(op==='retry')return boot();
  if(op==='job-report'){state.source='dispatch';visit('reports');return;}
  if(op==='refresh-job')return selectJob(state.run);
  if(op==='retry-stages'){const r=await api('/api/lab/runs/'+enc(state.run)+'/retry',{});await refreshList();await selectJob(r.id);syncUrl();return;}
  if(op==='cancel'||op==='resume'){await api('/api/lab/runs/'+enc(state.run)+'/'+op,{});await selectJob(state.run);return;}
  if(op==='reflections')return openMemos();
  if(op==='overview'){state.overview=!state.overview;render();return;}
  if(op==='seeds'){setRound(0);return;}
  if(op==='prev'||op==='next'){setRound(state.round+(op==='prev'?-1:1));return;}
  if(op==='to-maker'){location.assign('/evolution/archive?evaluation='+enc(state.campaign)+'&candidate='+enc(state.slot));return;}
  if(op==='tiered-refresh')return loadTieredRun(state.evalRunId,{refresh:true});
  if(op==='tiered-retest')return runTieredRetest();
  if(op==='tiered-sync')return runTieredSync();
  if(op==='export'){
    const {report,history}=state.archive,c=report.candidates.find(r=>r.slot===state.slot);
    download(state.campaign+'-'+c.slot+'.json',{experiment:state.campaign,scope:history.scope,weights:report.weights,
      fields:state.catalog.fields,measured:values(c),candidate:c,comparison:report.candidates.find(r=>r.slot===state.baseline),sources:state.catalog.papers});
  }
}
async function change(e) {
  const el=e.target;
  if(el.dataset.tool){state.tools[el.dataset.tool]=el.value;state.requestId=null;return;}
  if(el.id==='case'){setDefaults(el.value);render();return;}
  if(el.id==='campaign'){
    state.campaign=el.value;state.tools={};state.requestId=null;state.overview=false;
    await Promise.all([getCatalog(),getArchive('')]);syncUrl();return;
  }
  if(el.id==='source'){
    state.source=el.value;
    if(state.source==='dispatch'&&!state.run&&state.recent.length)await selectJob(state.recent[0].id);
    if(state.source==='archive'&&!state.archive&&state.campaign)await getArchive(state.slot);
    syncUrl();render();return;
  }
  if(el.id==='job-choice'){await selectJob(el.value);syncUrl();return;}
  if(el.id==='round'){setRound(Number(el.value));return;}
  if(el.id==='baseline'){state.baseline=el.value;render();return;}
  if(el.id==='candidate'){state.slot=el.value;state.round=state.archive.history.nodes.find(n=>n.slot===el.value).round;syncUrl();render();return;}
  if(el.id==='tiered-run'){await loadTieredRun(el.value);return;}
  if(el.id==='tiered-tool'){state.evalTool=el.value;return;}
  if(el.id==='tiered-case'){state.evalCase=el.value;return;}
}
document.addEventListener('input',e=>{if(e.target.id==='tiered-seeds')state.evalSeeds=e.target.value;if(e.target.id==='tiered-sync-task')state.evalTask=e.target.value;});
document.addEventListener('click',e=>interact(e).catch(message));
document.addEventListener('change',e=>change(e).catch(message));
document.addEventListener('keydown',e=>{if(['Enter',' '].includes(e.key)&&e.target.closest('g[data-node]')){e.preventDefault();interact(e).catch(message);}});
$('close-inspection').onclick=()=>dialog.close();
async function boot() {
  state.error='';$('notice').textContent='';
  const index=await api('/api/lab/index');
  state.campaigns=index.campaigns;state.recent=index.dispatches;
  if(state.campaign&&!state.campaigns.some(r=>r.id===state.campaign))throw Error('请求的实验档案不存在');
  state.campaign ||= [...state.campaigns].sort((a,b)=>b.placement.measured-a.placement.measured||b.updated-a.updated)[0]?.id||'';
  state.run ||= state.recent[0]?.id||'';
  if(query.has('run')&&state.view==='reports')state.source='dispatch';
  const needsArchive=state.view==='maker'||state.view==='reports'&&state.source==='archive';
  await Promise.all([getCatalog(),needsArchive?getArchive(state.slot):null,state.run?selectJob(state.run):null,state.view==='tiered'?loadTieredList().then(()=>state.evalRunId?loadTieredRun(state.evalRunId):null):null]);
  render();
}
setInterval(async()=>{
  if(document.hidden||refreshing||state.submitting||dialog.open)return;
  refreshing=true;
  try {
    if(state.catalog?.pending&&!document.activeElement?.matches('select'))await getCatalog();
    if(state.record&&['queued','running'].includes(state.record.status)&&(state.view==='dispatch'||state.source==='dispatch'&&state.view==='reports')){
      if(state.view==='dispatch'||!document.activeElement?.matches('select'))await selectJob(state.run,true);
      await refreshList();
    }
  }catch(e){$('notice').textContent=e.message;}finally{refreshing=false;}
},5000);
if(archivePage){
  document.title='历史演化谱系 · 算法演化';
  document.querySelector('.top-path').textContent='/　算法演化　/　历史谱系';
  document.querySelector('.rail nav').innerHTML='<a class="nav-link" href="/evolution">演化任务</a><a class="nav-link" href="/evolution?view=knowledge">跨任务经验</a><a class="nav-link" aria-current="page" href="/evolution/archive">历史谱系</a><a class="nav-link" href="/evaluation">工具测评</a>';
}
boot().catch(message);
