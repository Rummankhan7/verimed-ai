import { api, card, chip, esc, fmtDate, toast } from './api.js';

const items = (arr) => arr && arr.length ? `<ul class="clean-list !text-xs">${arr.map((i) => `<li>${esc(i.text || i)}</li>`).join('')}</ul>` : '<p class="text-xs text-slate-400 italic">None</p>';
let chartInst = null;

export async function renderReport(root, caseId) {
  let rep;
  try { rep = await api.get(`/api/cases/${caseId}/diagnostic-report`); }
  catch (e) { root.innerHTML = card('Error', `<p class="text-sm">${esc(e.message)}. <a href="#/case/${caseId}/deliberation" class="text-emerald-600 underline">Run analysis first.</a></p>`); return; }
  
  const s = rep.synthesis, ir = rep.investigation_ranking, reviewed = rep.review && rep.review.state === 'reviewed';
  
  root.innerHTML = `<div class="page-header flex justify-between items-end">
      <div><p class="lbl">Engine 01 · Evidence Synthesis</p><h1 class="page-title">Diagnostic <span class="grad">Reports.</span></h1><p class="page-desc">Review what the specialist agents challenged and record your clinical decision.</p></div>
      <div class="flex gap-2 mb-2 no-print"><button id="dl" class="btn btn-ghost">Download JSON</button><button id="pr" class="btn btn-ghost">Print</button></div>
    </div>
    
    <div class="grid lg:grid-cols-12 gap-6 items-start">
      <div class="lg:col-span-4 card p-0 overflow-hidden sticky top-24">
        <div class="p-4 border-b border-slate-100 bg-slate-50"><input class="inp bg-white" placeholder="Search reports..."></div>
        <div class="p-2 space-y-1 max-h-[70vh] overflow-y-auto">
           <button class="w-full text-left p-3 rounded-xl bg-mint border border-emerald-200">
             <div class="text-xs font-mono text-slate-500 mb-1">${fmtDate(rep.created_at)}</div>
             <div class="font-bold text-navy text-sm leading-tight">${esc(s.working_diagnosis)}</div>
             <div class="mt-2 flex gap-2">${chip(s.verdict)} ${chip(s.overall_urgency)}</div>
           </button>
        </div>
      </div>
      
      <div class="lg:col-span-8 space-y-6">
        ${['critical', 'high'].includes(s.overall_urgency) ? `<div class="bg-red-50 border-l-4 border-red-500 p-4 rounded-r-xl text-sm"><b class="text-red-900 block mb-1">⚠ ${esc(s.overall_urgency_label)}</b><span class="text-red-800">${esc(s.notice)}</span></div>` : ''}
        
        <div class="grid md:grid-cols-2 gap-4">
          ${card('Original Diagnosis', `<p class="font-bold text-lg text-navy mb-2">${esc(s.working_diagnosis)}</p><div>${chip(s.verdict)}</div><p class="text-xs text-slate-600 mt-3 leading-relaxed">${esc(s.verdict_explanation)}</p>`)}
          ${card('Urgency Assessment', `<div>${chip(s.overall_urgency)}</div><div class="mt-3 text-xs"><b class="text-slate-500 block mb-1">Basis:</b><ul class="list-disc pl-4 text-slate-700 space-y-1">${s.urgency_basis.map(esc).join('') || '<li>No configured rule fired</li>'}</ul></div>`)}
        </div>

        ${card('Key Findings', `<div class="grid md:grid-cols-2 gap-6">
          <div><div class="lbl text-emerald-600 mb-2">Supporting Evidence</div>${items(s.supporting_evidence)}</div>
          <div><div class="lbl text-red-600 mb-2">Contradictory Evidence</div>${items(s.contradictory_evidence)}</div>
        </div>`)}
        
        ${card('Potentially Dangerous Alternatives', s.potentially_urgent_alternatives.length ? `<div class="bg-amber-50 rounded-xl p-3"><ul class="clean-list !text-xs !border-none">${s.potentially_urgent_alternatives.map((a) => `<li><b>${esc(a.alternative)}</b> — flagged by ${esc(a.agent)}</li>`).join('')}</ul></div>` : '<p class="text-xs text-slate-500">None flagged by agents.</p>')}
        
        ${card('Investigation Ranking', `<div class="bg-slate-50 border border-slate-200 rounded-lg p-3 text-[11px] text-slate-500 mb-4 leading-relaxed">${esc(ir.disclaimer)}</div>
          <div class="grid md:grid-cols-2 gap-6 items-center"><div><canvas id="chart" height="200"></canvas></div><div><table class="t !text-xs"><thead><tr><th>Test</th><th>IG</th><th>Utility</th></tr></thead><tbody>${ir.ranking.map((r) => `<tr><td class="font-medium">${esc(r.test)}</td><td>${r.information_gain_bits}</td><td>${r.utility}</td></tr>`).join('')}</tbody></table></div></div>`)}

        ${card('Clinician Review Checkpoint', reviewed 
          ? `<div class="flex items-center gap-3 text-sm"><div class="bg-emerald-100 text-emerald-600 p-2 rounded-full"><svg width="20" height="20" fill="none" stroke="currentColor" stroke-width="2"><path d="M5 10l5 5L20 4"/></svg></div><div><b>Reviewed by ${esc(rep.review.reviewer)}</b><div class="text-xs text-slate-500">${fmtDate(rep.review.reviewed_at)}</div></div><a href="#/case/${caseId}/treatment" class="btn btn-primary ml-auto">Proceed to Treatment →</a></div>`
          : `<div class="space-y-4"><div class="grid md:grid-cols-2 gap-4"><div><label class="lbl text-slate-500 mb-1">Clinician Name</label><input id="rv-name" class="inp"></div><div><label class="lbl text-slate-500 mb-1">Note (optional)</label><input id="rv-note" class="inp"></div></div>
             <label class="flex items-start gap-3 text-sm p-3 border border-slate-200 rounded-xl bg-slate-50 cursor-pointer"><input type="checkbox" id="rv-ack" class="mt-0.5 w-4 h-4 accent-emerald-600"> <span class="text-slate-600">I have reviewed these AI-generated findings. I understand they are unverified, do not replace the working diagnosis, and that emergency assessment must not be delayed.</span></label>
             <button id="rv-btn" class="btn btn-primary w-full md:w-auto">Record Review</button></div>`)}
      </div>
    </div>`;
    
  if (ir.ranking.length && window.Chart) {
    if (chartInst) chartInst.destroy();
    chartInst = new Chart(document.getElementById('chart'), { type: 'bar', data: { labels: ir.ranking.map((r) => r.test), datasets: [{ label: 'Info Gain', data: ir.ranking.map((r) => r.information_gain_bits), backgroundColor: '#20B879', borderRadius: 4 }] }, options: { indexAxis: 'y', plugins: { legend: { display: false } } } });
  }
  
  const btn = document.getElementById('rv-btn');
  if (btn) btn.onclick = async () => {
    try {
      await api.post(`/api/cases/${caseId}/diagnostic-report/review`, { reviewer: document.getElementById('rv-name').value.trim(), acknowledged: document.getElementById('rv-ack').checked, note: document.getElementById('rv-note').value.trim() || null });
      toast('Clinician review recorded', 'ok'); renderReport(root, caseId);
    } catch (e) { toast(e.message, 'error'); }
  };
  document.getElementById('pr').onclick = () => window.print();
  document.getElementById('dl').onclick = () => {
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify(rep, null, 2)], { type: 'application/json' })); a.download = `verimed_report_${caseId}.json`; a.click();
  };
}