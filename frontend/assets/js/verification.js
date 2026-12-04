import { api, card, chip, esc, fmtDate, fmtTime, toast } from './api.js';

const STYLE = {
  SAT: ['border-emerald-500 bg-emerald-50', 'text-emerald-900', 'Eligible for clinician review — NOT a safety certificate.'],
  UNSAT: ['border-red-500 bg-red-50', 'text-red-900', 'Do not proceed with this candidate as proposed.'],
  UNKNOWN: ['border-amber-500 bg-amber-50', 'text-amber-900', 'Treat as NOT approved. Resolve the gaps.'],
};

const evRow = (e) => `<tr><td class="font-mono text-xs">${esc(e.rule_id)}<div class="text-[10px] text-slate-400">v${esc(e.rule_version)}</div></td><td>${esc(e.description)}<div class="text-[10px] text-slate-500">Applies: ${esc(e.applies_if.join(' AND ') || 'always')}</div></td>
  <td><div class="flex gap-1">${chip(e.severity === 'critical' ? 'critical' : 'high', e.severity)} <span class="chip chip-slate">${esc(e.enforcement)}</span></div></td>
  <td class="font-mono text-xs">${esc(e.expected)}</td><td class="font-mono text-xs">${esc(e.actual)}</td><td>${chip(e.result)}</td></tr>`;

function resultCard(a, isMulti = false) {
  const r = a.verification, st = STYLE[r.status];
  const groups = [['Failed', r.failed], ['Warnings', r.warnings], ['Passed', r.passed]].filter(([, x]) => x.length);
  return `<div class="space-y-6">
    <div class="rounded-xl border-2 ${st[0]} p-5"><div class="flex items-center gap-3 mb-2">${chip(r.status)}<span class="font-bold text-lg ${st[1]}">${esc(r.headline)}</span></div>
      <p class="text-sm ${st[1]} font-medium">${st[2]}</p>
      ${r.reasons.length ? `<ul class="list-disc pl-5 mt-3 text-sm text-red-800">${r.reasons.map(esc).join('')}</ul>` : ''}
      <p class="text-xs text-slate-600 mt-4 pt-3 border-t border-black/10">${esc(r.disclaimer)}</p></div>
      
    <div class="grid md:grid-cols-3 gap-4">
      ${card('Candidate', `<ul class="clean-list !text-xs !border-none"><li><span class="text-slate-500">Ingredient</span> <b>${esc(a.normalized.ingredient)}</b></li><li><span class="text-slate-500">Route</span> <b>${esc(a.normalized.route ?? '—')}</b></li><li><span class="text-slate-500">Daily Dose</span> <b>${esc(a.normalized.daily_dose_mg ?? '—')} mg</b></li></ul>`)}
      ${card('Solver', `<ul class="clean-list !text-xs !border-none"><li><span class="text-slate-500">Engine</span> <b>Z3 ${esc(r.solver.version || '?')}</b></li><li><span class="text-slate-500">Result</span> <b class="uppercase">${esc(r.solver.combined_hard_result || 'n/a')}</b></li><li><span class="text-slate-500">Time</span> <b>${r.solver.seconds}s</b></li></ul>`)}
      ${card('Metadata', `<ul class="clean-list !text-xs !border-none"><li><span class="text-slate-500">Rule Set</span> <b class="font-mono">${esc(r.rule_set_version)}</b></li><li><span class="text-slate-500">Evaluations</span> <b>${r.evaluations.length}</b></li><li><span class="text-slate-500">Corrections</span> <b>${a.attempt}</b></li></ul>`)}
    </div>
    ${groups.map(([t, rows]) => card(`${t} Constraints (${rows.length})`, `<div class="overflow-x-auto"><table class="t !text-xs"><thead><tr><th>Rule</th><th>Description</th><th>Type</th><th>Expected</th><th>Actual</th><th>Result</th></tr></thead><tbody>${rows.map(evRow).join('')}</tbody></table></div>`)).join('')}
  </div>`;
}

