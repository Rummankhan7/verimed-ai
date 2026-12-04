// Router + dashboard.
import { api, card, chip, esc, fmtDate, setCaseBar, toast } from './api.js';
import { renderNewCase } from './case.js';
import { renderPatients } from './patients.js';
import { renderDeliberation } from './deliberation.js';
import { renderReport } from './report.js';
import { renderTreatment } from './treatment.js';
import { renderVerification } from './verification.js';
import { renderAudit, renderAuditCase } from './audit.js';
import { renderKnowledge } from './knowledge.js';

const NAV = [
  ['dashboard', 'Dashboard'],
  ['patients', 'Patient Registry'],
  ['new-case', 'New clinical case'],
  ['audit', 'Audit & case history']
];

const view = () => document.getElementById('view');

function renderNav(route) {
  const html = NAV.map(([k, l]) =>
    `<a href="#/${k}" class="block px-3 py-2 rounded-lg ${route === k ? 'bg-navy-700 text-white' : 'text-slate-300 hover:bg-navy-800'}">${l}</a>`
  ).join('');
  const navEl = document.getElementById('nav');
  if (navEl) navEl.innerHTML = html + `<a href="/docs" target="_blank" class="block px-3 py-2 rounded-lg text-slate-400 hover:bg-navy-800">API docs ↗</a>`;
  const navMobile = document.getElementById('nav-mobile');
  if (navMobile) navMobile.innerHTML = NAV.map(([k, l]) => `<a href="#/${k}">${l.split(' ')[0]}</a>`).join('');
}

