import {esc,allGraph,opName} from './lineage.js';
import {request,statuses,memoryCard,patternList} from './layout-picker.js';

const $=id=>document.getElementById(id), endpoint='/api/lab/evolution', q=new URLSearchParams(location.search);
const id=q.get('task'), knowledge=q.get('view')==='knowledge', content=$('content'), dialog=$('reflection');
let task,selected=q.get('candidate')||'',tasks=[],memory=[],patterns=[],busy=false;
const enc=encodeURIComponent;
const metricNames={power_mw:['功耗','mW'],setup_wns:['Setup WNS','ns'],setup_tns:['Setup TNS','ns'],hold_wns:['Hold WNS','ns'],cell_area_um2:['实例面积','µm²'],native_hpwl_um:['HPWL','µm'],wire_um:['实际布线长','µm'],drc_count:['布线 DRC','项'],stwl_um:['STWL','µm'],peak_density:['峰值密度',''],overlap_count:['重叠违规','项'],row_count:['行与站点违规','项']};
const fmt=v=>v==null?'未测':typeof v==='number'?v.toLocaleString('en-US',{maximumFractionDigits:6}):String(v);
const link=s=>'/evolution?task='+enc(s.id);
const report=t=>'/evaluation?view=reports&run='+enc(t.evaluation);
const fact=(label,value)=>'<div><small>'+esc(label)+'</small><strong>'+esc(value)+'</strong></div>';
function error(e){$('notice-line').textContent=e.message||String(e);}
function listing(){
  $('recent').innerHTML=tasks.slice(0,8).map(s=>'<a class="recent" href="'+link(s)+'" aria-current="'+(s.id===id)+'">'+esc(s.case)+'<small>'+esc(statuses[s.status])+' · '+esc(s.id.slice(-8))+'</small></a>').join('')||'<p class="muted">尚无演化任务</p>';
  const box=$('list');if(!box)return;
  box.innerHTML=tasks.length?'<div class="table-wrap"><table class="task-list"><thead><tr><th>设计案例</th><th>轮数上限</th><th>当前精英</th><th>状态</th></tr></thead><tbody>'+tasks.map(s=>'<tr><td><a href="'+link(s)+'">'+esc(s.case)+' · '+esc(s.id.slice(-8))+'</a></td><td>'+s.rounds+'</td><td>'+esc(s.elite||'等待种子测评')+'</td><td>'+esc(statuses[s.status])+'</td></tr>').join('')+'</tbody></table></div>':'<p class="note">选择种子和案例后，第一轮的实测记录会出现在这里。</p>';
}
async function list(){tasks=(await request(endpoint+'/list')).tasks;listing();}
function evidenceLink(t){
  return '<a href="'+report(t)+'">测评报告与原生回执</a>';
}
function firstView(){
  content.innerHTML='<layout-picker mode="evolve"></layout-picker><section class="evo-section"><div class="section-heading"><h2>演化任务</h2><a href="/evolution/archive">打开历史谱系</a></div><div id="list"></div></section>';
  listing();
}
function knowledgePage(){
  $('heading').textContent='跨任务经验';$('intro').textContent='每个完成的独立任务贡献一条带回执的经验，按测量协议、工艺和硬宏规模检索。';
  const distinct=new Set(memory.map(r=>r.case)).size;
  content.innerHTML='<section class="sheet"><div class="sheet-head"><h2>经验库</h2><small>'+memory.length+' 条任务经验 · '+distinct+' 个案例</small></div><div class="pad"><label>筛选案例、工艺或硬宏类别　<input class="history-filter" type="search" id="find-memory"></label><div id="memory-patterns"></div><div id="memory-rows"></div></div></section>';
  function show(){const term=$('find-memory').value.toLowerCase();const rows=memory.filter(r=>[r.case,r.features.pdk,r.features.topology,r.features.category,r.task].join(' ').toLowerCase().includes(term));const ids=new Set(rows.map(r=>r.task));$('memory-patterns').innerHTML=patternList(patterns.filter(g=>g.sources.some(t=>ids.has(t))));$('memory-rows').innerHTML=rows.length?rows.map(memoryCard).join(''):'<p class="note">没有匹配的已完成任务。</p>';}
  $('find-memory').addEventListener('input',show);show();
}
function history(s){
  const rounds=[];
  for(const n of s.trials){
    let r=rounds.find(r=>r.round===n.round);
    if(!r){r={round:n.round,slots:[],before:n.before,after:null};rounds.push(r);}
    r.slots.push(n.slot);r.after=n.after||r.after;
  }
  return {nodes:s.trials,rounds};
}
function node(t){
  if(!t)return '';
  const parent=task.trials.find(n=>n.slot===t.parents[0]);
  const paired=Object.entries(t.policy).map(([k,v])=>k+' '+(parent&&parent.policy[k]!==v?parent.policy[k]+' → ':'')+v+'%').join('　');
  return '<section class="sheet evo-section"><div class="sheet-head"><h2>'+esc(t.slot)+'</h2><small>'+esc(opName(t))+'</small></div><div class="pad"><p>父代　'+esc(t.parents.join('、')||t.rationale)+'</p><p class="evo-data">'+esc(paired)+'</p><div class="evo-meta"><span>选代　'+esc(t.before||'—')+' → '+esc(t.after||'等待回执')+'</span>'+evidenceLink(t)+'</div><div class="evo-facts">'+fact('本任务归一化 QoR ↓',fmt(t.score))+Object.entries(metricNames).map(([k,[label,unit]])=>fact(label+(unit?' · '+unit:''),fmt(t.values?.[k]))).join('')+'</div></div></section>';
}
function draw(){
  const s=task,h=history(s);
  if(!h.nodes.some(n=>n.slot===selected))selected=s.elite||h.nodes.at(-1)?.slot||'';
  const n=h.nodes.find(n=>n.slot===selected);
  $('heading').textContent=s.case.id;$('intro').textContent='布局算法演化 · '+s.id.slice(-8);$('new-task').hidden=false;
  const finished=s.trials.filter(t=>t.operator==='mutation'&&t.status==='completed').length;
  const stop=['queued','running','paused'].includes(s.status)?'<button data-control="cancel">取消任务</button>':'';
  const resume=['paused','running','queued'].includes(s.status)?'<button data-control="resume">重连任务</button>':'';
  content.innerHTML='<div class="evo-meta"><span class="status">'+esc(statuses[s.status]||s.status)+'</span><span>完成 '+finished+' / '+s.params.rounds+' 轮</span><span>精英　'+esc(s.elite||'等待测评')+'</span>'+resume+stop+'</div><p class="note">所选种子　'+esc(s.seeds.macro.label)+'　＋　'+esc(s.seeds.standard.label)+'　｜　提案方式　'+esc(s.params.proposer)+'</p>'+
    (s.reason||s.error?'<p class="warn">'+esc(s.reason||s.error)+'</p>':'')+
    '<section class="sheet evo-section"><div class="sheet-head"><h2>演化谱系</h2><small>种子 → 交叉 → 精英变异</small></div><div class="pad"><div class="toolbar"><button data-memo="short">任务内短期反思</button><button data-memo="long">跨任务长期反思</button></div><div class="graph-scroll">'+(h.nodes.length?allGraph(h,selected):'<p>正在准备种子测评。</p>')+'</div></div></section>'+node(n);
}
async function showMemo(kind){
  $('reflection-heading').textContent=kind==='short'?'任务内短期反思':'跨任务长期反思';
  const s=task,box=$('reflection-body');
  if(kind==='short'){
    box.innerHTML='<p class="note">交叉先比较双亲。变异读取交叉回执，后续轮次继续使用本任务的反馈。</p>'+s.trials.filter(t=>t.operator!=='initial'||s.short.some(x=>x.slot===t.slot)).map(t=>{
      const feedback=s.short.find(r=>r.slot===t.slot);
      return '<article class="memo"><h3>'+esc(t.slot)+'</h3><p>'+esc(t.rationale)+'</p>'+(t.hypothesis?'<small>待检验假设</small><p>'+esc(t.hypothesis)+'</p>':'')+'<small>实际反馈</small><p>'+esc(feedback?.text||'等待服务器测评')+'</p>'+(feedback?'<p class="evo-data">'+esc(JSON.stringify(feedback.delta))+'</p>':'')+evidenceLink(t)+'</article>';
    }).join('')+(s.short.length?'':'<p>第一对父代测完后会形成首条对照反馈。</p>');
  }else{
    box.innerHTML='<h3>任务启动时读入</h3><p class="note">保持这批其他任务的经验固定，便于复现每次提案。</p>'+(s.prior.length?s.prior.map(memoryCard).join(''):'<p>启动时没有同协议、同类案例的可用经验。</p>')+'<h3>本任务贡献</h3><div id="contribution">'+(s.status==='completed'?'正在读取任务经验…':'任务完成后才汇总本次实测。')+'</div>';
  }
  dialog.showModal();
  if(kind==='long'&&s.status==='completed'){
    const records=(await request(endpoint+'/knowledge?case='+enc(s.case.id))).records;
    const mine=records.find(r=>r.task===s.id),target=$('contribution');
    if(target)target.innerHTML=mine?memoryCard(mine):'正在归档，请刷新。';
  }
}
async function refresh(){if(id){task=await request(endpoint+'/'+enc(id));draw();}await list();}
async function start(){
  document.querySelector('[data-page="'+(knowledge?'knowledge':'tasks')+'"]').setAttribute('aria-current','page');
  if(knowledge){const data=await request(endpoint+'/knowledge');memory=data.records;patterns=data.patterns;knowledgePage();}
  else if(!id)firstView();
  await refresh();
}
content.addEventListener('click',e=>{
  const b=e.target.closest('[data-control],[data-node],[data-memo]');if(!b)return;
  if(b.dataset.node){selected=b.dataset.node;historyUrl();draw();}
  if(b.dataset.memo)showMemo(b.dataset.memo).catch(error);
  if(b.dataset.control&&!busy){busy=true;request(endpoint+'/'+enc(id)+'/'+b.dataset.control,{}).then(refresh).catch(error).finally(()=>busy=false);}
});
function historyUrl(){const url=new URL(location.href);url.searchParams.set('candidate',selected);window.history.replaceState(null,'',url);}
content.addEventListener('keydown',e=>{if(['Enter',' '].includes(e.key)&&e.target.hasAttribute('data-node')){e.preventDefault();e.target.dispatchEvent(new MouseEvent('click',{bubbles:true}));}});
$('close-reflection').onclick=()=>dialog.close();
setInterval(async()=>{if(!id||!task||!['queued','running'].includes(task.status)||busy||document.hidden||dialog.open)return;busy=true;try{await refresh();}catch(e){error(e);}finally{busy=false;}},5000);
start().catch(error);
