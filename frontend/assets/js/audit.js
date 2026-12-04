import { api, card, chip, esc, fmtDate } from './api.js';

const evTable = (evs) => `<div class="overflow-x-auto max-h-[32rem] overflow-y-auto"><table class="t"><thead><tr><th>#</th><th>Time</th><th>Event</th><th>Agent</th><th>Status</th><th>Hash</th></tr></thead><tbody>${evs.map((e) => `<tr><td class="font-mono text-xs text-slate-400">${e.seq}</td><td class="whitespace-nowrap text-xs">${fmtDate(e.timestamp)}</td><td class="font-medium">${esc(e.event_type)}</td><td>${esc(e.agent || '—')}</td><td>${e.verification_status ? chip(e.verification_status) : ''} ${esc(e.clinician_review_state || '')}</td><td class="font-mono text-[10px] text-slate-400" title="${esc(e.hash)}">${esc(e.hash.slice(0, 8))}…</td></tr>`).join('')}</tbody></table></div>`;

export async function renderAudit(root) {
  const [cases, vers, events, rules] = await Promise.all([api.get('/api/cases?limit=100'), api.get('/api/verification?limit=100'), api.get('/api/audit?limit=300'), api.get('/api/rules')]);
  
  root.innerHTML = `<div class="page-header">
      <p class="lbl">Immutable Log · Traceable · Clinician-Supervised</p>
      <h1 class="page-title">Audit <span class="grad">History.</span></h1>
      <p class="page-desc">Every case, diagnostic challenge, treatment proposal, verification, and clinician review — recorded in order. Nothing on this page is invented.</p>
    </div>
    
    <div class="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
      <div class="stat-card"><div class="stat-val">${events.length}</div><div class="stat-lbl">Total Events</div></div>
      <div class="stat-card"><div class="stat-val">${cases.length}</div><div class="stat-lbl">Cases</div></div>
      <div class="stat-card"><div class="stat-val">${vers.length}</div><div class="stat-lbl">Verifications</div></div>
      <div class="stat-card"><div class="stat-val">${vers.filter(v => v.status === 'SAT').length}</div><div class="stat-lbl">SAT Results</div></div>
    </div>
    
    <div class="card mb-6 p-4 bg-slate-50 border-slate-200 flex flex-wrap gap-3 items-center">
       <button class="btn btn-ghost !py-1.5 !px-4 !bg-navy !text-white rounded-full text-xs">All</button>
       <button class="btn btn-ghost !py-1.5 !px-4 !bg-white rounded-full text-xs">Case</button>
       <button class="btn btn-ghost !py-1.5 !px-4 !bg-white rounded-full text-xs">Verification</button>
       <div class="ml-auto flex gap-2">
         <button id="chain" class="btn btn-ghost !py-1.5 text-xs">Verify Hash Chain</button>
         <span id="chain-res" class="text-xs flex items-center"></span>
       </div>
    </div>

    <div class="space-y-6">
      ${card('Event Timeline', evTable(events))}
      ${card('Cases', `<table class="t !text-xs"><thead><tr><th>Patient</th><th>Diagnosis</th><th>Status</th><th>Date</th><th></th></tr></thead><tbody>${cases.map((c) => `<tr><td class="font-mono text-slate-500">${esc(c.patient_id)}</td><td class="font-medium">${esc(c.working_diagnosis)}</td><td>${esc(c.analysis_status)}</td><td>${fmtDate(c.created_at)}</td><td><a href="#/audit/case/${c.case_id}" class="text-emerald-600 hover:underline">Record</a></td></tr>`).join('')}</tbody></table>`)}
      ${card('Active Rule Set', `<table class="t !text-xs"><thead><tr><th>Rule</th><th>Type</th><th>Version</th><th>Status</th></tr></thead><tbody>${rules.rules.map((r) => `<tr><td class="font-mono">${esc(r.rule_id)}</td><td>${esc(r.constraint_type.replace(/_/g, ' '))}</td><td>${esc(r.rule_version)}</td><td>${chip('missing', 'UNVERIFIED')}</td></tr>`).join('')}</tbody></table>`)}
    </div>`;
    
  document.getElementById('chain').onclick = async () => {
    const r = await api.get('/api/audit-chain');
    document.getElementById('chain-res').innerHTML = `${chip(r.valid ? 'ok' : 'error', r.valid ? 'Chain Intact' : 'Tampering Detected')} <span class="text-slate-500 ml-2">${r.checked} events checked</span>`;
  };
}

export async function renderAuditCase(root, caseId) {
  const [c, props, vers, events] = await Promise.all([api.get(`/api/cases/${caseId}`), api.get(`/api/cases/${caseId}/medication-proposals`), api.get(`/api/cases/${caseId}/verification-records`), api.get(`/api/cases/${caseId}/audit`)]);
  let rep = null; try { rep = await api.get(`/api/cases/${caseId}/diagnostic-report`); } catch (e) {}
  
  root.innerHTML = `<div class="page-header flex justify-between items-end">
      <div><p class="lbl">Case Record</p><h1 class="page-title">${esc(c.patient_id)} <span class="grad">Record.</span></h1></div>
      <a href="#/audit" class="btn btn-ghost mb-2">← All Records</a>
    </div>
    
    <div class="grid md:grid-cols-3 gap-6 mb-6">
      ${card('Case Info', `<ul class="clean-list !text-xs !border-none"><li><span class="text-slate-500">Diagnosis</span> <b>${esc(c.case.working_diagnosis)}</b></li><li><span class="text-slate-500">Created</span> <b>${fmtDate(c.created_at)}</b></li><li><span class="text-slate-500">Completeness</span> <b>${c.validation.summary.completeness_pct}%</b></li></ul>`)}
      ${card('Report', rep ? `<ul class="clean-list !text-xs !border-none"><li><span class="text-slate-500">Verdict</span> ${chip(rep.synthesis.verdict)}</li><li><span class="text-slate-500">Review</span> <b>${esc(rep.review.state)}</b></li></ul>` : '<p class="text-xs text-slate-500">None</p>')}
      ${card('Proposals', `<div class="stat-val">${props.length}</div><div class="stat-lbl">Generated</div>`)}
    </div>
    
    <div class="space-y-6">
      ${card('Audit Events', evTable(events))}
      ${card('Proposals', `<table class="t !text-xs"><thead><tr><th>Date</th><th>Candidate</th><th>Status</th></tr></thead><tbody>${props.map((p) => `<tr><td>${fmtDate(p.created_at)}</td><td class="font-medium">${esc(p.candidate.active_ingredient)}</td><td>${esc(p.status)}</td></tr>`).join('')}</tbody></table>`)}
      ${card('Verifications', `<table class="t !text-xs"><thead><tr><th>Date</th><th>Result</th><th></th></tr></thead><tbody>${vers.map((v) => `<tr><td>${fmtDate(v.created_at)}</td><td>${chip(v.status)}</td><td><a href="#/case/${caseId}/verification?rec=${v.verification_id}" class="text-emerald-600">Open</a></td></tr>`).join('')}</tbody></table>`)}
    </div>`;
}