async function dashboard() {
  setCaseBar(null);
  
  view().innerHTML = `<div class="space-y-8 pb-12">
    <!-- HERO -->
    <div class="pt-8 flex flex-col lg:flex-row lg:items-end justify-between gap-8">
      <div class="max-w-3xl">
        <p class="lbl text-forest mb-4">VeriMed / Clinical Intelligence Workspace</p>
        <h1 class="page-title !text-5xl md:!text-6xl">Your Clinical <span class="grad">Intelligence Centre.</span></h1>
        <p class="mt-5 text-lg text-navy/65 max-w-2xl leading-relaxed">Challenge diagnostic assumptions. Examine clinical evidence. Independently verify medication constraints.</p>
        <div class="mt-7 flex flex-wrap gap-3">
          <a href="#/new-case" class="btn btn-navy rounded-full px-6 py-3">+ New Clinical Case</a>
          <button id="demo" class="btn btn-ghost rounded-full px-6 py-3 bg-white border-slate-200">Load Demonstration Case</button>
        </div>
      </div>
      <div class="lbl text-navy/40 lg:text-right mb-2 hidden lg:block" id="today"></div>
    </div>

    <!-- ENGINES -->
    <div class="grid lg:grid-cols-2 gap-6">
      <!-- Engine 01 -->
      <div class="card p-7 relative overflow-hidden bg-white border border-slate-200">
        <p class="lbl text-forest mb-3">Engine 01 · Diagnostic Falsification</p>
        <h3 class="text-2xl font-extrabold font-head mb-3">Diagnostic Intelligence Engine</h3>
        <p class="text-slate-600 text-sm leading-relaxed mb-6">Three independent specialist agents challenge the initial working diagnosis and identify contradictions, missing evidence, and potentially dangerous alternatives.</p>
        
        <div class="flex justify-center mb-6">
          <svg viewBox="0 0 400 140" class="w-full max-w-sm">
            <g stroke="#cbd5e1" stroke-width="1.5" stroke-dasharray="4 4" fill="none">
              <path d="M80 30 Q 150 30 250 70"/><path d="M80 70 L 250 70"/><path d="M80 110 Q 150 110 250 70"/>
            </g>
            <circle cx="80" cy="30" r="12" fill="#477EBB" opacity="0.8"/><text x="100" y="34" font-size="10" font-family="monospace" fill="#64748b">CARDIOLOGY</text>
            <circle cx="80" cy="70" r="12" fill="#55BFC1" opacity="0.8"/><text x="100" y="74" font-size="10" font-family="monospace" fill="#64748b">TOX / METABOLIC</text>
            <circle cx="80" cy="110" r="12" fill="#8B75C7" opacity="0.8"/><text x="100" y="114" font-size="10" font-family="monospace" fill="#64748b">INFECTIOUS DISEASE</text>
            <circle cx="260" cy="70" r="24" fill="#20B879" opacity="0.15"/><circle cx="260" cy="70" r="10" fill="#138B65"/><circle cx="260" cy="70" r="3" fill="#fff"/>
            <text x="295" y="74" font-size="10" font-family="monospace" fill="#138B65" font-weight="bold">SYNTHESIS</text>
          </svg>
        </div>
        
        <div class="grid grid-cols-3 gap-2 mb-6" id="engine1-agents">
           <!-- Populated by JS -->
        </div>
        
        <div class="grid grid-cols-2 gap-4 mb-6">
          <div><div class="lbl text-slate-400">Model</div><div id="engModel" class="font-semibold text-sm mt-1">Checking…</div></div>
          <div><div class="lbl text-slate-400">Latest Analysis</div><div id="engLatest" class="font-semibold text-sm mt-1">—</div></div>
        </div>
        
        <a href="#/case/latest/deliberation" class="btn btn-primary rounded-full w-full">Start Diagnostic Analysis →</a>
      </div>

      <!-- Engine 02 -->
      <div class="card p-7 relative overflow-hidden bg-navy text-white border-none">
        <div class="absolute inset-0 opacity-[0.08]" style="background-image: radial-gradient(#fff 1px, transparent 1px); background-size: 16px 16px;"></div>
        <div class="relative z-10">
          <p class="lbl text-emerald mb-3">Engine 02 · Neuro-Symbolic Verification</p>
          <h3 class="text-2xl font-extrabold font-head mb-3">Formal Medication Verification</h3>
          <p class="text-white/70 text-sm leading-relaxed mb-6">Independently evaluate structured medication candidates against configured patient-specific constraints using deterministic Python rules and Microsoft Z3.</p>
          
          <div class="grid sm:grid-cols-2 gap-3 mb-6">
            <div class="border border-white/15 bg-white/5 rounded-xl p-3"><span class="lbl text-cyan block mb-1">01</span><span class="font-semibold text-sm">Candidate Normalization</span></div>
            <div class="border border-white/15 bg-white/5 rounded-xl p-3"><span class="lbl text-cyan block mb-1">02</span><span class="font-semibold text-sm">Clinical Rule Evaluation</span></div>
            <div class="border border-white/15 bg-white/5 rounded-xl p-3"><span class="lbl text-cyan block mb-1">03</span><span class="font-semibold text-sm">Z3 Constraint Solving</span></div>
            <div class="border border-white/15 bg-white/5 rounded-xl p-3"><span class="lbl text-cyan block mb-1">04</span><span class="font-semibold text-sm">Verification Report</span></div>
          </div>
          
          <div class="mb-6"><div class="lbl text-white/50 mb-1">Z3 Engine</div><div class="mt-1 flex items-center gap-2 text-sm font-semibold" id="z3Status"><i class="dot wait"></i> Checking…</div></div>
          
          <a href="#/case/latest/verification" class="btn bg-emerald text-navy hover:bg-[#2fd08e] rounded-full w-full">Open Verification Workspace →</a>
        </div>
      </div>
    </div>

    <!-- STATS -->
    <div id="stats"></div>

    <!-- SYSTEM STATUS -->
    <div>
      <h2 class="text-xl font-extrabold font-head mb-4">Live System Status</h2>
      <div id="status" class="grid md:grid-cols-2 lg:grid-cols-4 gap-4"></div>
    </div>

    <!-- TABLES -->
    <div class="grid lg:grid-cols-2 gap-6">
      <div id="recent-cases"></div>
      <div id="recent-ver"></div>
    </div>
  </div>`;

  // Helper to prevent errors if user clicks away before fetch completes
  const isViewActive = () => document.getElementById('view') && document.getElementById('view').contains(document.getElementById('today'));

  const d = new Date();
  const dateEl = document.getElementById('today');
  if (dateEl) dateEl.textContent = d.toLocaleDateString([], {weekday:'long', day:'numeric', month:'long', year:'numeric'}).toUpperCase();

  document.getElementById('demo').onclick = async (e) => {
    e.target.disabled = true;
    try {
      const demo = await api.get('/api/demo-case');
      const r = await api.post('/api/cases', demo);
      location.hash = `#/case/${r.case_id}/deliberation?auto=1`;
    } catch (err) { toast(err.message, 'error'); e.target.disabled = false; }
  };

  // Fetch and populate Engine 1 Agents status
  try {
    const cases = await api.get('/api/cases?limit=1');
    if (!isViewActive()) return; // Stop if user navigated away
    
    const hasCases = cases && cases.length > 0;
    const latest = hasCases ? cases[0] : null;
    
    if (latest) {
       const el = document.getElementById('engLatest');
       if(el) el.textContent = latest.analysis_status === 'complete' ? 'Report Ready' : (latest.analysis_status === 'running' ? 'Running...' : 'Idle');
    } else {
       const el = document.getElementById('engLatest');
       if(el) el.textContent = 'None yet';
    }

    const e1 = document.getElementById('engine1-agents');
    if (e1) {
      const ags = [['Cardiology', 'bg-[#477EBB]'], ['Tox / Metabolic', 'bg-[#55BFC1]'], ['Infectious Disease', 'bg-[#8B75C7]']];
      const isRunning = latest && latest.analysis_status === 'running';
      const isDone = latest && latest.analysis_status === 'complete';
      
      e1.innerHTML = ags.map(([name, color]) => `
        <div class="border border-slate-200 rounded-xl p-3 bg-slate-50 relative overflow-hidden">
          <div class="text-[10px] uppercase font-bold text-slate-500 mb-2 truncate" title="${name}">${name}</div>
          <div class="flex items-center gap-1.5 text-xs font-semibold ${isDone ? 'text-emerald-600' : isRunning ? 'text-blue-600' : 'text-slate-400'}">
            <i class="dot ${isDone ? 'ok' : isRunning ? 'wait' : 'bad'} !w-1.5 !h-1.5"></i>
            ${isDone ? 'Available' : isRunning ? 'Analyzing...' : 'Unavailable'}
          </div>
        </div>
      `).join('');
    }
  } catch (e) { /* silent */ }

  try {
    const s = await api.get('/api/system/status');
    if (!isViewActive()) return;
    
    const m = s.model, d = s.database;
    
    const elModel = document.getElementById('engModel');
    if(elModel) elModel.textContent = m.model_available ? m.model.split(':')[0] : 'Unavailable';
    
    const z3El = document.getElementById('z3Status');
    if(z3El) z3El.innerHTML = `<i class="dot ok"></i> Ready`;

    const mkStatusCard = (title, statusChip, subtitle, detail) => `
      <div class="card p-5 bg-white border border-slate-200">
        <div class="font-bold font-head mb-3">${title}</div>
        <div class="mb-2">${statusChip}</div>
        <div class="text-sm font-semibold text-navy mb-1">${subtitle}</div>
        <div class="text-xs text-slate-500 leading-relaxed break-words">${detail}</div>
      </div>
    `;

    const statEl = document.getElementById('status');
    if (statEl) {
      statEl.innerHTML = [
        mkStatusCard('Local model', chip(m.model_available ? 'ok' : 'error', m.model_available ? 'Ready' : 'Not ready'), esc(m.model), esc(m.error || 'Ollama reachable; model loaded in registry')),
        mkStatusCard('MongoDB', chip(d.status), esc(d.mode), esc(d.detail)),
        mkStatusCard('Agent engine', chip('ok', s.engine.name), esc(s.engine.name), esc(s.engine.note) + `<br><span class="text-slate-400">Slots: ${s.engine.max_concurrent_inference}</span>`),
        mkStatusCard('Rule set', chip('ok', 'Loaded'), `<span class="font-mono text-xs">${esc(s.rule_set_version)}</span>`, `${s.rule_count} rules · UNVERIFIED_DRAFT until review`)
      ].join('');
    }
  } catch (e) { 
    if (!isViewActive()) return;
    const statEl = document.getElementById('status');
    if (statEl) statEl.innerHTML = card('System', `<p class="text-sm text-red-700">${esc(e.message)}</p>`); 
  }

  try {
    const st = await api.get('/api/stats');
    if (!isViewActive()) return;
    
    const tile = (n, l, c) => `<div class="rounded-xl border ${c} p-4"><div class="text-3xl font-extrabold font-head mb-1">${n}</div><div class="text-[10px] font-bold uppercase tracking-wider opacity-80 leading-tight">${l}</div></div>`;
    const statEl = document.getElementById('stats');
    if (statEl) {
      statEl.innerHTML = card('Safety-net activity (live counts from this installation)', `<div class="grid grid-cols-2 md:grid-cols-5 gap-3 mt-1">
        ${tile(st.escalations, 'Emergency Escalations Surfaced', 'border-red-200 bg-red-50 text-red-900')}
        ${tile(st.verifications.UNSAT, 'Unsafe Candidates Caught (UNSAT)', 'border-red-200 bg-red-50 text-red-900')}
        ${tile(st.corrections_resolved, 'Corrections Resolved by Re-verification', 'border-teal-200 bg-teal-50 text-teal-900')}
        ${tile(st.verifications.UNKNOWN, 'Fail-closed UNKNOWN Results', 'border-amber-200 bg-amber-50 text-amber-900')}
        ${tile(st.cases, 'Cases Analyzed / Saved', 'border-slate-200 bg-slate-50 text-slate-800')}
      </div>`);
    }
  } catch (e) { /* stats are optional */ }

  try {
    const cases = await api.get('/api/cases?limit=8');
    if (!isViewActive()) return;
    const rcEl = document.getElementById('recent-cases');
    if (rcEl) {
      rcEl.innerHTML = card('Recent cases', cases.length ? `<table class="t"><thead><tr><th>Case</th><th>Working diagnosis</th><th>Created</th><th></th></tr></thead><tbody>${cases.map((c) => `<tr><td class="font-mono text-xs">${esc(c.patient_id)}</td><td class="font-medium">${esc(c.working_diagnosis)}</td><td class="text-xs text-slate-500">${fmtDate(c.created_at)}</td><td><a class="text-emerald-600 hover:underline" href="#/case/${c.case_id}/${c.analysis_status === 'complete' ? 'report' : 'deliberation'}">Open</a></td></tr>`).join('')}</tbody></table>` : '<div class="p-6 text-center text-sm text-slate-500">No cases yet.</div>');
    }
    
    const vers = await api.get('/api/verification?limit=8');
    if (!isViewActive()) return;
    const rvEl = document.getElementById('recent-ver');
    if (rvEl) {
      rvEl.innerHTML = card('Recent verification records', vers.length ? `<table class="t"><thead><tr><th>Candidate</th><th>Result</th><th>Attempt</th><th>When</th></tr></thead><tbody>${vers.map((v) => `<tr><td class="font-medium">${esc(v.ingredient || '—')}</td><td>${chip(v.status)}</td><td class="text-xs text-slate-500">${v.attempt}</td><td><a class="text-emerald-600 hover:underline text-xs" href="#/case/${v.case_id}/verification?rec=${v.verification_id}">${fmtDate(v.created_at)}</a></td></tr>`).join('')}</tbody></table>` : '<div class="p-6 text-center text-sm text-slate-500">No verifications yet.</div>');
    }
  } catch (e) { /* silently fail */ }
}

