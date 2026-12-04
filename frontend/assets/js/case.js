import { api, card, chip, esc, toast } from './api.js';
import { getUploaded, importCsvFile } from './patients.js';

const LABS = [['creatinine', 'Creatinine', 'mg/dL'], ['egfr', 'eGFR', 'mL/min/1.73m²'], ['glucose', 'Blood glucose', 'mg/dL'], ['hba1c', 'HbA1c', '%'],
  ['wbc', 'WBC', '10^3/µL'], ['hemoglobin', 'Hemoglobin', 'g/dL'], ['platelets', 'Platelets', '10^3/µL'], ['ast', 'AST', 'U/L'], ['alt', 'ALT', 'U/L'],
  ['lactate', 'Lactate', 'mmol/L'], ['troponin', 'Troponin', 'ng/L']];
const $ = (id) => document.getElementById(id);
const num = (v) => (v === '' || v == null ? null : Number(v));
const csv = (v) => (v || '').split(/[,\n;]/).map((s) => s.trim()).filter(Boolean);
const localNow = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
const toIso = (v) => (v ? new Date(v).toISOString() : null);
const fromIso = (v) => { if (!v) return ''; const d = new Date(v); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };

const f = (id, label, type = 'text', extra = '') => `<div><label class="lbl text-navy/70 mb-1" for="${id}">${label}</label><input id="${id}" type="${type}" class="inp" ${extra}></div>`;
const sel = (id, label, opts) => `<div><label class="lbl text-navy/70 mb-1" for="${id}">${label}</label><select id="${id}" class="inp">${opts.map(([v, l]) => `<option value="${v}">${l}</option>`).join('')}</select></div>`;

function medRow(m = {}) {
  const d = document.createElement('div');
  d.className = 'grid grid-cols-2 md:grid-cols-8 gap-2 items-end med-row border border-slate-200 rounded-xl p-3 bg-slate-50 relative';
  d.innerHTML = ['name:Medication', 'active_ingredient:Active ingredient', 'strength_value:Strength', 'strength_unit:Str. unit', 'dose_value:Dose', 'dose_unit:Dose unit', 'route:Route', 'frequency:Frequency']
    .map((x) => { const [k, l] = x.split(':'); return `<div><label class="lbl text-slate-500 mb-1">${l}</label><input class="inp !py-1.5 !px-3 text-sm" data-k="${k}" value="${esc(m[k] ?? '')}"></div>`; }).join('') +
    `<button type="button" class="absolute -top-2 -right-2 bg-red-100 text-red-600 rounded-full w-6 h-6 flex items-center justify-center hover:bg-red-200 rm">×</button>`;
  d.querySelector('.rm').onclick = () => { d.remove(); refresh(); };
  d.querySelectorAll('input').forEach((i) => i.addEventListener('input', refresh));
  return d;
}
function allergyRow(a = {}) {
  const d = document.createElement('div');
  d.className = 'grid grid-cols-3 gap-2 items-end allergy-row border border-slate-200 rounded-xl p-3 bg-slate-50 relative';
  d.innerHTML = ['substance:Drug / ingredient', 'reaction:Reaction', 'severity:Severity'].map((x) => { const [k, l] = x.split(':'); return `<div><label class="lbl text-slate-500 mb-1">${l}</label><input class="inp !py-1.5 !px-3 text-sm" data-k="${k}" value="${esc(a[k] ?? '')}"></div>`; }).join('') +
    `<button type="button" class="absolute -top-2 -right-2 bg-red-100 text-red-600 rounded-full w-6 h-6 flex items-center justify-center hover:bg-red-200 rm">×</button>`;
  d.querySelector('.rm').onclick = () => { d.remove(); refresh(); };
  d.querySelectorAll('input').forEach((i) => i.addEventListener('input', refresh));
  return d;
}

