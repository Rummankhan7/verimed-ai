import { api, card, chip, esc, toast } from './api.js';

const KEY = 'verimed_uploaded_patients';
export const getUploaded = () => { try { return JSON.parse(sessionStorage.getItem(KEY) || '[]'); } catch (e) { return []; } };
const setUploaded = (v) => sessionStorage.setItem(KEY, JSON.stringify(v));

export async function importCsvFile(file) {
  if (!file) return null;
  try {
    const text = await file.text();
    const r = await api.post('/api/dataset/import', { csv_text: text });
    setUploaded(r.patients);
    if (r.errors.length) toast(`${r.errors.length} row(s) rejected: ${r.errors.slice(0, 2).map((e) => (e.patient_id || 'row ' + e.row) + ': ' + e.error).join(' | ')}`, 'error');
    if (r.unknown_columns.length) toast('Ignored columns: ' + r.unknown_columns.join(', '));
    return r;
  } catch (e) { toast(e.message, 'error'); return null; }
}

export async function analyzeCase(caseObj) {
  const r = await api.post('/api/cases', caseObj);
  location.hash = `#/case/${r.case_id}/deliberation?auto=1`;
}

export async function renderPatients(root) {
  let bundled = [];
  try { const d = await api.get('/api/dataset/patients'); bundled = d.patients; } catch (e) { toast(e.message, 'error'); }
  const state = { source: getUploaded().length ? 'up' : 'bd', q: '' };
  const rows = () => (state.source === 'up' ? getUploaded().map((p) => p.summary) : bundled)
    .filter((p) => !state.q || JSON.stringify(p).toLowerCase().includes(state.q.toLowerCase()));
    
  const draw = () => {
    const up = getUploaded();
    const list = rows();
    document.getElementById('tbl').innerHTML = list.length ? `<table class="t"><thead><tr><th>ID</th><th>Age / sex</th><th>Complaint</th><th>Diagnosis</th><th>Scenario</th><th>eGFR</th><th>Medication</th><th></th></tr></thead><tbody>
      ${list.map((p) => `<tr><td class="font-mono text-xs text-slate-500">${esc(p.patient_id)}</td><td class="whitespace-nowrap">${esc(p.age)} / ${esc(p.sex || '?')}</td><td>${esc(p.presenting_complaint)}</td><td class="font-medium">${esc(p.working_diagnosis)}</td><td class="text-slate-500 text-xs max-w-xs leading-relaxed">${esc(p.scenario || '')}</td>
      <td>${p.egfr == null ? '—' : p.egfr < 45 ? chip('high', String(p.egfr)) : esc(p.egfr)}</td><td class="text-xs text-slate-500">${esc(p.medications)}</td>
      <td class="text-right whitespace-nowrap"><button class="btn btn-primary !py-1.5 !px-4 text-xs an mr-2" data-id="${esc(p.patient_id)}">Analyze</button> <a class="btn btn-ghost !py-1.5 !px-4 text-xs" href="#/new-case?load=${state.source === 'up' ? 'up' : 'bd'}:${encodeURIComponent(p.patient_id)}">Edit</a></td></tr>`).join('')}</tbody></table>`
      : '<div class="p-12 text-center text-slate-500">No patients match your search.</div>';
    document.getElementById('cnt').textContent = `${list.length} patient(s)`;
    document.getElementById('src-up').textContent = `Imported CSV (${up.length})`;
    
    document.querySelectorAll('.an').forEach((b) => (b.onclick = async () => {
      b.disabled = true; b.textContent = 'Loading...';
      try {
        const id = b.dataset.id;
        const c = state.source === 'up' ? getUploaded().find((p) => p.case.patient_id === id).case : await api.get(`/api/dataset/patients/${encodeURIComponent(id)}`);
        await analyzeCase(c);
      } catch (e) { toast(e.message, 'error'); b.disabled = false; b.textContent = 'Analyze'; }
    }));
  };
  
  root.innerHTML = `<div class="page-header flex justify-between items-end">
      <div><p class="lbl">Database</p><h1 class="page-title">Patient <span class="grad">Registry.</span></h1><p class="page-desc">Synthetic patients only. Select a patient to analyze immediately or load them into the case form to edit.</p></div>
      <div class="flex gap-2 mb-2"><label class="btn btn-navy cursor-pointer">Import CSV<input id="csv" type="file" accept=".csv" class="hidden"></label>
      <a class="btn btn-ghost" href="/api/dataset/patients.csv">Download Dataset</a></div>
    </div>
    
    <div class="card overflow-hidden">
      <div class="p-4 border-b border-slate-100 bg-slate-50 flex flex-wrap gap-3 items-center">
        <button id="src-bd" class="btn btn-ghost !py-1.5 !px-4 text-xs rounded-full">Bundled (${bundled.length})</button>
        <button id="src-up" class="btn btn-ghost !py-1.5 !px-4 text-xs rounded-full">Imported (0)</button>
        <input id="q" class="inp !w-72 ml-auto bg-white" placeholder="Search id, complaint, diagnosis...">
        <span id="cnt" class="text-xs font-mono text-slate-500"></span>
      </div>
      <div id="tbl" class="overflow-x-auto"></div>
    </div>`;
    
  const tab = () => { 
    document.getElementById('src-bd').classList.toggle('!bg-navy', state.source === 'bd'); document.getElementById('src-bd').classList.toggle('!text-white', state.source === 'bd');
    document.getElementById('src-up').classList.toggle('!bg-navy', state.source === 'up'); document.getElementById('src-up').classList.toggle('!text-white', state.source === 'up'); 
  };
  document.getElementById('src-bd').onclick = () => { state.source = 'bd'; tab(); draw(); };
  document.getElementById('src-up').onclick = () => { state.source = 'up'; tab(); draw(); };
  document.getElementById('q').oninput = (e) => { state.q = e.target.value; draw(); };
  document.getElementById('csv').onchange = async (e) => { const r = await importCsvFile(e.target.files[0]); if (r && r.count) { state.source = 'up'; toast(`${r.count} imported`, 'ok'); } tab(); draw(); };
  tab(); draw();
}