async function route() {
  const [path, qs] = (location.hash.replace(/^#/, '') || '/dashboard').split('?');
  const q = new URLSearchParams(qs || '');
  const p = path.split('/').filter(Boolean);

  if (p[0] === 'case' && p[1] === 'latest') {
    try {
      const cases = await api.get('/api/cases?limit=1');
      if (cases && cases.length) {
        const step = p[2] || 'deliberation';
        location.replace(`#/case/${cases[0].case_id}/${step}`);
        return;
      }
      location.replace('#/dashboard');
      return;
    } catch (e) {
      view().innerHTML = card('Error', `<p class="text-red-700 text-sm">Cannot resolve latest case: ${esc(e.message)}</p>`);
      return;
    }
  }

  renderNav(p[0] === 'case' ? '' : p[0]);
  window.scrollTo(0, 0);
  try {
    if (p[0] === 'case' && p[1]) {
      const id = p[1], step = p[2] || 'deliberation';
      setCaseBar(id, step);
      return await ({
        deliberation: renderDeliberation,
        report: renderReport,
        treatment: renderTreatment,
        verification: renderVerification
      }[step] || renderDeliberation)(view(), id, q);
    }
    if (p[0] === 'new-case') { setCaseBar(null); return await renderNewCase(view(), q); }
    if (p[0] === 'patients') { setCaseBar(null); return await renderPatients(view()); }
    if (p[0] === 'knowledge') { setCaseBar(null); return await renderKnowledge(view()); }
    if (p[0] === 'audit' && p[1] === 'case') { setCaseBar(null); return await renderAuditCase(view(), p[2]); }
    if (p[0] === 'audit') { setCaseBar(null); return await renderAudit(view()); }
    return await dashboard();
  } catch (e) {
    view().innerHTML = card('Error', `<p class="text-red-700 text-sm">${esc(e.message)}</p>`);
  }
}

window.addEventListener('hashchange', route);
route();