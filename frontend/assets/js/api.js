export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function errMessage(body, status) {
  const d = body && body.detail;
  if (!d) return `Request failed (HTTP ${status})`;
  if (typeof d === 'string') return d;
  return [d.message, ...(d.errors || [])].filter(Boolean).join(' — ');
}

async function request(path, opts = {}) {
  const headers = { 'Content-Type': 'application/json', ...(opts.headers || {}) };
  const key = localStorage.getItem('verimed_api_key');
  if (key) headers['X-API-Key'] = key;
  let res;
  try {
    res = await fetch(path, { ...opts, headers });
  } catch (e) {
    throw new Error('Cannot reach the backend. Is the server running?');
  }
  let body = null;
  try { body = await res.json(); } catch (e) {}
  if (res.status === 401) {
    const k = prompt('This server requires an API key:');
    if (k) { localStorage.setItem('verimed_api_key', k); return request(path, opts); }
  }
  if (!res.ok) throw new Error(errMessage(body, res.status));
  return body;
}

export const api = {
  get: (p) => request(p),
  post: (p, data) => request(p, { method: 'POST', body: JSON.stringify(data ?? {}) }),
};

export function toast(msg, kind = 'info') {
  const el = document.createElement('div');
  const bg = kind === 'error' ? 'bg-red-600' : kind === 'ok' ? 'bg-emerald-600' : 'bg-navy';
  el.className = `${bg} text-white text-sm font-medium px-5 py-3 rounded-xl shadow-lg max-w-sm transition-all`;
  el.textContent = msg;
  const container = document.getElementById('toasts');
  if(container) container.appendChild(el);
  setTimeout(() => el.remove(), kind === 'error' ? 9000 : 4000);
}

export const fmtTime = (iso) => (iso ? new Date(iso).toLocaleTimeString() : '—');
export const fmtDate = (iso) => (iso ? new Date(iso).toLocaleString() : '—');

const CHIP = {
  waiting: ['chip-slate', 'Waiting'], initializing: ['chip-sky', 'Initializing'], analyzing: ['chip-sky', 'Analyzing'],
  evidence_identified: ['chip-teal', 'Evidence identified'], concern_identified: ['chip-amber', 'Concern identified'],
  completed: ['chip-teal', 'Completed'], failed: ['chip-red', 'Failed'], timed_out: ['chip-red', 'Timed out'],
  available: ['chip-teal', 'Available'], missing: ['chip-amber', 'Missing'], stale: ['chip-amber', 'Stale'],
  conflicting: ['chip-red', 'Conflicting'], invalid: ['chip-red', 'Invalid'],
  critical: ['chip-red', 'Critical'], high: ['chip-amber', 'High'], moderate: ['chip-sky', 'Moderate'],
  low: ['chip-slate', 'Low'], insufficient_information: ['chip-slate', 'Insufficient'],
  SAT: ['chip-teal', 'SAT'], UNSAT: ['chip-red', 'UNSAT'], UNKNOWN: ['chip-amber', 'UNKNOWN'],
  supported: ['chip-teal', 'Supported'], challenged: ['chip-amber', 'Challenged'], unresolved: ['chip-sky', 'Unresolved'],
  passed: ['chip-teal', 'Passed'], not_applicable: ['chip-slate', 'N/A'], inconclusive: ['chip-amber', 'Inconclusive'],
  ok: ['chip-teal', 'OK'], degraded: ['chip-amber', 'Degraded'], error: ['chip-red', 'Error'],
};
export function chip(key, label) {
  const [cls, text] = CHIP[key] || ['chip-slate', key];
  return `<span class="chip ${cls}">${esc(label || text)}</span>`;
}

export const card = (title, body, right = '') =>
  `<section class="card"><div class="card-h"><span>${title}</span>${right}</div><div class="card-b">${body}</div></section>`;

export const list = (items, empty = 'None identified') =>
  items && items.length ? `<ul class="clean-list">${items.map((i) => `<li>${i}</li>`).join('')}</ul>` : `<p class="text-sm text-slate-500 italic">${esc(empty)}</p>`;

export function setCaseBar(caseId, active) {
  const bar = document.getElementById('casebar');
  if (!caseId) { bar.className = 'hidden'; bar.innerHTML = ''; return; }
  const steps = [
    { k: 'context', l: '01 Context', link: '#' },
    { k: 'deliberation', l: '02 Agents', link: `#/case/${caseId}/deliberation` },
    { k: 'report', l: '03 Synthesis', link: `#/case/${caseId}/report` },
    { k: 'treatment', l: '04 Treatment', link: `#/case/${caseId}/treatment` },
    { k: 'verification', l: '05 Z3 Verify', link: `#/case/${caseId}/verification` },
    { k: 'review', l: '06 Clinician', link: '#' },
  ];
  let html = `<div class="stepper py-2 flex-wrap">`;
  steps.forEach((s, i) => {
    const isCurrent = active === s.k;
    const isDone = steps.findIndex(x => x.k === active) > i;
    const cls = isCurrent ? 'active' : (isDone ? 'done' : '');
    html += `<a href="${s.link}" class="step ${cls}">${s.l}</a>`;
    if (i < steps.length - 1) html += `<span class="step-sep">→</span>`;
  });
  html += `<a href="#/audit/case/${caseId}" class="ml-auto text-xs font-semibold text-teal2-600 hover:underline">Audit →</a></div>`;
  
  bar.className = 'bg-white border-b border-slate-200 px-6';
  bar.innerHTML = `<div class="max-w-[1400px] mx-auto flex items-center gap-4"><span class="text-[11px] font-mono text-slate-400 uppercase tracking-widest mr-2">Case ${esc(caseId)}</span>${html}</div>`;
}