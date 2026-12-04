export const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const seedNames = {baseline:'iEDA 原版', repeat:'基线独立复测', 'seed-macro':'宏平移种子', 'seed-standard':'Nesterov 种子'};
const names = {macro_x:'宏 X 行程', macro_y:'宏 Y 行程', momentum_curve:'动量混合', momentum_cap:'动量上限'};
export const opName = n => seedNames[n.slot] || ({crossover:'交叉',mutation:'精英变异'}[n.operator] ?? n.operator);
const svgStart = (w,h,label) => `<svg class="graph" viewBox="0 0 ${w} ${h}" role="group" aria-label="${esc(label)}"><defs><marker id="family-arrow-${h}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10" fill="#a5bda5"/></marker></defs>`;
function node(slot,x,y,sub,selected,elite=false,width=145) {
  return `<g class="node ${slot===selected?'chosen':''} ${elite?'elite':''}" data-node="${esc(slot)}" tabindex="0" role="button" aria-label="${esc(sub+' '+slot)}"><title>${esc(sub+' · '+slot)}</title><rect x="${x}" y="${y}" width="${width}" height="49" rx="5"/><text class="tag" x="${x+9}" y="${y+17}">${esc(sub)}</text><text x="${x+9}" y="${y+37}">${esc(slot)}</text></g>`;
}
export function roundGraph(h, round, selected) {
  const nodes = new Map(h.nodes.map(n=>[n.slot,n]));
  const children = round.slots.map(s=>nodes.get(s));
  const positions = new Map();
  const parentSlots = [...new Set(children.flatMap(n=>n.parents).filter(p=>!round.slots.includes(p)))];
  const base = !children.some(n=>n.parents.length);
  const height = base ? 100 : Math.max(170,parentSlots.length*60+47);
  let boxes='',lines='';
  function place(n,x,y,sub) {
    if (!n) return;
    positions.set(n.slot,[x,y]);
    boxes+=node(n.slot,x,y,sub,selected,n.slot===round.after);
  }
  if (base) {
    children.forEach((n,i)=>place(n,10+i*177,28,opName(n)));
  } else {
    parentSlots.forEach((s,i)=>place(nodes.get(s),8,25+i*61,s===round.before?'轮初精英':'父代'));
    children.forEach((n,i)=>place(n,210+i*198,Math.round(height/2)-25,opName(n)));
    for (const n of children) for (const parent of n.parents) {
      const from=positions.get(parent), to=positions.get(n.slot);
      if (!from || !to) continue;
      const [x,y]=from,[tx,ty]=to;
      // Arc over the crossover when mutation inherits a pre-existing elite.
      const bypass=tx-x>260;
      const cy=bypass?4:y+24, dy=bypass?4:ty+24;
      lines+=`<path class="edge" d="M${x+145} ${y+24} C${x+193} ${cy} ${tx-50} ${dy} ${tx-3} ${ty+24}" marker-end="url(#family-arrow-${height})"/>`;
    }
    if (round.after && nodes.has(round.after)) {
      const x=605, y=height-60, from=positions.get(round.after);
      if (from) lines+=`<path class="edge selected-edge" d="M${from[0]+72} ${from[1]+49} Q${from[0]+80} ${height-5} ${x} ${y+24}"/>`;
      boxes+=node(round.after,x,y,'轮末精英',selected,true,145);
    }
  }
  return svgStart(760,height,'该轮实际父子关系与选代结果')+lines+boxes+'</svg>';
}

export function allGraph(h,selected) {
  const positions = new Map(), rounds = h.rounds;
  const width=780, height=rounds.length*68+20;
  let edges='', nodes='';
  let lastElite=null;
  rounds.forEach((r,i)=>{
    const y=10+i*68, slots=r.slots;
    nodes+=`<text class="caption" x="3" y="${y+29}">${r.round===0?'种子':'R'+r.round}</text>`;
    slots.forEach((slot,j)=>{
      const x=slots.length>2?56+j*174:84+j*242;
      positions.set(slot,[x,y]);
      const n=h.nodes.find(n=>n.slot===slot);
      nodes+=node(slot,x,y,opName(n)+(slot===r.after?' · 轮末精英':''),selected,slot===r.after);
    });
    if (r.round && r.after) {
      const kept=lastElite?.slot===r.after;
      const from=kept?[lastElite.x,lastElite.y]:positions.get(r.after);
      const x=610;
      if (from) {
        const [fx,fy]=from;
        const path=kept?`M${x+72} ${fy+49}V${y-3}`:
          `M${fx+145} ${fy+24} C${fx+180} ${fy+24} ${x-40} ${y+24} ${x-3} ${y+24}`;
        edges+=`<path class="edge selected-edge" d="${path}" marker-end="url(#family-arrow-${height})"/>`;
      }
      nodes+=node(r.after,x,y,kept?'沿用精英':'轮末精英',selected,true);
      lastElite={slot:r.after,x,y};
    }
  });
  for (const n of h.nodes) for (const p of n.parents) {
    const from=positions.get(p),to=positions.get(n.slot);
    if (!from||!to) continue;
    const [x,y]=from,[tx,ty]=to;
    if (y===ty) edges+=`<path class="edge" d="M${x+145} ${y+24}H${tx-3}" marker-end="url(#family-arrow-${height})"/>`;
    else {
      const lane=x<=tx?x+164:x-16;
      edges+=`<path class="edge" opacity=".54" d="M${x+75} ${y+49} Q${lane} ${y+62} ${lane} ${y+65} L${lane} ${ty-8} Q${lane} ${ty-3} ${tx+65} ${ty}" marker-end="url(#family-arrow-${height})"/>`;
    }
  }
  return svgStart(width,height,'所有轮次的真实谱系，点击节点查看版本')+edges+nodes+'</svg>';
}

