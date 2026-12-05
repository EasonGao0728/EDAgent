import {renderMarkdown} from './markdown.js';
const $=(q,root=document)=>root.querySelector(q);
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const glyphs={chip:'M5 5h14v14H5zM9 1v4m6-4v4M9 19v4m6-4v4M1 9h4m-4 6h4m14-6h4m-4 6h4M9 9h6v6H9z',chat:'M3 4h18v13H9l-6 4z',grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',spark:'m12 2 2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z',folder:'M3 6h7l2 2h9v12H3zM3 6V4h7l2 2',file:'M5 3h9l5 5v13H5zM14 3v6h5M8 13h8m-8 4h6',play:'m8 4 12 8-12 8z',stop:'M6 6h12v12H6z',arrow:'M12 19V5m-6 6 6-6 6 6',chevron:'m9 5 7 7-7 7',layers:'m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5',activity:'M2 12h5l3-8 4 16 3-8h5',clock:'M12 8v5l4 2M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',settings:'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2',check:'m5 12 4 4L19 6',close:'m6 6 12 12M6 18 18 6',plus:'M12 5v14M5 12h14',download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',code:'m8 6-6 6 6 6m8-12 6 6-6 6m-3-15-2 18',target:'M2 12h5m10 0h5M12 2v5m0 10v5M19 12a7 7 0 1 1-14 0 7 7 0 0 1 14 0',terminal:'m4 6 6 6-6 6M12 18h8'};
const icon=n=>`<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${glyphs[n]||glyphs.grid}" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const labels={library:['grid','Tool Library'],sessions:['chat','设计会话'],task:['target','任务与验收'],context:['layers','上下文'],layout:['grid','物理版图'],artifacts:['folder','设计产物'],evaluation:['activity','工具测评'],evolution:['layers','算法演化'],tools:['terminal','工具轨迹'],reasoning:['spark','行动依据'],acting:['play','执行状态'],logs:['code','运行日志']};
let toolLibrary=null,toolResults=null,toolQuery='',toolStage='',libraryBusy=false;
let evalRuns=null,evalData=null,evalRun=null,evalBusy=false,evalCases=null,evalTool='',evalCase='',evalRetest={busy:false,result:null,error:null};
let s=null,sessions=[],models=[{slug:'gpt-6-astra',display_name:'GPT-6 Astra'}],apiConfig={configured:false};
let lastCaseSuggestion=null, packageChoice=null, packageList=[], remote=null, probing=false;
let panel=null,collapsed=false,selection=new Set(),context='',provider='subscription',model='gpt-6-astra',effort='high',uploading=false,polling=false;
const activeJob=()=>s?.job&&!['completed','failed','cancelled','lost'].includes(s.job.status);
const bytes=n=>n>1024*1024?(n/1024/1024).toFixed(1)+' MB':Math.ceil((n||0)/1024)+' KB';
function toast(message){$('#toast').textContent=message;$('#toast').classList.add('show');clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('#toast').classList.remove('show'),6000);}
async function api(url,body){const r=await fetch(url,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const data=await r.json();if(!r.ok)throw Error(data.error||'请求失败');return data;}
const route=action=>`/api/sessions/${s.id}${action?'/'+action:''}`;
function modelOptions(){const choices=provider==='api'?(apiConfig.models||[]).map(slug=>({slug,display_name:slug})):models;return (model&&!choices.some(m=>m.slug===model)?[{slug:model},...choices]:choices).map(m=>`<option value="${esc(m.slug)}" ${model===m.slug?'selected':''}>${esc(m.display_name||m.slug)}</option>`).join('');}
function status(){const a={...s.status};
  if(!s.busy&&s.qualification&&!s.artifacts.length){
    const q=s.qualification;
    const blocked=['failed','interrupted'].includes(q.phase)||q.continuation?.phase==='failed';
    a.title=blocked?'服务器作业需要处理':'服务器资格作业进行中';
    a.detail=q.continuation?.error||q.backend?.stage||q.progress?.at(-1)||q.run;
  }else if(s.job?.status==='queued'&&s.job.queue_position){
    a.title='已排队 · 第 '+s.job.queue_position+' 位';
    a.detail='服务器空闲后自动执行 · '+s.job.job_id;
  }else if(!s.busy&&s.job&&['idle','waiting','interrupted'].includes(a.phase)){
    const titles={running:'服务器作业执行中',queued:'服务器正在启动作业',completed:'服务器作业已完成',failed:'服务器作业失败',cancelled:'服务器作业已取消',lost:'服务器作业需核查'};
    a.title=titles[s.job.status]||a.title;
    a.detail=s.job.error||s.job.job_id;
  }return `<div class="activity-leading"><span class="${s.busy?'status-spinner':'status-dot'}"></span><div class="activity-copy"><strong>${esc(a.title)}</strong><span title="${esc(a.detail)}">${esc(a.detail)}</span></div></div><div class="activity-trailing"><span class="activity-source">${esc(s.busy?s.model:model)} · ${esc(s.busy?s.effort:effort)}</span><span class="activity-time mono">${s.busy?Math.floor((Date.now()-a.at)/1000)+'s':''}</span><button class="icon-btn" data-panel="tools" aria-label="查看执行过程">${icon('chevron')}</button></div>`;}
function intro(){return `<div class="conversation-intro"><span class="intro-mark">${icon('chip')}</span><div><span class="label">EDAgent / DESIGN COPILOT</span><h1>从设计意图，到可验证的结果。</h1><p>对话定义目标，工具执行设计。每一步，都有真实证据。</p></div></div>`;}
function displayUrl(file){return file.kind==='preview'&&file.name==='placement.svg'?file.url+'?view=compact':file.url;}
function shortReviewCard(){
  if(!s.qualification?.delivery || !s.artifacts.length)return '';
  const q=s.shortReview,trial=q?.trial;
  const format=n=>Number(n).toLocaleString('en-US');
  const buttons={diagnose:'诊断金属短路',repair:'局部修复并复验',status:'查看复验进度'};
  const next=!q?'diagnose':q.status==='proposal_ready'?'repair':q.status==='diagnosis_available'?'diagnose':'status';
  const regions=q?.hotspots?.[0];
  const details=q?`<p>短路最多的区域 · ${esc(regions.bounds_um.join(' / '))} µm（左、下、右、上），共 ${format(regions.count)} 项。</p>`:'';
  const comparison=q?.attribution?.metal_short;
  const delta=comparison?`<p>按引脚连通分量还原的补线前版图 · 原有 ${format(comparison.common)}，新增 ${format(comparison.added)}，消失 ${format(comparison.removed)}。</p>`:'';
  const result=trial?`<p><strong>${trial.status==='accepted'?'已接受局部候选':'已回退局部候选'}</strong> · 全片 DRC ${format(trial.total_before)} → ${format(trial.total_after)}，金属短路 ${format(trial.before.metal_short)} → ${format(trial.after.metal_short)}。</p><p>变更网络 ${esc(trial.subset_net)} · ${format(trial.whole_chip_graph.net_count)} 条网复验，开路 ${trial.whole_chip_graph.disconnected_nets}，悬浮几何 ${trial.whole_chip_graph.floating_primitives}。</p>`:'';
  const files=s.artifacts.filter(a=>a.name.startsWith('bp-multi-hotspot.'));
  const links=files.length?`<div class="delivery-links">${files.map(a=>`<a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.name)}</a>`).join('')}</div>`:'';
  const state=q?.status==='running'?'<p>服务器正在执行，可查询同一作业。</p>':q?.status==='failed'?`<p>${esc(q.detail)}</p>`:'';
  return `<div class="task-summary short-review"><strong>bp_multi · 金属短路复验</strong>${details}${delta}${result}${state}${links}<button class="btn" data-action="short-${next}" ${s.busy?'disabled':''}>${buttons[next]}</button></div>`;
}
function qualificationCard(){
  const q=s.qualification;if(!q)return '';
  const follow=q.continuation||{},files=(s.artifacts||[]).filter(a=>Object.hasOwn(q.delivery?.files||{},a.name));
  const phase=files.length?'本地交付已校验':follow.phase==='failed'||q.phase==='failed'?'运行中断':follow.phase==='backend'?(q.backend?.stage||'后端检查'):follow.phase==='route_readback'?'布线 DEF 回读':q.phase==='running'?'服务器布线中':'等待下游核验';
  const detail=q.native_failure||follow.error||((q.progress||[]).at(-1)||'正在读取原生日志');
  const timeCST=seconds=>new Date(seconds*1000).toLocaleTimeString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
  const budget=q.budget?.unlimited?'<p>原两小时总时限未通过 · 本次续跑无耗时上限</p>':q.budget?.original_result==='deadline_exceeded'?`<p>原两小时总时限未通过 · 追加后截止 ${esc(timeCST(q.budget.expires_at))}（北京时间）${q.phase==='running'&&q.budget.native_deadline?' · 本次布线截止 '+esc(timeCST(q.budget.native_deadline)):''}</p>`:'';
  const retry=/^recovery-v17-r([1-9]\d*)$/.exec(q.attempt);
  const checkpoint=retry?`V17 · 第 ${retry[1]} 次分区检查点续接`:q.attempt==='recovery-v17'?'V17 · 从详细布线第 128 个分区续接':q.attempt==='recovery-v16'?'V16 · 从轨道分配续接，分批保存详细布线':q.attempt==='recovery-v14'?'V14 · 从轨道分配检查点续接':q.attempt==='recovery-v13'?'V13 · 从空间布线检查点续接':q.attempt==='recovery-v12'?'V12 · 从层分配检查点续接':'复用合法化检查点';
  return `<div class="task-summary"><div class="flex between"><strong>bp_multi · ${esc(phase)}</strong><span>${checkpoint}</span></div><p>${q.iteration?`第 ${esc(q.iteration.round)} / ${esc(q.iteration.total)} 轮 · `:''}${esc(detail)}</p><p>引脚核验 · ${q.pa_verified?'已通过':'待验证'} ｜ 已写入路由检查点 · ${esc(q.states?.join('、')||'暂无')}</p>${budget}${files.length?`<p>独立 DRC · ${esc(q.delivery?.drc_count)} 项</p><div class="delivery-links">${files.map(a=>`<a href="${esc(displayUrl(a))}" target="_blank" rel="noopener">${esc(a.name)}</a>`).join('')}</div>`:''}</div>`;
}
function taskCard(){if(!s.task)return qualificationCard();const t=s.task,done=t.plan?.filter(p=>p.status==='validated').length||0,total=t.plan?.length||0;return `<div class="task-summary"><div class="flex between"><span class="green">${icon(t.goal_certified?'check':'activity')} ${esc(t.contract?.case_id||'iEDA 任务')}</span><button data-panel="task">${done} / ${total} 阶段 ${icon('chevron')}</button></div><div class="stage-strip">${(t.plan||[]).map(p=>`<span class="${p.status==='validated'?'done':''}" title="${esc(p.stage+' · '+p.status)}"></span>`).join('')}</div><p>${t.download_verified?'交付文件 SHA256 已核验 · 质量结论见专项报告':t.goal_certified?'主流程目标已完成 · 等待本地交付与专项质量结论':esc(activeJob()?(s.job.queue_position?'等待执行 · 排队第 '+s.job.queue_position+' 位':s.job.status):t.phase)}</p>${s.artifacts.length?`<div class="delivery-links">${s.artifacts.map(a=>`<a href="${esc(displayUrl(a))}" target="_blank" rel="noopener">${icon(a.kind==='report'?'file':a.kind==='preview'?'grid':'download')}${esc(a.name)}</a>`).join('')}</div>`:''}</div>`;}
function conversation(){return `${intro()}${!s.messages.length?`<div class="welcome-cards"><button data-action="example"><span>服务器案例库</span><strong>选择现有案例 ${icon('chevron')}</strong><p>按规模、宏数量和可执行任务筛选。</p></button><button data-action="upload"><span>本地文件</span><strong>自定义输入案例 ${icon('chevron')}</strong><p>查看输入清单，上传自己的设计文件。</p></button></div>`:''}${s.messages.map(m=>`<article class="message ${m.role==='user'?'user':''}"><div class="by">${m.role==='assistant'?icon('spark'):''}<strong>${m.role==='assistant'?'EDAgent':'你'}</strong><span>${m.role==='assistant'?(m.model?esc(m.model+' · '+m.effort):'工作台') :''}</span></div><div class="body">${m.role==='assistant'?renderMarkdown(m.text,s.artifacts):esc(m.text)}</div>${m.attachments?.length?`<div class="attachment-chips">${m.attachments.map(f=>`<span>${icon('file')}${esc(f.name)}</span>`).join('')}</div>`:''}</article>`).join('')}${taskCard()}${shortReviewCard()}${s.busy?`<div class="turn-progress-card"><div class="flex"><span class="status-spinner"></span><strong>${esc(s.status.title)}</strong></div><div class="turn-current">${esc(s.status.detail)}</div><button class="turn-details" data-panel="tools">查看真实工具轨迹 ${icon('chevron')}</button></div>`:''}${['failed','interrupted','cancelled','model_paused'].includes(s.status.phase)?`<div class="error-card">${esc(s.status.title)}<p>${esc(s.status.detail)}</p>${s.status.phase==='model_paused'&&!s.busy?'<button class="btn" data-action="resume-model">从当前进度继续</button>':''}</div>`:''}`;}
function render(){if(!s)return;const prompt=$('#prompt'),draft=prompt?.value||'',focused=document.activeElement===prompt,range=prompt?[prompt.selectionStart,prompt.selectionEnd]:[0,0];const scroll=$('.conversation-scroll'),atBottom=!scroll||scroll.scrollHeight-scroll.scrollTop-scroll.clientHeight<90,top=scroll?.scrollTop||0;const inspectorTop=$('.inspector-content')?.scrollTop||0;const expanded=[...document.querySelectorAll('details[data-event][open]')].map(el=>el.dataset.event);
  $('#app').innerHTML=`<div class="chat-shell ${panel?'inspector-open':''} ${collapsed?'nav-collapsed':''}"><aside class="chat-nav"><div class="nav-brand"><span class="brand-mark">${icon('chip')}</span><strong>EDAgent</strong><button class="icon-btn" data-action="collapse" aria-label="折叠侧栏">${icon('layers')}</button></div><button class="nav-project" data-action="new"><span class="project-dot"></span><span>新建设计会话<small>LOCAL AGENT / REMOTE iEDA</small></span>${icon('plus')}</button><button class="nav-link selected" data-panel="sessions" title="设计会话">${icon('chat')}<span>设计会话</span><small class="nav-count">${sessions.length}</small></button><div class="nav-group-label">设计工作区</div><nav>${['task','library','context','layout','artifacts','evaluation','evolution'].map(nav).join('')}</nav><div class="nav-group-label">执行观察</div><nav>${['tools','reasoning','acting','logs'].map(nav).join('')}</nav><div class="nav-bottom"><button class="nav-link" data-action="login" title="模型与登录">${icon('settings')}<span>模型与登录</span></button><div class="nav-account"><div class="avatar">EDA</div><div><strong>EDAgent</strong><small>DSH 共享内核 · v0.3</small></div><span class="dot"></span></div></div></aside>
  <main class="chat-main"><header class="chat-topbar"><div class="flex"><button class="icon-btn mobile-nav-toggle" data-action="collapse" aria-label="展开侧栏">${icon('layers')}</button><div><h2>设计对话 <span>/</span><small>${esc(s.task?.contract?.case_id||'NEW DESIGN')}</small></h2><p>INTENT → EXECUTION → EVIDENCE</p></div></div><div class="flex"><span class="remote-health" id="remote-health"></span><button class="btn subtle" data-action="new">${icon('plus')}新会话</button></div></header><div class="agent-body conversation-scroll"><div class="conversation-column">${conversation()}</div></div>
  <div class="chat-bottom"><div class="chat-bottom-inner"><div class="agent-status" role="status" aria-live="polite">${status()}</div><div class="composer"><form id="chat-form" class="compose-box"><div class="input-bar"><button class="btn subtle" type="button" data-action="inputs" ${s.busy||uploading?'disabled':''}>${icon('folder')}设计输入</button>${packageChoice?`<button type="button" data-action="clear-case" aria-label="移除所选案例">${esc(packageChoice.id)} ×</button>`:inputSummary()}</div><div class="attachment-chips">${s.uploads.filter(f=>selection.has(f.attachmentId)).map(f=>`<button type="button" data-remove="${f.attachmentId}" title="移除此轮附件">${icon('file')}${esc(f.name)} ${icon('close')}</button>`).join('')}</div><textarea id="prompt" aria-label="发送设计任务" placeholder="描述你的设计目标，或继续补充要求…" rows="3" maxlength="16000"></textarea><div class="compose-bottom"><div class="flex model-controls"><button type="button" class="icon-btn" data-action="upload" aria-label="添加设计输入文件" ${s.busy||uploading?'disabled':''}>${icon('plus')}</button><select id="provider" aria-label="模型连接" ${s.busy?'disabled':''}><option value="subscription" ${provider==='subscription'?'selected':''}>ChatGPT 订阅</option>${apiConfig.configured?`<option value="api" ${provider==='api'?'selected':''}>API 连接</option>`:''}</select><select id="model" aria-label="模型" ${s.busy?'disabled':''}>${modelOptions()}</select><select id="effort" aria-label="推理强度" ${s.busy?'disabled':''}>${(provider==='api'?['none','low','medium','high','xhigh','max']:['low','medium','high','xhigh','max']).map(e=>`<option ${effort===e?'selected':''}>${e}</option>`).join('')}</select></div><button class="send" type="${s.busy?'button':'submit'}" ${s.busy?'data-action="stop"':''} aria-label="${s.busy?'停止回复':'发送消息'}" ${uploading?'disabled':''}>${icon(s.busy?'stop':'arrow')}</button></div></form><div class="compose-hint"><span>${uploading?'正在保存并计算附件 SHA256…':'Enter 发送 · Shift + Enter 换行'}</span>${activeJob()?'<button data-action="cancel-job">取消远程作业</button>':'<button data-action="login">模型与登录 ↗</button>'}</div></div></div></div></main>
  ${panel?`<aside class="inspector" aria-label="${labels[panel][1]}侧边面板"><header class="inspector-header"><h2>${icon(labels[panel][0])} ${labels[panel][1]}</h2><button class="icon-btn" data-action="close-panel" aria-label="关闭侧边面板">${icon('close')}</button></header><div class="inspector-content">${inspector()}</div><footer>数据来自当前会话 <button data-action="export">导出记录 ${icon('download')}</button></footer></aside>`:''}</div><input type="file" id="file-input" multiple hidden aria-label="选择设计输入文件">`;
  $('#prompt').value=draft;if(focused){$('#prompt').focus();$('#prompt').setSelectionRange(...range);}const area=$('.conversation-scroll');area.scrollTop=atBottom?area.scrollHeight:top;if($('.inspector-content'))$('.inspector-content').scrollTop=inspectorTop;for(const id of expanded){const el=document.querySelector('details[data-event="'+id+'"]');if(el)el.open=true;}bind();
}
function nav(p){return `<button class="nav-link ${panel===p?'active':''}" data-panel="${p}" title="${labels[p][1]}">${icon(labels[p][0])}<span>${labels[p][1]}</span>${p==='tools'?`<small class="nav-count">${s.events.filter(e=>e.type==='tool_start').length}</small>`:''}</button>`;}
const empty=text=>`<div class="panel-empty">${icon('layers')}<p>${text}</p></div>`;
const pretty=value=>`<pre class="json-view">${esc(JSON.stringify(value,null,2))}</pre>`;
function inspector(){
  if(panel==='library')return renderToolLibrary();
  if(panel==='evaluation')return renderEvaluation();
  if(panel==='sessions')return `<button class="btn" data-action="new">${icon('plus')}新会话</button><div class="session-list">${sessions.map(v=>`<button class="session-item ${s.id===v.id?'selected':''}" data-session="${v.id}"><strong>${esc(v.title)}</strong><span>${esc(v.status.title)} · ${new Date(v.updated).toLocaleString()}</span></button>`).join('')}</div><a class="legacy-link" href="/prototype" target="_blank" rel="noopener">打开保留的独立原型 ↗</a><p class="panel-note">原 DSH 桌面入口保持不变，可与此工作台分别运行。</p>`;
  if(panel==='context')return `${s.decisionContext?`<h3>主 Agent 七部分决策上下文</h3><p class="panel-note">最近一次模型调用的实际上下文快照。子目标条件由宿主检查；反思是有证据引用的未验证假设，不覆盖任务约束。</p>${Object.entries(s.decisionContext.sections).map(([key,value],i)=>`<details><summary>${i+1}. ${esc(({goal_constraints:'目标与约束',current_facts:'当前事实',current_subgoal:'当前子目标与完成条件',available_actions:'可用动作',retrieved_knowledge:'检索知识与经验',attempts_feedback:'尝试、反馈与反思',decision_output:'本轮决策输出要求'})[key]||key)}</summary>${pretty(value)}</details>`).join('')}`:'<p class="panel-note">发送消息后显示本轮实际组装的七部分决策上下文。</p>'}<h3 class="section-title">本轮补充上下文</h3><p class="panel-note">作为设计参考传给模型。输入文件与正式任务契约由宿主冻结。</p><textarea id="context-text" rows="6" maxlength="20000" aria-label="设计上下文">${esc(context)}</textarea><button class="btn" data-action="save-context">保存上下文</button><h3 class="section-title">会话输入 · ${s.uploads.length} 个文件</h3>${s.uploads.map(f=>`<label class="file-row"><input type="checkbox" data-attachment="${f.attachmentId}" ${selection.has(f.attachmentId)?'checked':''} ${s.busy?'disabled':''}><span>${esc(f.name)}<small>${bytes(f.bytes)} · ${f.attachmentId.slice(7,19)}…</small></span></label>`).join('')}<button class="btn" data-action="upload" ${s.busy?'disabled':''}>${icon('plus')}添加输入文件</button>${s.task?`<h3 class="section-title">冻结契约</h3>${pretty(s.task.contract)}`:''}`;
  if(panel==='task')return s.task?`<div class="fact-pair"><span>目标</span><strong>${esc(s.task.contract?.goal)}</strong></div><div class="fact-pair"><span>执行位置</span><strong>SSH 服务器</strong></div><div class="fact-pair"><span>目标认证</span><strong>${s.task.goal_certified?'已认证':'尚未认证'}</strong></div><div class="fact-pair"><span>本地交付</span><strong>${s.task.download_verified?'SHA256 已验证':'未交付'}</strong></div><div class="stage-list">${(s.task.plan||[]).map((p,i)=>`<div class="stage ${p.status==='validated'?'done':''}"><span>${p.status==='validated'?icon('check'):String(i+1).padStart(2,'0')}</span><strong>${esc(p.stage)}</strong><small>${esc(p.status)}</small></div>`).join('')}</div><p class="panel-note">本次契约验收不等于时序闭合、RCX、功耗 / IR 或制造签核。以报告列出的支持范围为准。</p>`:empty('任务尚未启动。通过对话说明案例与目标，Agent 会建立正式任务契约。');
  if(panel==='artifacts')return s.artifacts.length?s.artifacts.map(a=>`<div class="delivery-card"><div class="flex">${icon(a.kind==='report'?'file':'folder')}<strong>${esc(a.name)}</strong><small>${bytes(a.bytes)}</small></div><p>SHA256 · ${esc(a.sha256)}</p><div class="flex"><a href="${esc(displayUrl(a))}" target="_blank" rel="noopener">打开产物 ↗</a><a href="${a.url}?download=1" download>下载</a></div></div>`).join(''):empty('验收并下载后，这里会显示真实文件与 SHA256。');
  if(panel==='layout'){const preview=s.artifacts.find(a=>a.kind==='preview');return preview?`<div class="preview-heading"><span class="pill">FINAL DEF</span><span>Placement / IO preview</span></div><img class="real-layout" src="${esc(displayUrl(preview))}" alt="最终 DEF 派生的真实单元放置预览"><a href="${esc(displayUrl(preview))}" target="_blank" rel="noopener">打开完整预览 ↗</a><p class="panel-note">最终 DEF 的单元与 IO 位置预览；不表示完整布线或制造签核。</p>`:empty('真实版图尚未交付。完成流程并下载后显示最终 DEF 派生预览。');}
  if(panel==='reasoning'){const reasons=s.events.filter(e=>e.type==='tool_start'&&e.args.reason);return `<p class="panel-note">展示 Agent 公开的行动依据及工具参数，不展示隐藏思维链。</p>${reasons.map(e=>`<div class="reason-card"><strong>${esc(e.name)}</strong><p>${esc(e.args.reason)}</p></div>`).join('')||empty('尚无公开行动依据。')}`;}
  if(panel==='acting')return `<h3>${esc(s.status.title)}</h3><p class="panel-note">${esc(s.status.detail)}</p>${s.job?`${pretty(s.job)}<button class="btn" data-action="refresh" ${s.busy?'disabled':''}>查询同一作业</button>${activeJob()?'<button class="btn danger" data-action="cancel-job">取消远程作业</button>':''}`:empty('尚未提交服务器作业。')}<h3 class="section-title">宿主预算与当前状态</h3>${pretty({counts:s.task?.counts,budget:s.task?.contract?.budget,pending:s.task?.pending,state_id:s.task?.state_id})}`;
  if(panel==='logs')return s.events.slice(-80).map(e=>`<details class="event-row" data-event="${e.seq}"><summary>${new Date(e.at).toLocaleTimeString()} · ${esc(e.type)} ${esc(e.name||e.title||'')}</summary>${pretty(e)}</details>`).join('')||empty('还没有运行记录。');
  const starts=s.events.filter(e=>e.type==='tool_start');return starts.length?starts.map(e=>{const end=s.events.find(v=>v.callId===e.callId&&['tool_end','tool_error'].includes(v.type));return `<details class="event-row" data-event="${e.seq}"><summary><span class="tool-state ${end?.type==='tool_error'?'error':''}">${end?end.type==='tool_error'?'!':'✓':'·'}</span><strong>${esc(e.name)}</strong><small>${end?(end.durationMs/1000).toFixed(1)+'s':'执行中'}</small></summary><p class="panel-note">${esc(e.args.reason||'登记工具调用')}</p><h4>参数</h4>${pretty(e.args)}<h4>结果</h4>${pretty(end?.value||end?.error||'等待工具结果')}</details>`;}).join(''):empty('工具调用后显示具体名称、参数、耗时和真实返回。');
}

const stageLabels={input:'输入感知',floorplan:'版图规划',placement:'布局',clock:'时钟与时序',routing:'布线',verification:'验证与交付',diagnosis:'观察与诊断',optimization:'反馈优化',evolution:'工具演化'};
async function loadToolLibrary(){toolLibrary=await api('/api/agent/tools');if(panel==='library')render();}
async function findTools(){if(!toolQuery.trim()){toolResults=null;render();return;}libraryBusy=true;render();try{toolResults=await api('/api/agent/tools/search',{query:toolQuery,stage:toolStage||undefined,top_k:5});}finally{libraryBusy=false;render();}}
function renderToolLibrary(){
 if(!toolLibrary)return '<p class="panel-note">正在读取工具目录…</p>';
 const visible=toolResults?toolResults.candidates:toolLibrary.cards.filter(c=>!toolStage||c.stage===toolStage);
 const stateName={registered:'可按任务选择',conditional:'限定案例可用',capability_gap:'尚未接入',disabled:'未启用'};
 const card=c=>`<details class="library-card"><summary><strong>${esc(c.title)}</strong><small>${esc(stageLabels[c.stage])} · ${esc(c.origin.label)}</small><span class="library-purpose">${esc(c.summary)}</span></summary><p class="panel-note">${esc(c.origin.detail)}</p>${c.origin.url?`<a href="${esc(c.origin.url)}" target="_blank" rel="noopener noreferrer">开源项目源码</a>`:''}<dl><dt>适用边界 · ${esc(stateName[c.status])}</dt><dd>${esc(c.scope)}</dd><dt>执行位置</dt><dd>${esc(c.execution)}</dd><dt>调用入口与用途</dt>${c.endpoints.map(t=>`<dd><code>${esc(t.name)}</code><br>${esc(t.summary)}</dd>`).join('')||'<dd>暂无可执行入口</dd>'}<dt>工具卡</dt><dd>${esc(c.id)} · v${c.version}</dd></dl>${c.semantic_score!=null?`<p>语义相似度 ${c.semantic_score.toFixed(3)}；仅表示相关性。</p>`:''}</details>`;
 return `<p class="panel-note">${toolLibrary.cards.filter(c=>c.tools.length).length} 项可调用能力，按阶段查看用途与来源。开源 iEDA、项目适配和规划能力分别标注；当前没有 Algorithm Agent 自动生成的工具。</p><form id="tool-search" class="tool-search"><input id="tool-query" aria-label="检索工具" value="${esc(toolQuery)}" placeholder="问题、预期结果或工具名称" maxlength="1200"><select id="tool-stage" aria-label="工具阶段"><option value="">全部阶段</option>${toolLibrary.stages.map(k=>`<option value="${k}" ${toolStage===k?'selected':''}>${esc(stageLabels[k])}</option>`).join('')}</select><button class="btn" ${libraryBusy?'disabled':''}>${libraryBusy?'检索中…':'检索工具'}</button></form>${toolResults?`<p class="panel-note">${toolResults.mode==='local_embedding_plus_lexical'?'本地语义向量 + 关键词':'关键词回退（语义模型不可用）'} · ${toolResults.disposition==='not_found'?'未找到可用候选':'已找到候选，仍需核验执行条件'}<br>仅召回少量候选；相似度不是成功概率。</p>`:''}${visible.map(card).join('')||empty('没有匹配的已登记工具。请调整查询或记录能力缺口。')}${toolResults?.capability_gaps?.length?`<h3>相关能力缺口</h3>${toolResults.capability_gaps.map(card).join('')}`:''}<p class="panel-note">目录只读，不会启动布局或布线。Dispatcher 仍须核对当前案例、格式、工艺、约束、预算与验证记录。</p>`;
}

const fmtNum=v=>v==null?'—':String(v);
const fmtPct=v=>v==null?'—':(v*100).toFixed(2)+'%';
async function loadEvaluation(){[evalRuns,evalCases]=await Promise.all([api('/api/evaluation').then(r=>r.runs),api('/api/evaluation/cases').then(r=>r.cases)]);if(panel==='evaluation')render();}
async function openEvaluation(id){evalBusy=true;evalRun=id;evalData=null;evalRetest={busy:false,result:null,error:null};render();try{evalData=await api('/api/evaluation/'+encodeURIComponent(id));const tools=(evalData.report.requests||[]).filter(r=>r.status==='delivered'&&r.tool_id).map(r=>r.tool_id);if(!tools.includes(evalTool))evalTool=tools[0]||'';if(!evalCases?.some(c=>c.id===evalCase))evalCase=evalCases?.[0]?.id||'';}finally{evalBusy=false;render();}}
async function runEvalRetest(){if(evalRetest.busy||!evalRun||!evalTool||!evalCase)return;evalRetest={busy:true,result:null,error:null};render();try{const record=await api('/api/evaluation/'+encodeURIComponent(evalRun)+'/generalize',{tool_id:evalTool,case_id:evalCase});evalRetest.result=record;evalData=await api('/api/evaluation/'+encodeURIComponent(evalRun));toast(record.cross_design_reuse_certified?'跨设计复测通过认证':record.status==='incompatible_scope'?'作用域不匹配，已如实记录':'复测完成，结论见报告');}catch(e){evalRetest.error=e.message;}finally{evalRetest.busy=false;render();}}
function renderEvaluation(){
  if(!evalRuns)return '<p class="panel-note">正在读取本地测评记录…</p>';
  const list=`<h3 class="section-title">含算法工具作业的 run</h3>${evalRuns.length?evalRuns.map(r=>`<button class="session-item ${evalRun===r.id?'selected':''}" data-eval-run="${esc(r.id)}"><strong>${esc(r.id)}</strong><span>${r.totals?`${r.totals.requests} 个请求 · 交付 ${r.totals.delivered} · token ${fmtNum(r.totals.total_tokens)}`:'尚未生成报告'} · ${new Date(r.updated).toLocaleString()}</span></button>`).join(''):empty('runs/ 下暂无算法工具作业。用 macro-agent run 或 evaluate 生成。')}`;
  if(evalBusy)return list+'<p class="panel-note">正在生成测评报告…</p>';
  if(!evalData)return list+'<p class="panel-note">选择一个 run 查看质量 / 效率 / 代价测评。报告为建议性，不改变验收。</p>';
  const {report,judgment}=evalData,t=report.totals;
  const requestCard=r=>`<div class="delivery-card"><div class="flex">${icon('file')}<strong>${esc(r.request_id)}</strong><small>${esc(r.status)}</small></div><div class="fact-pair"><span>模型调用 / 代码尝试</span><strong>${r.cost.model_calls} / ${r.cost.code_attempts}</strong></div><div class="fact-pair"><span>Token 消耗</span><strong>${fmtNum(r.cost.total_tokens)}</strong></div><div class="fact-pair"><span>沙箱耗时</span><strong>${fmtNum(r.efficiency.sandbox_seconds)} s</strong></div><div class="fact-pair"><span>最佳 HPWL 改进</span><strong>${fmtPct(r.cost_effectiveness.best_improvement_ratio)}</strong></div><div class="fact-pair"><span>每 1% 改进 token</span><strong>${fmtNum(r.cost_effectiveness.tokens_per_improvement_percent)}</strong></div><p class="panel-note">${esc(r.capability_gap||'')}</p>${(r.generalization?.retests||[]).map(g=>`<div class="fact-pair"><span>泛化复测 · ${esc(g.case_id||'')}</span><strong>${g.cross_design_reuse_certified?'跨设计已认证':g.status==='incompatible_scope'?'作用域不匹配':esc(g.status)}</strong></div>`).join('')}${r.generalization?.tested?'<p class="panel-note">复测只读测量，不修改主设计；认证仅针对所复测的设计快照。</p>':''}</div>`;
  const native=(report.native_experiments||[]).map(n=>`<div class="delivery-card"><div class="flex">${icon('activity')}<strong>${esc(n.plan_id)}</strong><small>${esc(n.status)}</small></div><div class="fact-pair"><span>Baseline → 候选 DRC</span><strong>${fmtNum(n.baseline_drc_total)} → ${fmtNum(n.candidate_drc_total)}</strong></div><div class="fact-pair"><span>原生耗时</span><strong>${fmtNum(n.native_seconds)} s</strong></div><div class="fact-pair"><span>产物哈希</span><strong>${n.artifact_verified===true?'已核验':n.artifact_verified===false?'不匹配':'仅存档回执'}</strong></div><p class="panel-note">${esc(n.scope||'')} · 单阶段回放，非全芯片。</p></div>`).join('');
  const verdicts=judgment?.status==='completed'?`<h3 class="section-title">LLM 建议性判断</h3><p class="panel-note">模型 ${esc(judgment.model)} · 宿主规则已钳制 · 不改变验收。</p>${judgment.verdicts.map(v=>`<div class="reason-card"><strong>${esc(v.request_id)} → ${esc(v.recommendation)}${v.host_clamped?'（宿主钳制）':''}</strong><p>${esc(v.reason)}</p></div>`).join('')}<p class="panel-note">${esc(judgment.summary)}</p>`:'';
  const tools=(report.requests||[]).filter(r=>r.status==='delivered'&&r.tool_id);
  const retestResult=g=>`<div class="fact-pair"><span>复测案例</span><strong>${esc(g.case_id||'')}</strong></div><div class="fact-pair"><span>结论</span><strong>${g.cross_design_reuse_certified?'跨设计已认证':g.status==='incompatible_scope'?'作用域不匹配':g.status==='execution_failed'?'执行失败':esc(g.status)}</strong></div>${g.missing_target_ids?.length?`<div class="fact-pair"><span>缺失目标宏</span><strong>${esc(g.missing_target_ids.join(', '))}</strong></div>`:''}<div class="fact-pair"><span>合法 / 改进</span><strong>${g.legal?'是':'否'} / ${g.improved?'是':'否'}</strong></div><div class="fact-pair"><span>沙箱耗时</span><strong>${g.elapsed_seconds==null?(g.status==='incompatible_scope'?'未执行（作用域不匹配）':'—'):fmtNum(g.elapsed_seconds)+' s'}</strong></div>`;
  const retest=tools.length?`<h3 class="section-title">跨设计泛化复测</h3><div class="delivery-card"><p class="panel-note">在另一个登记 toy 案例上只读复测已交付工具：本地沙箱执行，不调模型，不修改主设计。认证仅针对所复测快照。</p><form id="eval-retest-form" class="tool-search"><select id="eval-tool" aria-label="选择已交付工具" ${evalRetest.busy?'disabled':''}>${tools.map(r=>`<option value="${esc(r.tool_id)}" ${evalTool===r.tool_id?'selected':''}>${esc(r.tool_id)}</option>`).join('')}</select><select id="eval-case" aria-label="选择复测案例" ${evalRetest.busy?'disabled':''}>${(evalCases||[]).map(c=>`<option value="${esc(c.id)}" ${evalCase===c.id?'selected':''}>${esc(c.case_id||c.id)} · ${c.macros} 宏</option>`).join('')}</select><button class="btn" ${evalRetest.busy||!evalTool||!evalCase?'disabled':''}>${evalRetest.busy?'沙箱复测中…':'运行泛化复测'}</button></form>${evalRetest.error?`<div class="error-card">${esc(evalRetest.error)}</div>`:''}${evalRetest.result?retestResult(evalRetest.result):''}</div>`:'';
  return `${list}<div class="flex between"><h3 class="section-title">${esc(evalRun)} · 测评报告</h3><button class="btn subtle" data-action="eval-refresh" ${evalBusy||evalRetest.busy?'disabled':''}>${icon('activity')}刷新报告</button></div><div class="fact-pair"><span>请求 / 交付 / 失败</span><strong>${t.requests} / ${t.delivered} / ${t.failed}</strong></div><div class="fact-pair"><span>总 token</span><strong>${fmtNum(t.total_tokens)}</strong></div>${t.total_tokens==null?'<p class="panel-note">token 为空：响应记录中没有用量（离线 fixture 或未留痕调用）。测评本身不调模型；接入真实模型运行生成作业后会自动计入。</p>':''}<div class="fact-pair"><span>原生实验</span><strong>${t.native_experiments}</strong></div>${report.requests.map(requestCard).join('')||empty('该 run 没有算法工具请求。')}${retest}${native?`<h3 class="section-title">原生单阶段回放证据</h3>${native}`:''}${verdicts}<p class="panel-note">${esc(report.limitations)}</p><details><summary>原始 JSON</summary>${pretty(evalData)}</details>`;
}

function bind(){
  paintHealth();
  if($('#tool-search'))$('#tool-search').onsubmit=e=>{e.preventDefault();toolQuery=$('#tool-query').value;toolStage=$('#tool-stage').value;findTools().catch(fail);};
  if($('#tool-query'))$('#tool-query').oninput=e=>{toolQuery=e.target.value;};
  if($('#tool-stage'))$('#tool-stage').onchange=e=>{toolStage=e.target.value;toolResults=null;render();};
  if($('#eval-retest-form'))$('#eval-retest-form').onsubmit=e=>{e.preventDefault();runEvalRetest().catch(fail);};
  if($('#eval-tool'))$('#eval-tool').onchange=e=>{evalTool=e.target.value;};
  if($('#eval-case'))$('#eval-case').onchange=e=>{evalCase=e.target.value;};
  $('#app').onclick=e=>{const b=e.target.closest('[data-action],[data-panel],[data-session],[data-remove],[data-eval-run]');if(!b)return;if(['evaluation','evolution'].includes(b.dataset.panel)){location.assign('/'+b.dataset.panel);return;}if(b.dataset.panel){panel=panel===b.dataset.panel?null:b.dataset.panel;render();if(panel==='library'&&!toolLibrary)loadToolLibrary().catch(fail);if(panel==='evaluation'&&!evalRuns)loadEvaluation().catch(fail);}else if(b.dataset.evalRun)openEvaluation(b.dataset.evalRun).catch(fail);else if(b.dataset.session)load(b.dataset.session).catch(fail);else if(b.dataset.remove){selection.delete(b.dataset.remove);render();}else action(b.dataset.action).catch(fail);};
  $('#chat-form').onsubmit=e=>{e.preventDefault();send().catch(fail);};$('#prompt').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!s.busy&&!uploading)send().catch(fail);}};
  if($('#context-text'))$('#context-text').oninput=e=>{context=e.target.value;};$('#file-input').onchange=e=>upload(e.target.files).catch(fail);$('#provider').onchange=e=>{provider=e.target.value;model=provider==='api'?apiConfig.models[0]:'gpt-6-astra';effort=provider==='api'?'none':'high';render();};$('#model').onchange=e=>{model=e.target.value;};$('#effort').onchange=e=>{effort=e.target.value;};
  document.querySelectorAll('[data-attachment]').forEach(el=>el.onchange=()=>{if(el.checked)packageChoice=null;el.checked?selection.add(el.dataset.attachment):selection.delete(el.dataset.attachment);render();});
}
const fail=e=>toast(e.message);
async function action(a){if(a==='eval-refresh')return openEvaluation(evalRun);if(['short-diagnose','short-repair','short-status'].includes(a)){s=await api(route('short-quality'),{action:a.slice(6)});render();return;}if(a==='resume-model'){
  if(s.busy||s.status.phase!=='model_paused')return;
  s=await api(route('turn'),{text:'按已保存的任务进度继续上一次请求，先核对当前状态及已有作业。',provider:s.provider,model:s.model,effort:s.effort,context:s.context});
  render();return;
}if(a==='inputs'||a==='example')return inputs();if(a==='check-files')return checkFiles();if(a==='clear-case'){packageChoice=null;render();return;}if(a==='collapse'){collapsed=!collapsed;render();}if(a==='close-panel'){panel=null;render();}if(a==='new'){const v=await api('/api/sessions',{});await load(v.id);}if(a==='upload')return customInputs();if(a==='login')await login();if(a==='stop'){await api(route('stop'),{});toast('已请求停止回复。已提交的远程作业需单独取消。');}if(a==='cancel-job'){await api(route('cancel-job'),{});await poll();}if(a==='refresh'){s=await api(route('refresh'),{});render();}if(a==='save-context'){context=$('#context-text').value;toast('已保存到本轮上下文');}if(a==='export'){const blob=new Blob([JSON.stringify(s,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=s.id+'.json';link.click();URL.revokeObjectURL(url);}}
async function send(){const input=$('#prompt'),text=input.value.trim();if(!text||s.busy||uploading)return;const result=await api(route('turn'),{text,provider,model,effort,context,serverCase:packageChoice?.id,attachments:[...selection]});input.value='';packageChoice=null;selection.clear();s=result;render();}
async function upload(files){if(!files.length)return;packageChoice=null;uploading=true;render();try{for(const f of files){const r=await fetch(route('upload')+'?name='+encodeURIComponent(f.name),{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:f});const data=await r.json();if(!r.ok)throw Error(data.error);selection.add(data.attachmentId);}s=await api(route());toast(`${files.length} 个文件已保存，已加入本轮输入`);}finally{uploading=false;render();}}
async function load(id){packageChoice=null;s=await api('/api/sessions/'+id);localStorage.setItem('silicon-agent-session',id);provider=s.provider;model=s.model;effort=s.effort;context=s.context||'';selection.clear();sessions=(await api('/api/sessions')).sessions;render();}
let nextJobRefresh=0;
async function poll(){if(!s||polling)return;polling=true;try{
  const refreshJob=!s.busy&&(activeJob()||(s.qualification&&!s.artifacts.length))&&!document.hidden&&Date.now()>=nextJobRefresh;
  if(refreshJob)nextJobRefresh=Date.now()+15000;
  const v=refreshJob?await api(route('refresh'),{}):await api(route());if(v.id===s.id&&(v.revision!==s.revision||v.activeAgentSessions!==s.activeAgentSessions)){s=v;sessions=(await api('/api/sessions')).sessions;render();}else{const el=$('.agent-status');if(el)el.innerHTML=status();}}catch(e){toast('工作台连接中断，任务记录保留：'+e.message);}finally{polling=false;}}
function modal(html,title='模型与登录'){$('#overlay').innerHTML=`<div class="modal-backdrop"><section class="modal auth-modal" role="dialog" aria-modal="true" aria-label="${esc(title)}"><div class="modal-head"><h2>${esc(title)}</h2><button class="icon-btn" id="close-login" aria-label="关闭窗口">${icon('close')}</button></div>${html}</section></div>`;$('#close-login').onclick=()=>$('#overlay').innerHTML='';}
async function login(){apiConfig=await api('/api/providers');modal(`<p class="panel-note">选择已有订阅，或配置你自己的模型服务。</p><section class="auth-section"><span class="label">CHATGPT SUBSCRIPTION</span><h3>使用 ChatGPT 订阅</h3><p>复用 aiEDA 的官方授权。默认 GPT-6 Astra · high。</p><div class="flex"><button class="btn" id="oauth-login">登录 / 切换账号</button><button class="btn" id="refresh-models">检查连接与模型</button></div></section><section class="auth-section"><span class="label">API CONNECTION</span><h3>连接其他模型服务</h3><p>支持 Responses 或 Chat Completions。模型需要支持工具调用。密钥仅保存在本机 Windows 加密存储中。</p><details class="setup-guide" ${apiConfig.configured?'':'open'}><summary>第一次配置 API</summary><ol><li>在服务商控制台创建 API Key。OpenAI 用户可打开 <a href="https://platform.openai.com/api-keys" target="_blank" rel="noopener noreferrer">API keys</a>。将密钥粘贴到下方密码框。</li><li>从服务商文档复制基础地址，例如 <code>https://api.openai.com/v1</code>。末尾省略 <code>/responses</code> 或 <code>/chat/completions</code>，用协议菜单选择对应接口。</li><li>填写账号有权调用且支持工具调用的模型 ID。多个 ID 用英文逗号分隔。</li><li>保存后点击「检查 API 连接」验证模型目录，再回到输入框选择「API 连接」和模型。</li></ol></details><form id="api-form"><label>API Base URL<input name="base_url" aria-label="API Base URL" type="url" placeholder="https://api.openai.com/v1" value="${esc(apiConfig.base_url||'')}" required></label><label>协议<select name="protocol" aria-label="API 协议"><option value="responses" ${apiConfig.protocol==='responses'?'selected':''}>Responses</option><option value="chat_completions" ${apiConfig.protocol==='chat_completions'?'selected':''}>Chat Completions</option></select></label><label>API Key<input name="key" aria-label="API Key" type="password" autocomplete="new-password" placeholder="重新填写以保存；本机无密钥服务可留空"></label><label>模型名称（逗号分隔）<input name="models" aria-label="API 模型名称" value="${esc((apiConfig.models||[]).join(', '))}" placeholder="gpt-6-astra" required></label><div class="flex"><button class="btn primary" type="submit">保存加密连接</button><button class="btn" id="check-api" type="button" ${apiConfig.configured?'':'disabled'}>检查 API 连接</button></div></form></section><div id="login-status" role="status"></div>`);
  const tell=text=>{const el=$('#login-status');if(el)el.textContent=text;};
  $('#oauth-login').onclick=async()=>{try{await api('/api/providers/login',{});tell('已打开本机官方登录窗口。完成后点击“检查连接与模型”。');}catch(e){tell(e.message);}};
  $('#refresh-models').onclick=async()=>{tell('正在读取账号可用模型…');try{models=(await api('/api/agent/models')).models;render();tell('订阅连接通过。可用模型：'+models.map(m=>m.slug).join('、'));}catch(e){tell(e.message);}};
  $('#api-form').onsubmit=async e=>{e.preventDefault();const form=new FormData(e.target);const body={base_url:form.get('base_url'),protocol:form.get('protocol'),key:form.get('key'),models:form.get('models').split(',').map(s=>s.trim()).filter(Boolean)};tell('正在保存加密连接…');try{apiConfig=await api('/api/providers/api',body);e.target.elements.key.value='';body.key='';render();$('#check-api').disabled=false;tell('已加密保存。尚未验证推理；可先检查连接，再在输入框选择 API 模型。');}catch(err){tell(err.message);}};
  $('#check-api').onclick=async()=>{tell('正在检查 API 模型目录…');try{const r=await api('/api/providers/check',{});tell(r.note);}catch(e){tell(e.message);}};
}
refreshRemote();setInterval(()=>{if(!document.hidden)refreshRemote();},30000);document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshRemote();});
try{packageList=(await api('/api/case-packages')).packages;sessions=(await api('/api/sessions')).sessions;apiConfig=await api('/api/providers');let saved=localStorage.getItem('silicon-agent-session');if(!sessions.some(v=>v.id===saved))saved=sessions[0]?.id|| (await api('/api/sessions',{})).id;await load(saved);if(new URLSearchParams(location.search).has('evaluation_legacy')){panel='evaluation';await loadEvaluation();}api('/api/agent/models').then(r=>{models=r.models;render();}).catch(()=>toast('模型目录暂时无法读取，当前会话会保留所选模型。'));}catch(e){$('#app').innerHTML=`<div class="boot-error"><h2>工作台暂时无法连接</h2><p>${esc(e.message)}</p><p>确认本地服务已启动后刷新页面。</p></div>`;}
setInterval(poll,1500);

