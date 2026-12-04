import { api, card, chip, esc, fmtTime, toast } from './api.js';

const AGENTS = [
  { k: 'cardiology', name: 'Cardiology', sub: 'Ischemic & structural heart', color: 'bg-[#477EBB]' },
  { k: 'toxmetabolic', name: 'Tox / Metabolic', sub: 'Renal, metabolic & drugs', color: 'bg-[#55BFC1]' },
  { k: 'infectious', name: 'Infectious Disease', sub: 'Systemic & local infection', color: 'bg-[#8B75C7]' }
];
let es = null;

const panel = (a) => `<section class="card flex flex-col" id="p-${a.k}">
  <div class="card-h bg-slate-50/50 flex-col !items-start gap-1">
    <div class="flex items-center gap-2 w-full"><i class="w-2.5 h-2.5 rounded-full ${a.color}"></i><span>${a.name}</span><span id="s-${a.k}" class="ml-auto">${chip('waiting')}</span></div>
    <div class="text-[10px] font-normal text-slate-500 uppercase tracking-wide">${a.sub}</div>
  </div>
  <div class="card-b space-y-4 text-sm flex-1">
    <div class="text-[11px] text-slate-400 font-mono">Started: <span id="t-${a.k}">—</span> · <span id="g-${a.k}">Waiting</span></div>
    
    <!-- FIXED PROGRESS BAR -->
    <div class="h-1.5 w-full bg-slate-100 rounded-full overflow-hidden">
      <div id="b-${a.k}" class="h-full bg-emerald-500 transition-all duration-500" style="width:0%"></div>
    </div>
    
    <p id="m-${a.k}" class="text-xs text-slate-500 italic min-h-[2rem]"></p>
    
    <div class="space-y-2">
      <div class="text-[10px] font-bold text-emerald-700 uppercase tracking-widest">Supporting</div><ul id="sup-${a.k}" class="clean-list !text-xs"></ul>
      <div class="text-[10px] font-bold text-red-700 uppercase tracking-widest mt-3">Contradictory</div><ul id="con-${a.k}" class="clean-list !text-xs"></ul>
      <div class="text-[10px] font-bold text-amber-700 uppercase tracking-widest mt-3">Missing</div><ul id="mis-${a.k}" class="clean-list !text-xs"></ul>
    </div>
    <div id="fin-${a.k}" class="text-xs text-slate-700 bg-slate-50 p-2 rounded-lg border border-slate-200 hidden mt-4"></div>
  </div></section>`;

const $ = (id) => document.getElementById(id);
const add = (id, text) => { const li = document.createElement('li'); li.textContent = text; $(id).appendChild(li); };

function feed(ev, text, cls = '') {
  const li = document.createElement('div');
  li.className = `py-1.5 border-b border-slate-100 text-xs flex gap-3 ${cls}`;
  li.innerHTML = `<span class="font-mono text-slate-400 shrink-0">${fmtTime(ev.ts)}</span> <span>${text}</span>`;
  const box = $('feed'); if (box) box.prepend(li);
}

function onEvent(ev, state) {
  if (ev.type === 'workflow' && ev.status === 'started') {
    feed(ev, `<b>Analysis started.</b> Engine: ${esc(ev.engine)} · Model: ${esc(ev.model)}`);
  } else if (ev.type === 'escalation') {
    $('banner').className = 'bg-red-50 border border-red-200 text-red-900 rounded-2xl p-5 text-sm mb-6 flex gap-4';
    $('banner').innerHTML = `<div class="text-2xl">⚠</div><div><div class="font-bold text-lg">${esc(ev.label)} — urgent clinician assessment warranted</div><p class="mt-1 text-red-800">${esc(ev.message)}</p>
      <ul class="list-disc pl-5 mt-2 text-xs font-medium">${ev.triggered.map((t) => `<li><span class="font-mono">${esc(t.rule_id)}</span>: ${esc(t.description)}</li>`).join('')}</ul></div>`;
  } else if (ev.type === 'agent_status') {
    const k = ev.agent;
    if($('s-' + k)) $('s-' + k).innerHTML = chip(ev.status);
    if($('g-' + k)) $('g-' + k).textContent = ev.stage || '';
    if($('m-' + k)) $('m-' + k).textContent = ev.message || '';
    if (ev.started_at && $('t-' + k)) $('t-' + k).textContent = fmtTime(ev.started_at);
    
    const b = $('b-' + k); 
    if (b) {
      if (ev.status === 'completed') {
        b.style.width = '100%';
        b.style.backgroundColor = '#10b981'; // emerald-500
      } else if (ev.status === 'failed' || ev.status === 'timed_out') {
        b.style.width = '100%';
        b.style.backgroundColor = '#ef4444'; // red-500
      } else if (ev.progress_chunks) {
        b.style.width = Math.min(90, 20 + 70 * ev.progress_chunks / 300) + '%';
        b.style.backgroundColor = '#10b981';
      } else {
        b.style.width = '10%';
        b.style.backgroundColor = '#94a3b8'; // slate-400
      }
    }
    
    if (ev.status !== 'analyzing') feed(ev, `<b>${esc(ev.name)}</b>: ${esc(ev.stage || ev.status)}`, ev.status === 'failed' ? 'text-red-700' : '');
  } else if (ev.type === 'agent_evidence') {
    const map = { supporting: 'sup', contradictory: 'con', missing: 'mis', concern: 'cnc' }[ev.kind];
    if($(`${map}-${ev.agent}`)) add(`${map}-${ev.agent}`, ev.text);
    
    const cons = $('cons-' + ev.kind);
    if (cons) { const li = document.createElement('li'); li.textContent = ev.text; cons.appendChild(li); }
  } else if (ev.type === 'note') {
    feed(ev, `<b>${esc(ev.name)}</b>: ${esc(ev.message)}`, 'text-amber-700');
  } else if (ev.type === 'workflow' && (ev.status === 'completed' || ev.status === 'failed')) {
    finish(state, ev);
  }
}