export function readForm() {
  const rows = (sel_) => [...document.querySelectorAll(sel_)].map((r) => Object.fromEntries([...r.querySelectorAll('input[data-k]')].map((i) => [i.dataset.k, i.value.trim() === '' ? null : i.value.trim()])));
  const labsAt = toIso($('labs_at').value);
  const labs = LABS.map(([k, , u]) => ({ name: k, value: num($('lab_' + k).value), unit: $('labu_' + k).value.trim() || u, collected_at: labsAt })).filter((l) => l.value !== null);
  document.querySelectorAll('.extra-lab').forEach((r) => { const v = num(r.querySelector('[data-k=value]').value); const n = r.querySelector('[data-k=name]').value.trim(); if (n && v !== null) labs.push({ name: n, value: v, unit: r.querySelector('[data-k=unit]').value.trim() || null, collected_at: labsAt }); });
  const hep = $('hepatic').value;
  return {
    patient_id: $('patient_id').value.trim(), age: num($('age').value), sex: $('sex').value || null, weight_kg: num($('weight_kg').value), height_cm: num($('height_cm').value),
    presenting_complaint: $('complaint').value.trim(), symptom_duration: $('duration').value.trim() || null, symptom_severity: $('severity').value || null,
    symptoms: csv($('symptoms').value), history: csv($('history').value), known_conditions: csv($('conditions').value), clinical_notes: $('notes').value.trim() || null,
    working_diagnosis: $('wdx').value.trim(), hepatic_impairment: hep === '' ? null : hep === 'yes',
    vitals: { heart_rate: num($('hr').value), systolic_bp: num($('sbp').value), diastolic_bp: num($('dbp').value), respiratory_rate: num($('rr').value), spo2: num($('spo2').value), temperature_c: num($('temp').value), recorded_at: toIso($('vitals_at').value) },
    labs,
    investigations: [{ name: 'ECG', status: $('inv_ecg').value, result: $('inv_ecg_res').value.trim() || null }, { name: 'Serial hs-troponin', status: $('inv_trop').value, result: $('inv_trop_res').value.trim() || null }],
    medication_status: $('med_status').value,
    medications: rows('.med-row').map((m) => ({ ...m, strength_value: num(m.strength_value), dose_value: num(m.dose_value), name: m.name || '' })),
    allergy_status: $('allergy_status').value, allergies: rows('.allergy-row').filter((a) => a.substance),
    synthetic: true,
  };
}

export function fillForm(c) {
  const set = (id, v) => { $(id).value = v ?? ''; };
  set('patient_id', c.patient_id); set('age', c.age); set('sex', c.sex); set('weight_kg', c.weight_kg); set('height_cm', c.height_cm);
  set('complaint', c.presenting_complaint); set('duration', c.symptom_duration); set('severity', c.symptom_severity);
  set('symptoms', (c.symptoms || []).join(', ')); set('history', (c.history || []).join(', ')); set('conditions', (c.known_conditions || []).join(', ')); set('notes', c.clinical_notes);
  set('wdx', c.working_diagnosis); set('hepatic', c.hepatic_impairment == null ? '' : c.hepatic_impairment ? 'yes' : 'no');
  const v = c.vitals || {};
  set('hr', v.heart_rate); set('sbp', v.systolic_bp); set('dbp', v.diastolic_bp); set('rr', v.respiratory_rate); set('spo2', v.spo2); set('temp', v.temperature_c); set('vitals_at', fromIso(v.recorded_at));
  LABS.forEach(([k, , u]) => { const l = (c.labs || []).find((x) => x.name === k); set('lab_' + k, l ? l.value : ''); set('labu_' + k, l ? l.unit : u); });
  set('labs_at', fromIso(((c.labs || [])[0] || {}).collected_at));
  const inv = (n) => ((c.investigations || []).find((i) => i.name.toLowerCase().includes(n)) || {}).status || 'not_available';
  set('inv_ecg', inv('ecg')); set('inv_trop', inv('troponin'));
  const invr = (n) => ((c.investigations || []).find((i) => i.name.toLowerCase().includes(n)) || {}).result || '';
  set('inv_ecg_res', invr('ecg')); set('inv_trop_res', invr('troponin'));
  set('med_status', c.medication_status); $('meds').innerHTML = ''; (c.medications || []).forEach((m) => $('meds').appendChild(medRow(m)));
  set('allergy_status', c.allergy_status); $('allergies').innerHTML = ''; (c.allergies || []).forEach((a) => $('allergies').appendChild(allergyRow(a)));
  refresh();
}

