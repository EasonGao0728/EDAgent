import {esc} from './lineage.js';

export async function request(url,body) {
  const response=await fetch(url,body===undefined?{}:{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)});
  const data=await response.json();
  if(!response.ok)throw Error(data.error||'工作台请求失败');
  return data;
}
export const option=(v,label,selected)=>'<option value="'+esc(v)+'" '+(v===selected?'selected':'')+'>'+esc(label)+'</option>';
const endpoint='/api/lab/evolution/';
export const statuses={queued:'已排队',running:'运行中',completed:'已完成',failed:'失败',paused:'等待重连',cancelled:'已取消'};
export function recordLink(r){
  return r.source==='archive'?'/evolution/archive?evaluation='+encodeURIComponent(r.task)+'&candidate='+encodeURIComponent(r.elite):'/evolution?task='+encodeURIComponent(r.task);
}
export function memoryCard(r){
  const delta=Object.entries(r.delta).filter(([k])=>['power_mw','setup_wns','native_hpwl_um','drc_count','peak_density'].includes(k));
  const labels={power_mw:'功耗 mW',setup_wns:'Setup WNS ns',native_hpwl_um:'HPWL µm',drc_count:'DRC 项',peak_density:'峰值密度'};
  return '<article class="experience"><div class="section-heading"><h3>'+esc(r.case)+'</h3><small>'+esc(r.match||r.status)+'</small></div><p>'+esc(r.seed)+' → <strong>'+esc(r.elite)+'</strong> · '+r.rounds+' 轮 · '+r.measured+' 个实测版本</p><p class="note">'+esc([r.features.pdk,r.features.topology,r.features.scale].filter(Boolean).join(' · '))+'</p><p>'+esc(r.observation)+'</p><p class="numbers">'+delta.map(([k,v])=>esc(labels[k])+' '+(v>0?'+':'')+esc(Number(v.toPrecision(5)))).join('　')+'</p><details><summary>策略参数与证据</summary><pre>'+esc(JSON.stringify(r.policy,null,2))+'</pre><p>准入项 '+esc(JSON.stringify(r.gate_before))+' → '+esc(JSON.stringify(r.gate_after))+'</p><p>'+r.evidence.map(esc).join('<br>')+'</p>'+(r.rejected?.length?'<p>反例候选　'+r.rejected.map(t=>esc(t.slot)+' · '+Number(t.score).toFixed(5)).join('，')+'</p>':'')+'</details><a href="'+recordLink(r)+'">查看来源任务</a></article>';
}