async function finish(state, ev) {
  if (es) { es.close(); es = null; }
  if($('run')) { $('run').disabled = false; $('run').textContent = 'Re-run Analysis'; }
  if (ev.status === 'completed') {
    if($('next')) $('next').classList.remove('hidden');
    try {
      const rep = await api.get(`/api/cases/${state.caseId}/diagnostic-report`);
      rep.agent_results.forEach((r) => {
        const el = $('fin-' + r.key);
        if (r.finding && el) { 
          el.classList.remove('hidden'); 
          el.innerHTML = `<b>Significance:</b> ${esc(r.finding.clinical_significance || '—')}<br><b>Uncertainty:</b> ${esc(r.finding.uncertainty_statement || '—')}`; 
        }
      });
    } catch (e) {}
  }
}

function connect(caseId, state) {
  if (es) es.close();
  const key = localStorage.getItem('verimed_api_key');
  es = new EventSource(`/api/cases/${caseId}/diagnostic-stream${key ? '?api_key=' + encodeURIComponent(key) : ''}`);
  es.onmessage = (m) => { try { onEvent(JSON.parse(m.data), state); } catch (e) { console.error(e); } };
}

export async function renderDeliberation(root, caseId, q) {
  const c = await api.get(`/api/cases/${caseId}`);
  const state = { caseId };
  const ctx = c.context;
  
  root.innerHTML = `<div class="page-header">
      <p class="lbl">Engine 01 · Diagnostic Falsification</p>
      <h1 class="page-title">Diagnostic <span class="grad">Deliberation.</span></h1>
      <p class="page-desc">Three independent specialists challenge the working diagnosis. Every finding on this page comes from the backend.</p>
    </div>
    
    <div class="bg-white border border-slate-200 rounded-2xl p-5 mb-6 flex flex-wrap gap-4 items-center">
      <div class="flex-1 min-w-[200px]"><label class="lbl text-slate-500 mb-1">Clinical Case</label><div class="font-semibold text-navy">${esc(ctx.working_diagnosis)} <span class="text-slate-400 font-normal text-sm ml-2">(${esc(ctx.presenting_complaint)})</span></div></div>
      <button id="run" class="btn btn-primary w-full md:w-auto">Run Diagnostic Analysis →</button>
      <a id="next" href="#/case/${caseId}/report" class="btn btn-navy hidden w-full md:w-auto">View Report →</a>
    </div>
    
    <div id="banner" class="hidden mb-6"></div>

    <div class="grid lg:grid-cols-3 gap-6 mb-6">${AGENTS.map(panel).join('')}</div>
    
    <div class="grid lg:grid-cols-2 gap-6">
      ${card('Live Event Feed', '<div id="feed" class="max-h-80 overflow-y-auto pr-2"></div>')}
      ${card('Consolidated Evidence', `<div class="text-xs mb-3"><b class="text-navy">Working dx:</b> ${esc(ctx.working_diagnosis)}</div>
        <div class="grid grid-cols-2 gap-6 text-xs">
          <div><div class="font-bold text-emerald-700 uppercase tracking-wider mb-2">Supporting</div><ul id="cons-supporting" class="clean-list"></ul></div>
          <div><div class="font-bold text-red-700 uppercase tracking-wider mb-2">Contradictory</div><ul id="cons-contradictory" class="clean-list"></ul></div>
          <div><div class="font-bold text-navy uppercase tracking-wider mb-2">Alternatives</div><ul id="cons-concern" class="clean-list"></ul></div>
          <div><div class="font-bold text-amber-700 uppercase tracking-wider mb-2">Missing</div><ul id="cons-missing" class="clean-list"></ul></div>
        </div>`)}
    </div>`;

  $('run').onclick = async () => {
    $('run').disabled = true; $('run').textContent = 'Running…';
    AGENTS.forEach(({k}) => { 
      ['sup', 'con', 'mis', 'cnc'].forEach((p) => { const el = $(`${p}-${k}`); if(el) el.innerHTML = ''; });
      const b = $('b-' + k); if(b) { b.style.width = '0%'; b.style.backgroundColor = '#10b981'; }
    });
    ['supporting', 'contradictory', 'concern', 'missing'].forEach((k) => { const el = $('cons-' + k); if(el) el.innerHTML = ''; });
    $('feed').innerHTML = ''; $('banner').className = 'hidden';
    try { await api.post(`/api/cases/${caseId}/diagnostic-analysis`); connect(caseId, state); }
    catch (e) { toast(e.message, 'error'); $('run').disabled = false; $('run').textContent = 'Run Diagnostic Analysis →'; }
  };
  
  if (q.get('auto') === '1' && c.analysis_status !== 'running') { history.replaceState(null, '', `#/case/${caseId}/deliberation`); $('run').click(); }
  else if (c.analysis_status === 'running' || c.analysis_status === 'complete') {
    connect(caseId, state);
    if (c.analysis_status === 'complete') { 
      $('run').textContent = 'Re-run Analysis'; 
      $('next').classList.remove('hidden'); 
      // Ensure bars are full if completed on load
      AGENTS.forEach(({k}) => { const b = $('b-' + k); if(b) { b.style.width = '100%'; b.style.backgroundColor = '#10b981'; } });
    }
    else { $('run').disabled = true; $('run').textContent = 'Running…'; }
  }
}