function interventionPanel(caseId) {
  return `<div class="mt-12 card border-2 border-navy/20 shadow-xl" id="intervention-panel">
    <div class="card-h bg-navy text-white !border-none">
      <div class="flex items-center gap-2"><svg width="20" height="20" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 4v16m8-8H4"/></svg> Clinician Intervention & Override</div>
    </div>
    <div class="card-b bg-slate-50">
      <p class="text-sm text-slate-600 mb-6">If the AI candidate is UNKNOWN, UNSAT, or clinically incorrect, you may manually enter a prescription below. It will be processed through the exact same deterministic Z3 rule engine for independent verification.</p>
      
      <div class="mb-6">
        <label class="lbl text-slate-700 mb-2">Clinical Rationale *</label>
        <textarea id="ci-rationale" class="inp bg-white" rows="2" placeholder="e.g., Adjusting dose due to patient's renal function. The AI candidate failed to account for the latest eGFR."></textarea>
      </div>

      <div class="mb-4 flex items-center justify-between">
        <label class="lbl text-slate-700">Medications</label>
        <button id="ci-add-med" class="btn btn-ghost !py-1 !px-3 text-xs bg-white">+ Add Medication</button>
      </div>
      
      <div id="ci-med-list" class="space-y-3 mb-6">
        <!-- Medication rows injected here -->
      </div>

      <div class="flex items-center gap-2 mb-6 p-3 bg-amber-50 border border-amber-200 rounded-lg text-xs text-amber-900">
        <svg width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/></svg>
        I confirm this prescription is clinically appropriate and I take responsibility for this override. SAT status remains a constraint check, not proof of clinical safety.
      </div>

      <div class="flex justify-end gap-3">
        <button id="ci-submit" class="btn btn-primary px-8">Submit for Z3 Re-verification →</button>
      </div>
      <div id="ci-status" class="mt-4 text-sm text-center font-medium hidden"></div>
    </div>
  </div>`;
}

function medRow(m = {}) {
  const d = document.createElement('div');
  d.className = 'grid grid-cols-2 md:grid-cols-7 gap-2 items-end ci-med-row bg-white border border-slate-200 rounded-xl p-3 relative';
  d.innerHTML = ['active_ingredient:Ingredient *', 'dose_value:Dose *', 'dose_unit:Unit *', 'route:Route', 'frequency:Frequency', 'duration_days:Duration (d)']
    .map((x) => { 
      const [k, l] = x.split(':'); 
      const type = ['dose_value', 'duration_days'].includes(k) ? 'number' : 'text';
      return `<div><label class="lbl text-slate-500 mb-1 text-[10px]">${l}</label><input type="${type}" class="inp !py-1.5 !px-3 text-sm" data-k="${k}" value="${esc(m[k] ?? '')}"></div>`; 
    }).join('') +
    `<button type="button" class="absolute -top-2 -right-2 bg-red-100 text-red-600 rounded-full w-6 h-6 flex items-center justify-center hover:bg-red-200 rm">×</button>`;
  d.querySelector('.rm').onclick = () => d.remove();
  return d;
}