export function patternList(groups) {
  if(!groups?.length)return '';
  return '<div class="table-wrap"><table><thead><tr><th>工艺与硬宏</th><th>策略（X / Y / 混合 / 限幅）</th><th>独立任务 / 案例</th><th>优 / 平 / 劣</th></tr></thead><tbody>'+groups.slice(0,12).map(g=>'<tr><td>'+esc(g.pdk+' · '+g.topology)+'</td><td>'+['macro_x','macro_y','momentum_curve','momentum_cap'].map(k=>esc(g.policy[k])+'%').join(' / ')+'</td><td>'+g.sources.length+' / '+g.cases.length+'</td><td>'+g.wins+' / '+g.ties+' / '+g.losses+'</td></tr>').join('')+'</tbody></table></div><p class="note">优、平、劣按每个独立任务对所选种子的实测结果统计，门槛优先，同门槛下使用 0.1% 分差。</p>';
}
class LayoutPicker extends HTMLElement {
  connectedCallback(){
    if(this.started)return;
    this.started=true;this.evolve=this.getAttribute('mode')!=='evaluate';
    this.addEventListener('click',e=>this.click(e).catch(err=>this.error(err)));
    this.addEventListener('change',e=>this.changed(e));
    this.addEventListener('submit',e=>{e.preventDefault();this.submit().catch(err=>this.error(err));});
    this.addEventListener('input',e=>{if(e.target.name==='search'){this.filter=e.target.value;this.updateMenu();}});
    this.load().catch(err=>this.error(err));
  }
  error(e){this.busy=false;const p=this.querySelector('[data-error]');if(p){p.textContent=e.message;this.button();}else this.innerHTML='<p role="alert">'+esc(e.message)+'</p><button data-refresh>重试</button>';}
  async load(fresh=false){
    if(!this.data)this.textContent='正在读取服务器设计目录和可用种子…';
    const data=await request(endpoint+'catalog'+(fresh?'?refresh=1':''));
    this.data=data;
    if(!this.isConnected)return;
    const wanted=this.caseId||new URLSearchParams(location.search).get('case');
    this.caseId=data.cases.find(c=>c.id===wanted)?.id||data.cases.find(c=>c.id==='sky130_sram_pair'&&c.ready)?.id||data.cases.find(c=>c.ready)?.id||data.cases[0]?.id;
    this.draw();this.dispatchEvent(new CustomEvent('catalog-ready',{bubbles:true,detail:data}));
  }
  get row(){return this.data.cases.find(c=>c.id===this.caseId);}
  element(name){return this.querySelector('[name="'+name+'"]');}
  range(){
    const needle=(this.filter||'').toLowerCase();
    return this.data.cases.filter(c=>(!this.pdk||String(c.pdk).toLowerCase()===this.pdk)&&[c.id,c.pdk,c.category].some(v=>String(v||'').toLowerCase().includes(needle)));
  }
  updateMenu(){
    const rows=this.range(),sel=this.element('case');
    if(!rows.some(c=>c.id===this.caseId))this.caseId=rows[0]?.id||'';
    sel.innerHTML=rows.map(c=>option(c.id,c.id+' · '+c.pdk+(c.ready?'':' · 待适配'),this.caseId)).join('');
    this.querySelector('[data-count]').textContent=rows.length+' / '+this.data.cases.length+' 个案例 · '+rows.filter(c=>c.ready).length+' 个具备布局输入';
    this.updateCase();
  }
  draw(){
    const pdks=[...new Set(this.data.cases.map(c=>String(c.pdk||'').toLowerCase()).filter(Boolean))].sort();
    this.innerHTML='<form class="evo-form"><section class="sheet"><div class="sheet-head"><h2>案例与种子程序</h2><small data-count></small></div><div class="pad"><div class="picker-search"><label>搜索案例<input type="search" name="search" value="'+esc(this.filter||'')+'" placeholder="案例名、工艺或设计类型"></label><label>工艺<select name="pdk">'+option('','全部工艺',this.pdk)+pdks.map(p=>option(p,p,this.pdk)).join('')+'</select></label></div><label>设计案例<select name="case"></select></label><p class="note" data-info></p><details data-ref><summary>查看服务器历史基准报告</summary><div data-reference></div></details><div class="picker-pair"><label>宏单元种子<select name="macro"></select></label><label>标准单元种子<select name="standard"></select></label></div><p class="note" data-origin></p><details><summary>查看种子源码</summary><div class="toolbar"><button type="button" data-code="macro">宏单元 C++</button><button type="button" data-code="standard">标准单元 C++</button></div><pre class="seed-code" data-code-text></pre></details></div></section>'+
    '<aside class="sheet brief"><div class="pad"><h2>'+(this.evolve?'演化设置':'测评配置')+'</h2><hr class="rule">'+(this.evolve?'<div class="picker-pair"><label>最多轮数<input type="number" name="rounds" min="1" max="20" value="5" required></label><label>提案方式<select name="proposer">'+option('qwen3.5:4b','本机模型 · ReEvo','qwen3.5:4b')+option('measured','实测反馈策略','')+'</select></label></div><p class="note">每轮各测一次交叉和变异。连续三轮门槛相同且改善不足 0.1% 时提前结束。</p>':'')+'<p data-scope></p><a class="full-choice" data-full href="/evaluation?view=dispatch">查看此案例的全流程配置</a><div class="toolbar"><button class="action" type="submit">'+(this.evolve?'开始演化':'运行服务器测评')+'</button><button type="button" data-refresh>刷新目录</button></div><p class="warn" role="alert" data-error></p></div></aside></form><details class="sources"><summary>此案例可参考的跨任务经验</summary><div data-memory></div></details>';
    this.updateMenu();
  }
  button(){const button=this.querySelector('button[type=submit]');if(button)button.disabled=this.busy||!this.row?.ready||!this.data?.live;}
  updateCase(){
    const c=this.row;
    for(const stage of ['macro','standard']){
      const sel=this.element(stage),prev=sel.value;
      const menu=this.data.seeds[stage],none=stage==='macro'&&c?.macros===0;
      sel.disabled=none||!c;
      sel.innerHTML=(none?menu.slice(0,1):menu).map(o=>option(o.id,none?'跳过 · 本例无硬宏':o.label,prev)).join('');
    }
    this.querySelector('[data-info]').textContent=c?[c.category,c.macros!=null?c.macros+' 个硬宏':null,c.cells!=null?c.cells.toLocaleString()+' 个标准单元':null,c.size].filter(Boolean).join(' · '):'当前筛选无匹配案例';
    const full=this.querySelector('[data-full]');full.hidden=this.evolve||!c;if(c)full.href='/evaluation?view=dispatch&case='+encodeURIComponent(c.id);
    const scope=this.querySelector('[data-scope]');
    scope.textContent=!c?'':!c.ready?c.reason:c.family==='dual-sram-postroute-ppa-v1'?'布线后协议测量 HPWL、功耗、时序、面积、实际线长、QoR 与 DRC。':'从基准 DEF 副本启动，原有硬宏可重新布局，其他固定实例和顶层引脚保持原位。测量 HPWL、STWL、面积、密度与布局违规。功耗、时序及布线 DRC 在此协议下未测。';
    this.querySelector('[data-error]').textContent=this.data.live?'':'服务器目录暂时离线，可浏览最近一次清单。';
    this.origins();this.button();
    const ref=this.querySelector('[data-ref]'),output=this.querySelector('[data-reference]');
    ref.hidden=!c||c.family!=='ibench-ipl-refinement-v1';ref.open=false;output.textContent='';
    ref.ontoggle=async()=>{
      if(!ref.open||!c)return;
      output.textContent='读取 iBench 基准报告…';
      try{const b=await request(endpoint+'reference?case='+encodeURIComponent(c.id));
        if(this.caseId===c.id)output.innerHTML='<p class="note">已有基准运行 · '+esc(b.source)+'</p><pre class="seed-code">'+esc(JSON.stringify(b.stages,null,2))+'</pre><small>SHA-256 · '+esc(b.sha256)+'</small>';
      }catch(e){output.textContent='此案例的历史报告当前不可用。';}
    };
    const panel=this.querySelector('[data-memory]');
    panel.textContent='展开后读取证据。';panel.parentElement.open=false;
    this.matchesForSeeds=[];
    panel.parentElement.ontoggle=async()=>{
      if(!panel.parentElement.open||!c)return;
      try{const {records,patterns}=await request(endpoint+'knowledge?case='+encodeURIComponent(c.id));if(this.caseId===c.id)this.matchesForSeeds=records;
        if(this.caseId===c.id)panel.innerHTML=records.length?patternList(patterns)+records.map((r,i)=>memoryCard(r)+'<button type="button" data-apply="'+i+'">采用这组种子复测</button>').join(''):'<p>当前案例类型尚无其他任务的已验证经验。</p>';}catch(e){panel.textContent=e.message;}
    };
  }
  origins(){
    const out=['macro','standard'].map(k=>this.data.seeds[k].find(s=>s.id===this.element(k).value)).filter(Boolean);
    this.querySelector('[data-origin]').textContent=out.map(v=>v.source+' · '+Object.values(v.values).join(' / ')+'%').join('　｜　');
    this.sourceRequest=null;
    this.querySelector('[data-code-text]').textContent='';
    for(const button of this.querySelectorAll('[data-code]'))button.disabled=this.element(button.dataset.code).disabled;
  }
  changed(e){
    if(e.target.name==='pdk'){this.pdk=e.target.value;this.updateMenu();}
    if(e.target.name==='case'){this.caseId=e.target.value;this.updateCase();}
    if(['macro','standard'].includes(e.target.name))this.origins();
  }
  async click(e){
    const apply=e.target.closest('[data-apply]');
    if(apply){
      const r=this.matchesForSeeds[Number(apply.dataset.apply)];
      if(!r)return;
      for(const stage of ['macro','standard']){
        const sel=this.element(stage);
        const match=this.data.seeds[stage].find(v=>Object.entries(v.values).every(([k,value])=>r.policy[k]===value));
        if(match&&!sel.disabled)sel.value=match.id;
      }
      this.origins();this.element('standard').focus();return;
    }
    if(e.target.closest('[data-refresh]'))await this.load(true);
    const button=e.target.closest('[data-code]');
    if(button){
      const stage=button.dataset.code,seed=this.element(stage).value,out=this.querySelector('[data-code-text]');
      const token=this.sourceRequest=Symbol();
      out.textContent='正在核对所选种子的源码…';
      try{
        const p=await request('/api/lab/seed-source/'+stage+'?seed='+encodeURIComponent(seed));
        if(this.sourceRequest===token)out.textContent=p.seed+'\n'+p.path+'\nSHA-256 '+p.sha256+'\n\n'+p.text;
      }catch(e){if(this.sourceRequest===token)out.textContent=e.message;}
    }
  }
  async submit(){
    if(this.busy||!this.row?.ready)return;
    const data={case:this.caseId,macro:this.element('macro').value,standard:this.element('standard').value};
    if(this.evolve)Object.assign(data,{rounds:this.element('rounds').valueAsNumber,proposer:this.element('proposer').value});
    else data.mode='layout';
    const key='pending-layout:'+JSON.stringify(data);
    data.id=sessionStorage.getItem(key)||(this.evolve?'evolution-':'dispatch-')+crypto.randomUUID().replaceAll('-','');
    sessionStorage.setItem(key,data.id);this.busy=true;this.button();
    const s=await request(this.evolve?'/api/lab/evolution':'/api/lab/runs',data);
    sessionStorage.removeItem(key);
    location.assign(this.evolve?'/evolution?task='+encodeURIComponent(s.id):'/evaluation?view=dispatch&run='+encodeURIComponent(s.id));
  }
}
customElements.define('layout-picker',LayoutPicker);
