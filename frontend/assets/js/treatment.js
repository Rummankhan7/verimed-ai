import { api, card, chip, esc, fmtDate, toast } from './api.js';

const FIELDS = [['medication_name', 'Medication'], ['active_ingredient', 'Ingredient'], ['strength_value', 'Strength'], ['strength_unit', 'Str. Unit'], ['dose_value', 'Dose'], ['dose_unit', 'Dose Unit'], ['route', 'Route'], ['frequency', 'Frequency'], ['duration_days', 'Duration (d)']];
const $ = (id) => document.getElementById(id);
const DEMO_CANDIDATE = { medication_name: 'Metformin', active_ingredient: 'metformin', strength_value: 500, strength_unit: 'mg', dose_value: 1000, dose_unit: 'mg', route: 'oral', frequency: 'BID', reason: 'Clinician-entered TEST candidate for UNSAT (eGFR 32 with 2000 mg/day).', is_new_start: false, replaces_current_medication: true, source: 'clinician_entered' };

function candidateForm(c) {
  return `<div class="grid grid-cols-2 md:grid-cols-4 gap-3">${FIELDS.map(([k, l]) => `<div><label class="lbl text-slate-500 mb-1">${l}</label><input class="inp !py-1.5" data-c="${k}" value="${esc(c[k] ?? '')}"></div>`).join('')}
    <div><label class="lbl text-slate-500 mb-1">New Start?</label><select class="inp !py-1.5" data-c="is_new_start"><option value="">Unknown</option><option value="true" ${c.is_new_start === true ? 'selected' : ''}>Yes</option><option value="false" ${c.is_new_start === false ? 'selected' : ''}>No</option></select></div>
    <div><label class="lbl text-slate-500 mb-1">Replaces current?</label><select class="inp !py-1.5" data-c="replaces_current_medication"><option value="false">No</option><option value="true" ${c.replaces_current_medication ? 'selected' : ''}>Yes</option></select></div></div>
    <div class="mt-3"><label class="lbl text-slate-500 mb-1">Reason</label><input class="inp !py-1.5" data-c="reason" value="${esc(c.reason ?? '')}"></div>`;
}
function readCandidate(source) {
  const o = {};
  document.querySelectorAll('[data-c]').forEach((i) => {
    const k = i.dataset.c; let v = i.value.trim();
    if (['strength_value', 'dose_value', 'duration_days', 'total_daily_dose_mg'].includes(k)) v = v === '' ? null : Number(v);
    else if (k === 'is_new_start') v = v === '' ? null : v === 'true';
    else if (k === 'replaces_current_medication') v = v === 'true';
    else v = v === '' ? null : v;
    o[k] = v;
  });
  o.medication_name = o.medication_name || ''; o.source = source; return o;
}