let timer;
function refresh() {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    const box = $('completeness');
    if (!box) return;
    try {
      const v = await api.post('/api/cases/validate', readForm());
      const s = v.summary;
      
      // Group the fields
      const groups = {};
      v.fields.forEach((x) => { (groups[x.group] = groups[x.group] || []).push(x); });
      
      // Filter out optional missing fields to declutter the UI
      const optionalMissing = ['weight_kg', 'height_cm', 'symptom_duration', 'symptom_severity', 'hepatic_impairment', 'sex'];
      const isImportantMissing = (f) => f.state === 'missing' && !optionalMissing.includes(f.key);
      
      const importantMissingCount = v.fields.filter(isImportantMissing).length;
      
      let missingHtml = '';
      if (importantMissingCount > 0) {
         missingHtml += `<div class="mt-4 border border-amber-200 bg-amber-50 rounded-xl p-3"><b class="text-xs text-amber-900 block mb-1">Critical Missing Info (${importantMissingCount})</b><ul class="text-xs text-amber-800 list-disc pl-4 space-y-1">${v.fields.filter(isImportantMissing).map(f => `<li>${f.label}</li>`).join('')}</ul></div>`;
      }

      box.innerHTML = `<div class="flex items-center justify-between text-sm mb-2"><b class="font-head text-lg">Completeness</b><span class="font-mono font-bold">${s.completeness_pct}%</span></div>
        <div class="h-1.5 w-full bg-slate-100 rounded-full overflow-hidden mb-4"><div class="h-full bg-emerald-500 transition-all" style="width:${s.completeness_pct}%"></div></div>
        <p class="text-xs text-slate-500 mb-4">${s.available} fields ready. Missing data is never treated as normal.</p>
        ${v.blocking_errors.length ? `<div class="bg-red-50 border border-red-200 rounded-xl p-3 mb-4 text-xs text-red-800"><b>Must fix before saving:</b><ul class="list-disc pl-4 mt-1">${v.blocking_errors.map((e) => `<li>${esc(e)}</li>`).join('')}</ul></div>` : ''}
        ${missingHtml}
        <details class="mt-4"><summary class="text-xs font-semibold text-slate-500 cursor-pointer hover:text-slate-800">Show all field statuses</summary>
          <div class="mt-2 space-y-3">
          ${Object.entries(groups).map(([g, fs]) => `<div><div class="lbl text-[9px] text-slate-400 mb-1 border-b pb-1">${g}</div>${fs.map((x) => `<div class="flex justify-between items-center text-[11px] py-1 border-b border-slate-50 last:border-0"><span class="text-slate-600">${esc(x.label)}</span>${x.state !== 'available' ? chip(x.state) : '<span class="text-emerald-500">✓</span>'}</div>`).join('')}</div>`).join('')}
          </div>
        </details>`;
    } catch (e) { box.innerHTML = `<p class="text-xs text-red-700">${esc(e.message)}</p>`; }
  }, 450);
}