export function detail(n,h,c,evidence) {
  const changes = (n.parents.length?n.parents:['baseline']).map(id=>{
    const p=h.nodes.find(v=>v.slot===id);
    if (!p?.policy || !n.policy) return '';
    const differences=Object.keys(names).filter(k=>n.policy[k]!==p.policy[k]);
    return `<div class="readout"><small>相对 ${esc(id)}</small><p class="delta">${differences.length?differences.map(k=>esc(names[k])+' '+esc(p.policy[k])+'% → '+esc(n.policy[k])+'%').join('　'):'同一组布局参数'}</p></div>`;
  }).join('');
  return `<div class="sheet node-detail"><div class="sheet-head"><h2>${esc(n.slot)}</h2><span>${esc(opName(n))}</span></div><div class="pad">
  <dl class="facts"><dt>父代</dt><dd>${n.parents.map(esc).join('、')||'初始程序'}</dd><dt>选代结果</dt><dd>${esc(n.before||'—')} → ${esc(n.after||'历史口径未留存')}</dd><dt>当轮目标</dt><dd>${esc(n.objective||'未留存')}</dd></dl>${changes}
  <div class="evidence">${c?`<button data-report-slot="${esc(n.slot)}">查看测评指标</button> <a href="${evidence('native')}" target="_blank" rel="noopener">原生回执</a> ${n.slot==='baseline'||n.slot==='repeat'?'':`<a href="${evidence('patch')}" target="_blank" rel="noopener">源码补丁</a>`}`:esc(n.status)}</div>
  ${n.round===0?`<details class="sources" ${n.slot==='baseline'?'open':''}><summary>iEDA 种子源码与版本</summary><p class="note">宏阶段使用 PlacerIO::runMacroPlacement，标准单元阶段使用 iPL 的 Nesterov 求解器。基线由以下原始文件构建。种子变体的改动见各自的源码补丁。</p>${Object.entries(h.sources).map(([p,hash])=>`<p><button data-seed-source="${p.endsWith('ipl_io.cpp')?'macro':'standard'}">查看源码</button> <code>${esc(p)}</code><br><small>SHA-256 · ${esc(hash)}</small></p>`).join('')}</details>`:''}</div></div>`;
}

export function reflectionMarkup(memos) {
  return ['crossover','mutation'].map((op,i)=>{
    const m=memos[op];
    const title=i?'长期反思 · Long-term reflection':'短期反思 · Short-term reflection';
    if (!m) return `<article class="memo"><h3>${title}</h3><p>本轮未留存该阶段记录。</p></article>`;
    return `<article class="memo"><h3>${title}</h3><small>${esc((m.parents||[]).join('、'))} → ${esc(m.slot)} · ${esc(m.author||'作者未留存')}</small>
    <p>${esc(m.reflection||'未留存反思文本')}</p>${m.hypothesis?`<small>提案中的待验证假设</small><p>${esc(m.hypothesis)}</p>`:''}
    ${m.crossover_feedback?`<p class="note">已纳入交叉回执 · ${esc(m.crossover_feedback.slot)} · ${m.crossover_feedback.score!=null?'当轮分数 '+esc(m.crossover_feedback.score.toFixed(6)):'HPWL '+esc(m.crossover_feedback.hpwl_dbu)+' DBU'}</p>`:''}
    <details><summary>查看输入与来源</summary><p>上次长期反思 · ${esc(m.previous_long||'无已存输入')}</p><p>来源 · ${esc(m.source)}</p><code>${esc(m.context_id)}</code></details></article>`;
  }).join('');
}