function inputSummary(){
  const names=s.uploads.filter(f=>selection.has(f.attachmentId)).map(f=>f.name);
  if(!names.length)return '<small>选用服务器案例，或添加网表、工艺库和约束</small>';
  const match=packageList.some(p=>p.files.length===names.length && p.files.every(n=>names.includes(n)));
  return '<small>'+names.length+' 个本地文件 · '+(match?'文件名齐全，启动时校验内容':'可检查清单和缺失项')+'</small><button class="btn subtle" type="button" data-action="check-files">核验输入文件</button>';
}
function paintHealth(){
  const el=$('#remote-health');
  if(!el)return;
  el.dataset.state=remote?.online?'online':remote?'unknown':'checking';
  const when=remote?.checkedAt?new Date(remote.checkedAt).toLocaleTimeString('zh-CN',{hour12:false}):'';
  const qualifying=remote?.qualification_jobs||[];
  const local=Number.isInteger(s?.activeAgentSessions)?'主 Agent 会话 '+s.activeAgentSessions:'主 Agent 会话待查询';
  const native=!remote?'服务器检测中':remote.online?'服务器在线 · 主流程作业 '+(remote.native_jobs??remote.jobs)+' · 资格作业 '+qualifying.length:'服务器状态未知';
  el.textContent=local+' · '+native+(qualifying.length?' · '+qualifying.map(j=>{
    const p=j.progress;
    const batch=p?' · '+p.module+' '+p.done+'/'+p.total+(p.unit==='boxes'?' 区域':p.unit==='panels'?' 轨道分区':' 网'):'';
    return j.case_id+' 资格验证 / '+j.stage+batch;
  }).join('、'):'');
  el.title=when?'主 Agent 会话数来自本机执行循环。服务器作业数包含已排队和运行中的持久作业，最近采样 '+when+'，每 30 秒更新。':'正在检查远程 iEDA';
}
async function refreshRemote(){
  if(probing)return;
  probing=true;
  try{remote=await api('/api/remote-status');}
  catch{remote={online:false,cases:[],checkedAt:Date.now()};}
  finally{probing=false;paintHealth();if($('#case-query'))drawCases();}
}
function goalLabel(p){
  return {full_backend:'完整后端',placement_def:'布局至 DEF',input_audit:'输入核验'}[p.goal];
}
function drawCases(){
  const words=$('#case-query').value.trim().toLowerCase().split(/\s+/);
  const size=$('#case-size').value,min=Number($('#case-macros').value),goal=$('#case-goal').value;
  const rows=packageList.filter(p=>{
    const terms=[p.id,p.pdk,p.size,p.category,p.macros?'含宏':'无宏',goalLabel(p)].join(' ').toLowerCase();
    return (!size||p.size===size)&&p.macros>=min&&(!goal||p.goal===goal)&&words.every(k=>terms.includes(k));
  }).sort((a,b)=>b.macros-a.macros||a.id.localeCompare(b.id));
  const runnable=rows.filter(p=>p.goal==='full_backend'&&remote?.online&&remote.runnable_cases?.includes(p.id)).length;
  $('#case-count').textContent='当前可运行 '+runnable+' 个 · 匹配 '+rows.length+' / '+packageList.length+' 个案例';
  $('#case-rows').innerHTML=rows.map(p=>{
    const verified=p.goal==='full_backend'&&remote?.online&&remote.runnable_cases?.includes(p.id);
    const bound=s.task?.contract?.case_id, blocked=bound&&bound!==p.id;
    const progress=remote?.readiness?.[p.id];
    const qualification=remote?.qualifications?.[p.id];
    const state=remote?.online&&remote.catalogPending?'正在核对案例':verified?'全流程已验证':progress?.includes('全流程')?'历史全流程结果 · 当前配置待复核':progress?progress+' · 全流程待验收':'全流程待验收';
    const adaptation=qualification?.floorplan_adaptation?.scale;
    const detail=[p.size,p.pdk,p.category,state,qualification?.drc_count!=null?'DRC '+qualification.drc_count+' 项':null,adaptation?'核心边长 '+adaptation+'× 适配版':null].filter(Boolean).join(' · ');
    return `<div class="case-row"><div><strong>${esc(p.id)}</strong><small>${esc(detail)}</small><small>${p.cells.toLocaleString()} 个标准单元 · <b>${p.macros} 个宏</b></small></div><button class="btn subtle" aria-label="${esc('选用 '+p.id)}" data-use-case="${esc(p.id)}" ${verified&&!blocked?'':'disabled'}>${blocked?'需新会话':verified?'选用':remote?.online&&remote.catalogPending?'核对中':remote?.online?'待验收':'待连接'}</button></div>`;
  }).join('')||'<p class="panel-note">没有匹配的案例。请调整筛选条件。</p>';
}
function inputs(){
  modal(`<div class="input-picker"><div class="case-filters"><input id="case-query" type="search" aria-label="搜索案例" placeholder="搜索名称、工艺或类型"><select id="case-size" aria-label="规模"><option value="">全部规模</option>${[...new Set(packageList.map(p=>p.size))].map(v=>`<option>${esc(v)}</option>`).join('')}</select><select id="case-macros" aria-label="宏数量"><option value="0">全部宏数量</option><option value="1">含宏（≥1）</option><option value="10">≥10 个宏</option><option value="100">≥100 个宏</option></select><select id="case-goal" aria-label="可执行任务"><option value="full_backend">已登记完整后端</option><option value="">全部案例与验收状态</option></select></div><p id="case-count" role="status"></p><div id="case-rows"></div><p>可选案例均有服务器完整后端验收凭据，启动前再次检查文件。原生 DRC 与时序结果见报告。其余案例保留展示，完成全流程验收后开放选择。</p></div>`,'选择现有案例');
  for(const id of ['case-query','case-size','case-macros','case-goal'])$('#'+id).oninput=drawCases;
  $('#case-rows').onclick=e=>{
    const b=e.target.closest('[data-use-case]');if(!b||b.disabled)return;
    packageChoice=packageList.find(p=>p.id===b.dataset.useCase);selection.clear();
    $('#close-login').click();render();
    const prompt=$('#prompt');
    const suggestion='请使用 '+packageChoice.id+' 的服务器输入包，执行'+goalLabel(packageChoice)+'并交付结果。';
    if(!prompt.value.trim()||prompt.value===lastCaseSuggestion)prompt.value=suggestion;
    lastCaseSuggestion=suggestion;prompt.focus();
  };
  drawCases();$('#case-query').focus();refreshRemote();
}
function customInputs(){
  const templates=packageList.filter(p=>p.files.length);
  modal(`<div class="input-picker"><p>从门级网表开始运行布局或完整后端，请准备同一设计、同一工艺的下列文件。可一次多选，每轮最多 16 个文件。</p>
    <dl class="required-inputs"><dt>门级网表 · .v</dt><dd>已综合并映射到目标单元库的 Verilog 网表，确认顶层模块名。</dd>
    <dt>物理库 · .tlef / .lef</dt><dd>工艺 LEF 定义金属层和过孔，标准单元 LEF 定义单元尺寸与引脚。</dd>
    <dt>时序库 · .lib</dt><dd>与所选工艺角匹配的 Liberty 文件。</dd>
    <dt>时序约束 · .sdc</dt><dd>提供本设计的时钟、周期与适用的输入输出约束。</dd>
    <dt>设计与输入清单 · .json</dt><dd>design.json 声明设计和顶层。manifest.json 用 top、netlist、tech_lef、cell_lefs、libs、sdc 指定顶层及对应文件；含宏时将宏模型列入 cell_lefs 和 libs。</dd>
    <dt>设计含宏时</dt><dd>每种 SRAM、硬核或其他宏都要有对应的 LEF 和 Liberty 模型。</dd></dl>
    <label for="input-template">对照已适配的上传清单</label><select id="input-template">${templates.map(p=>`<option value="${esc(p.id)}">${esc(p.id)} · ${goalLabel(p)}</option>`).join('')}</select><div id="template-files"></div>
    <p>上传后可在对话框说明顶层模块、目标工艺和要执行的任务。物理流程按登记包核对文件名与内容哈希。全新设计需要先适配工艺和流程。</p>
    <button class="btn" id="pick-local">选择本地文件</button></div>`,'自定义输入案例');
  const selectedNames=new Set(s.uploads.filter(f=>selection.has(f.attachmentId)).map(f=>f.name));
  const fill=()=>{
    const p=templates.find(v=>v.id===$('#input-template').value);
    const missing=p.files.filter(n=>!selectedNames.has(n));
    $('#template-files').innerHTML=`<details class="setup-guide"><summary>${p.files.length} 个必需文件 · 已选 ${p.files.length-missing.length} 个</summary><ul>${p.files.map(n=>`<li>${selectedNames.has(n)?'已选':'待添加'} · <code>${esc(n)}</code></li>`).join('')}</ul></details>`;
  };
  $('#input-template').onchange=fill;fill();
  $('#pick-local').onclick=()=>{$('#close-login').click();$('#file-input').click();};
}


async function checkFiles(){
  const result=await api(route('input-check'),{attachments:[...selection]});
  const problems=result.problems;
  modal(`<div class="input-picker"><h3>${problems.length?'需要补齐 '+problems.length+' 项':'清单引用的文件已齐全'}</h3>
    <p>${result.top?'顶层模块 '+esc(result.top)+' · ':''}已检查本轮 ${result.files.length} 个文件。</p>
    ${problems.length?`<ul class="setup-guide">${problems.map(v=>'<li>'+esc(v)+'</li>').join('')}</ul>`:''}
    <p>此处检查清单格式、顶层声明和所引用文件。启动物理流程时，服务器还会校验登记版本。</p>
    <button class="btn" id="more-files">继续添加文件</button></div>`,'自定义输入核验');
  $('#more-files').onclick=()=>{$('#close-login').click();$('#file-input').click();};
}