export async function renderNewCase(root, q = new URLSearchParams()) {
  root.innerHTML = `<div class="page-header">
      <p class="lbl">Patient Intake</p>
      <h1 class="page-title">New Clinical <span class="grad">Case.</span></h1>
      <p class="page-desc">Record the patient context and the initial working diagnosis. The specialist agents will challenge that diagnosis.</p>
    </div>
    
    <div class="mb-6 flex flex-wrap items-center gap-3 bg-white p-4 rounded-2xl border border-slate-200">
      <div class="flex-1 min-w-[200px]"><label class="lbl text-slate-500 mb-1">Load from Registry</label><select id="pat-select" class="inp bg-slate-50"><option value="">— Select —</option></select></div>
      <button type="button" id="pat-load" class="btn btn-navy mt-4">Load Form</button>
      <label class="btn btn-ghost mt-4 cursor-pointer">Import CSV<input type="file" id="csv-file" accept=".csv" class="hidden"></label>
    </div>

    <div class="grid lg:grid-cols-3 gap-6 items-start">
      <form id="form" class="lg:col-span-2 space-y-6" autocomplete="off">
        ${card('01 · Demographics', `<div class="grid grid-cols-2 md:grid-cols-4 gap-4">${f('patient_id', 'Patient ID *')}${f('age', 'Age *', 'number')}${sel('sex', 'Sex', [['', 'Not stated'], ['female', 'Female'], ['male', 'Male'], ['other', 'Other']])}${f('weight_kg', 'Weight (kg)', 'number')}${f('height_cm', 'Height (cm)', 'number')}</div>`)}
        
        ${card('02 · Presentation', `<div class="grid gap-4">${f('complaint', 'Presenting complaint *')}${f('duration', 'Duration')}${sel('severity', 'Severity', [['', 'Not stated'], ['mild', 'Mild'], ['moderate', 'Moderate'], ['severe', 'Severe']])}
          <div><label class="lbl text-navy/70 mb-1">Symptoms (comma sep)</label><textarea id="symptoms" class="inp" rows="2"></textarea></div>
          <div><label class="lbl text-navy/70 mb-1">History (comma sep)</label><textarea id="history" class="inp" rows="2"></textarea></div>
          <div><label class="lbl text-navy/70 mb-1">Conditions (comma sep)</label><textarea id="conditions" class="inp" rows="2"></textarea></div>
          <div><label class="lbl text-navy/70 mb-1">Notes</label><textarea id="notes" class="inp" rows="2"></textarea></div>
          ${sel('hepatic', 'Hepatic impairment', [['', 'Unknown'], ['no', 'No'], ['yes', 'Yes']])}
          <div class="mt-2">${f('wdx', 'Working diagnosis *')}</div>
        </div>`)}
        
        ${card('03 · Vital Signs', `<div class="grid grid-cols-2 md:grid-cols-4 gap-4">${f('hr', 'HR (bpm)', 'number')}${f('sbp', 'Systolic BP', 'number')}${f('dbp', 'Diastolic BP', 'number')}${f('rr', 'Resp Rate', 'number')}${f('spo2', 'SpO₂ (%)', 'number')}${f('temp', 'Temp (°C)', 'number')}${f('vitals_at', 'Recorded At', 'datetime-local')}</div>`)}
        
        ${card('04 · Laboratory Results', `<div class="grid grid-cols-2 md:grid-cols-4 gap-4">${LABS.map(([k, l]) => `<div><label class="lbl text-navy/70 mb-1">${l}</label><div class="flex gap-1"><input id="lab_${k}" type="number" step="any" class="inp"><input id="labu_${k}" class="inp !w-20 text-xs bg-slate-50"></div></div>`).join('')}</div>
          <div class="mt-4">${f('labs_at', 'Labs collected at', 'datetime-local')}</div>
          <div id="extra-labs" class="mt-4 space-y-2"></div><button type="button" id="add-lab" class="text-xs font-semibold text-forest hover:underline mt-3">+ Add other parameter</button>`)}
          
        ${card('05 · Investigations', `<div class="grid md:grid-cols-2 gap-4">${sel('inv_ecg', 'ECG Status', [['not_available', 'Not available'], ['pending', 'Pending'], ['available', 'Available']])}${f('inv_ecg_res', 'ECG Result')}${sel('inv_trop', 'Troponin Status', [['not_available', 'Not available'], ['pending', 'Pending'], ['available', 'Available']])}${f('inv_trop_res', 'Troponin Result')}</div>`)}

        ${card('06 · Medications & Allergies', `<div class="grid md:grid-cols-2 gap-6"><div><div class="mb-2">${sel('med_status', 'Medication Status', [['unknown', 'Unknown'], ['none_taking', 'None'], ['listed', 'Listed below']])}</div><div id="meds" class="space-y-2 mb-2"></div><button type="button" id="add-med" class="text-xs font-semibold text-forest hover:underline">+ Add medication</button></div>
          <div><div class="mb-2">${sel('allergy_status', 'Allergy Status', [['unknown', 'Unknown'], ['none_known', 'None'], ['known', 'Listed below']])}</div><div id="allergies" class="space-y-2 mb-2"></div><button type="button" id="add-allergy" class="text-xs font-semibold text-forest hover:underline">+ Add allergy</button></div></div>`)}
        
        <div class="flex flex-wrap gap-3 pt-4"><button type="button" id="save" class="btn btn-ghost">Save Case</button><button type="button" id="save-run" class="btn btn-primary">Save & Start Analysis</button></div>
      </form>

      <aside class="lg:sticky lg:top-24 self-start"><div class="card"><div class="card-b" id="completeness"><p class="text-sm text-slate-500 animate-pulse">Validating form...</p></div></div></aside>
    </div>`;
    
  LABS.forEach(([k, , u]) => { $('labu_' + k).value = u; });
  $('vitals_at').value = localNow(); $('labs_at').value = localNow();
  $('add-med').onclick = () => $('meds').appendChild(medRow());
  $('add-allergy').onclick = () => $('allergies').appendChild(allergyRow());
  $('add-lab').onclick = () => {
    const d = document.createElement('div'); d.className = 'grid grid-cols-4 gap-2 extra-lab relative';
    d.innerHTML = ['name:Parameter', 'value:Value', 'unit:Unit'].map((x) => { const [k, l] = x.split(':'); return `<div><label class="lbl text-slate-500 mb-1">${l}</label><input class="inp !py-1.5" data-k="${k}" ${k === 'value' ? 'type="number" step="any"' : ''}></div>`; }).join('') + `<button type="button" class="text-red-500 mt-5">×</button>`;
    d.querySelector('button').onclick = () => d.remove(); d.querySelectorAll('input').forEach((i) => i.addEventListener('input', refresh));
    $('extra-labs').appendChild(d);
  };
  
  const loadPatient = async (val) => {
    if (!val) return toast('Select a patient first.', 'error');
    const [src, id] = val.split(':');
    try {
      const c = src === 'up' ? getUploaded().find((p) => p.case.patient_id === id).case : await api.get(`/api/dataset/patients/${encodeURIComponent(id)}`);
      fillForm(c); toast(`Loaded ${id} into the form.`, 'ok');
    } catch (e) { toast(e.message, 'error'); }
  };
  const fillSelect = async (select = '') => {
    let bundled = [];
    try { bundled = (await api.get('/api/dataset/patients')).patients; } catch (e) { toast(e.message, 'error'); }
    const up = getUploaded();
    $('pat-select').innerHTML = `<option value="">— Select —</option>` +
      (up.length ? `<optgroup label="Imported CSV (${up.length})">${up.map((p) => `<option value="up:${esc(p.summary.patient_id)}">${esc(p.summary.patient_id)} · ${esc(p.summary.age)}y · ${esc(p.summary.presenting_complaint)}</option>`).join('')}</optgroup>` : '') +
      `<optgroup label="Bundled (${bundled.length})">${bundled.map((p) => `<option value="bd:${esc(p.patient_id)}">${esc(p.patient_id)} · ${esc(p.age)}y · ${esc(p.presenting_complaint)}</option>`).join('')}</optgroup>`;
    if (select) $('pat-select').value = select;
  };
  
  await fillSelect();
  $('pat-load').onclick = () => loadPatient($('pat-select').value);
  $('csv-file').onchange = async (e) => {
    const r = await importCsvFile(e.target.files[0]);
    if (r) { await fillSelect(); if (r.count) toast(`${r.count} patients imported.`, 'ok'); }
  };
  if (q.get('load')) { const v = q.get('load'); await fillSelect(v); await loadPatient(v); }
  
  const save = async (run) => {
    try {
      const r = await api.post('/api/cases', readForm());
      toast('Case saved', 'ok');
      location.hash = run ? `#/case/${r.case_id}/deliberation?auto=1` : `#/case/${r.case_id}/deliberation`;
    } catch (e) { toast(e.message, 'error'); }
  };
  $('save').onclick = () => save(false); $('save-run').onclick = () => save(true);
  $('form').addEventListener('input', refresh); $('form').addEventListener('change', refresh);
  refresh();
}