export async function renderVerification(root, caseId, q) {
  const recs = await api.get(`/api/cases/${caseId}/verification-records`);
  let last = null; try { last = JSON.parse(sessionStorage.getItem('verimed_last_' + caseId) || 'null'); } catch (e) {}
  const recId = q.get('rec');
  
  let body = '';
  if (recId) {
    const r = await api.get(`/api/verification/${recId}`);
    body = `<p class="text-xs text-slate-500 mb-4">Stored record <span class="font-mono">${esc(r.verification_id)}</span> · ${fmtDate(r.created_at)}</p>` + resultCard({ candidate: r.original_candidate, normalized: r.normalized_candidate, verification: r.result });
  } else if (last) {
    body = `<div class="card mb-6"><div class="card-h bg-slate-50">Verification Sequence</div><div class="card-b"><div class="space-y-2 text-sm font-mono text-xs">${last.steps.map((s, i) => `<div class="flex gap-3"><span class="text-emerald-500 font-bold">✓</span><span>${esc(s.message)} <span class="text-slate-400">${fmtTime(s.ts)}</span></span></div>`).join('')}</div></div></div>
      ${last.attempts.map((a) => `<div class="mb-6"><h3 class="font-bold text-lg mb-3">${a.attempt === 0 ? 'Original Candidate' : 'Revision ' + a.attempt}</h3>${resultCard({ candidate: a.candidate, normalized: a.normalized, verification: a.verification })}</div>`).join('')}`;
  } else {
    body = card('No verification yet', `<p class="text-sm text-slate-600">Submit a candidate from <a href="#/case/${caseId}/treatment" class="text-emerald-600 underline">Treatment Planning</a>.</p>`);
  }

  root.innerHTML = `<div class="page-header">
      <p class="lbl">Engine 02 · Neuro-Symbolic Verification · Stage 05</p>
      <h1 class="page-title">Formal <span class="grad">Verification.</span></h1>
      <p class="page-desc">AI-assisted candidates are independently evaluated against configured patient-specific rules using deterministic Python and Microsoft Z3.</p>
    </div>
    
    <div class="bg-white border border-slate-200 rounded-2xl p-5 mb-6 flex flex-wrap gap-3 items-center">
      <div class="flex-1"><span class="text-xs font-mono text-slate-400 uppercase tracking-widest block mb-1">Clinical Case</span><div class="font-semibold text-navy">${esc(caseId)}</div></div>
      <button class="btn btn-ghost" onclick="location.hash='#/case/${caseId}/treatment'">Treatment Planning</button>
      <button class="btn btn-ghost" onclick="location.hash='#/case/${caseId}/deliberation'">Diagnostic Deliberation</button>
    </div>
    
    <div class="mb-6">${body}</div>
    
    ${recs.length ? card('Verification History', `<table class="t !text-xs"><thead><tr><th>Date</th><th>Attempt</th><th>Candidate</th><th>Result</th><th></th></tr></thead><tbody>${recs.map((r) => `<tr><td>${fmtDate(r.created_at)}</td><td>${r.attempt}</td><td class="font-medium">${esc(r.normalized_candidate.ingredient || '—')} ${esc(r.normalized_candidate.daily_dose_mg ?? '')} mg</td><td>${chip(r.status)}</td><td><a href="#/case/${caseId}/verification?rec=${r.verification_id}" class="text-emerald-600 hover:underline">Open</a></td></tr>`).join('')}</tbody></table>`) : ''}
    
    ${interventionPanel(caseId)}`;

  // Wire up intervention panel logic
  const medList = document.getElementById('ci-med-list');
  if (medList) {
    medList.appendChild(medRow()); // Start with one row
    
    document.getElementById('ci-add-med').onclick = () => medList.appendChild(medRow());
    
    document.getElementById('ci-submit').onclick = async (e) => {
      const rationale = document.getElementById('ci-rationale').value.trim();
      if (rationale.length < 3) return toast('Clinical rationale is required.', 'error');
      
      const meds = [...medList.querySelectorAll('.ci-med-row')].map(r => {
        const obj = {};
        r.querySelectorAll('input[data-k]').forEach(i => {
          const k = i.dataset.k;
          obj[k] = i.value.trim() === '' ? null : (i.type === 'number' ? parseFloat(i.value) : i.value.trim());
        });
        return obj;
      }).filter(m => m.active_ingredient && m.dose_value);

      if (!meds.length) return toast('Please enter at least one valid medication.', 'error');

      const btn = e.target;
      btn.disabled = true; btn.textContent = 'Processing Z3 Verification...';
      const statusEl = document.getElementById('ci-status');
      statusEl.classList.remove('hidden');
      statusEl.className = 'mt-4 text-sm text-center font-medium text-blue-600 animate-pulse';
      statusEl.textContent = 'Running verification...';

      try {
        const res = await api.post(`/api/cases/${caseId}/intervene`, { medications: meds, rationale });
        sessionStorage.setItem('verimed_last_' + caseId, JSON.stringify({
          steps: [{ message: "Clinician intervention submitted and verified.", ts: new Date().toISOString() }],
          attempts: res.attempts,
          final_status: res.final_status,
          label: res.label,
          max_correction_attempts: 0
        }));
        toast('Verification complete', 'ok');
        renderVerification(root, caseId, q);
      } catch (err) {
        toast(err.message, 'error');
        statusEl.className = 'mt-4 text-sm text-center font-medium text-red-600';
        statusEl.textContent = err.message;
        btn.disabled = false; btn.textContent = 'Submit for Z3 Re-verification →';
      }
    };
  }
}