export async function renderTreatment(root, caseId) {
  const [c, props] = await Promise.all([api.get(`/api/cases/${caseId}`), api.get(`/api/cases/${caseId}/medication-proposals`)]);
  let rep = null; try { rep = await api.get(`/api/cases/${caseId}/diagnostic-report`); } catch (e) {}
  const reviewed = rep && rep.review && rep.review.state === 'reviewed';
  const ctx = c.context;
  let current = props[0] || null, currentCand = current ? (current.candidate) : {}, source = current ? current.origin : 'clinician_entered';
  
  root.innerHTML = `<div class="page-header">
      <p class="lbl">Engine 02 · Neuro-Symbolic Verification · Stage 04</p>
      <h1 class="page-title">Treatment <span class="grad">Planning.</span></h1>
      <p class="page-desc">The AI proposes a structured candidate. It is <b>not verified here</b> — every proposal must pass independent formal verification before clinician review.</p>
    </div>
    
    ${reviewed ? '' : `<div class="bg-amber-50 border border-amber-200 rounded-xl p-4 text-sm text-amber-900 mb-6 flex justify-between items-center"><span><b>Locked.</b> Review the diagnostic report first.</span><a href="#/case/${caseId}/report" class="btn btn-ghost !py-1.5 text-xs">Go to Report →</a></div>`}
    
    <div class="grid lg:grid-cols-3 gap-6 items-start">
      <div class="lg:col-span-2 space-y-6">
        ${card('Clinician Intent', `<textarea id="intent" class="inp" rows="2" placeholder="e.g. Review ongoing metformin therapy for this patient"></textarea>
          <div class="flex flex-wrap gap-2 mt-3"><button id="gen" class="btn btn-primary" ${reviewed ? '' : 'disabled'}>Generate AI Candidate</button><button id="demo-cand" class="btn btn-ghost" ${reviewed ? '' : 'disabled'}>Load Test Candidate</button></div>`)}
          
        <div id="cand-wrap" class="${current ? '' : 'hidden'}"></div>
        
        ${props.length ? card('Previous Proposals', `<table class="t !text-xs"><tr><th>Date</th><th>Medication</th><th>Status</th></tr>${props.map((p) => `<tr><td>${fmtDate(p.created_at)}</td><td class="font-medium">${esc(p.candidate.active_ingredient || p.candidate.medication_name)}</td><td>${esc(p.status)} ${p.final_verification_status ? chip(p.final_verification_status) : ''}</td></tr>`).join('')}</table>`) : ''}
      </div>
      
      <div class="space-y-4">
        ${card('Patient Context', `<ul class="clean-list !text-xs !border-none">
          <li><span class="text-slate-500">Age / Weight</span> <b>${esc(ctx.age)} y / ${esc(ctx.weight_kg ?? '?')} kg</b></li>
          <li><span class="text-slate-500">Renal</span> <b>eGFR ${ctx.labs?.egfr?.value || '?'}</b></li>
          <li><span class="text-slate-500">Hepatic</span> <b>${ctx.hepatic_impairment == null ? 'Unknown' : ctx.hepatic_impairment ? 'Yes' : 'No'}</b></li>
          <li><span class="text-slate-500">Meds</span> <b>${esc((ctx.medications || []).map((m) => m.ingredient || m.name).join(', ') || 'None')}</b></li>
          <li><span class="text-slate-500">Allergies</span> <b>${esc((ctx.allergies || []).map((a) => a.substance).join(', ') || 'None')}</b></li>
        </ul>`)}
        
        ${card('Verification Status', `<div class="flex items-center gap-2 mb-2">${current && current.final_verification_status ? chip(current.final_verification_status) : chip('waiting', 'Not verified')}</div>
          <p class="text-xs text-slate-500 mb-3">Candidates must pass the deterministic Z3 engine before they can be used.</p>
          <a href="#/case/${caseId}/verification" class="btn btn-navy w-full">Open Verification →</a>`)}
      </div>
    </div>`;

  const showCandidate = (cand, prop) => {
    currentCand = cand; current = prop;
    const w = $('cand-wrap'); w.classList.remove('hidden');
    const label = prop ? prop.label : 'Clinician-entered candidate — pending formal verification.';
    w.innerHTML = card('Medication Candidate', `<div class="bg-blue-50 text-blue-900 text-xs rounded-lg p-3 mb-4"><b>${esc(label)}</b></div>
      ${candidateForm(cand)}
      <label class="flex items-center gap-2 text-sm mt-4 p-3 bg-slate-50 border border-slate-200 rounded-xl cursor-pointer"><input type="checkbox" id="corr" checked class="w-4 h-4 accent-emerald-600"> Allow bounded closed-loop correction if UNSAT (max 2 attempts)</label>
      <button id="verify" class="btn btn-primary mt-4 w-full">Submit to Formal Verification (Z3) →</button>`);
    $('verify').onclick = async (e) => {
      e.target.disabled = true; e.target.textContent = 'Verifying…';
      try {
        const body = { candidate: readCandidate(prop ? prop.origin : source), run_correction: $('corr').checked, proposal_id: prop ? prop.proposal_id : null };
        const r = await api.post(`/api/cases/${caseId}/verify-medication`, body);
        sessionStorage.setItem('verimed_last_' + caseId, JSON.stringify(r));
        location.hash = `#/case/${caseId}/verification`;
      } catch (err) { toast(err.message, 'error'); e.target.disabled = false; e.target.textContent = 'Submit to Formal Verification (Z3) →'; }
    };
  };
  if (current) showCandidate(currentCand, current);
  
  $('gen').onclick = async (e) => {
    const intent = $('intent').value.trim();
    if (intent.length < 3) return toast('Enter treatment intent first.', 'error');
    e.target.disabled = true; e.target.textContent = 'Planner running…';
    try { const p = await api.post(`/api/cases/${caseId}/treatment-plan`, { treatment_intent: intent }); source = 'ai_planner'; showCandidate(p.candidate, p); toast('Candidate generated', 'ok'); }
    catch (err) { toast(err.message, 'error'); }
    e.target.disabled = false; e.target.textContent = 'Generate AI Candidate';
  };
  $('demo-cand').onclick = () => { source = 'clinician_entered'; showCandidate(DEMO_CANDIDATE, null); };
}