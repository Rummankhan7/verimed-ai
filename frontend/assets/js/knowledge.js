import { api, card, chip, esc, toast, fmtDate } from './api.js';

const $ = (id) => document.getElementById(id);

export async function renderKnowledge(root) {
  root.innerHTML = `<div class="page-header flex justify-between items-end">
      <div><p class="lbl">Dynamic Evidence Base</p><h1 class="page-title">Knowledge <span class="grad">Center.</span></h1><p class="page-desc">Manage the approved clinical evidence used by the specialist agents.</p></div>
    </div>
    
    <div class="grid lg:grid-cols-3 gap-6 items-start">
      <!-- LEFT COLUMN: Stats & Ingestion -->
      <div class="space-y-6">
        <div id="k-stats" class="grid grid-cols-2 gap-3"></div>
        
        ${card('Add Knowledge', `
          <div class="space-y-4">
            <div>
              <label class="lbl text-slate-500 mb-1">Manual Upload (Text)</label>
              <input id="up-title" class="inp mb-2" placeholder="Document Title">
              <input id="up-source" class="inp mb-2" placeholder="Source (e.g. WHO Guideline)">
              <textarea id="up-text" class="inp" rows="3" placeholder="Paste abstract or guideline text here..."></textarea>
              <button id="btn-upload" class="btn btn-navy w-full mt-2">Upload to Review Queue</button>
            </div>
            
            <div class="pt-4 border-t border-slate-100">
              <label class="lbl text-emerald-600 mb-1">Search PubMed</label>
              <div class="flex gap-2">
                <input id="pubmed-q" class="inp" placeholder="e.g. SGLT2 inhibitors heart failure">
                <button id="btn-pubmed" class="btn btn-primary">Search</button>
              </div>
              <p class="text-[10px] text-slate-400 mt-2">Fetches latest abstracts directly into the Review Queue.</p>
            </div>
          </div>
        `)}
      </div>

      <!-- RIGHT COLUMN: Search & Review -->
      <div class="lg:col-span-2 space-y-6">
        ${card('Search Approved Knowledge (RAG)', `
          <div class="flex gap-2 mb-4">
            <input id="search-q" class="inp" placeholder="Search indexed clinical guidelines (e.g. 'metformin eGFR')">
            <button id="btn-search" class="btn btn-primary">Search</button>
          </div>
          <div id="search-results" class="space-y-3">
            <p class="text-sm text-slate-400 italic">Enter a query to retrieve semantic matches from LanceDB.</p>
          </div>
        `)}
        
        ${card('Review Queue', `<div id="review-list" class="space-y-4"><p class="text-sm text-slate-500">Loading...</p></div>`)}
      </div>
    </div>`;

  const loadStats = async () => {
    try {
      const s = await api.get('/api/knowledge/status');
      const tile = (n, l, c) => `<div class="rounded-xl border ${c} p-4"><div class="text-3xl font-extrabold font-head mb-1">${n}</div><div class="text-[10px] font-bold uppercase tracking-wider opacity-80 leading-tight">${l}</div></div>`;
      $('k-stats').innerHTML = [
        tile(s.approved_documents, 'Approved Docs', 'border-emerald-200 bg-emerald-50 text-emerald-900'),
        tile(s.indexed_chunks, 'Indexed Chunks', 'border-blue-200 bg-blue-50 text-blue-900'),
        tile(s.pending_documents, 'Pending Review', 'border-amber-200 bg-amber-50 text-amber-900'),
        tile(s.total_documents, 'Total Docs', 'border-slate-200 bg-slate-50 text-slate-800')
      ].join('');
    } catch (e) { toast('Failed to load stats', 'error'); }
  };

  const loadReview = async () => {
    try {
      const docs = await api.get('/api/knowledge/review-queue');
      if (!docs.length) {
        $('review-list').innerHTML = `<p class="text-sm text-slate-500 italic">Queue is empty.</p>`;
        return;
      }
      $('review-list').innerHTML = docs.map(d => `
        <div class="border border-slate-200 rounded-xl p-4 bg-slate-50">
          <div class="flex justify-between items-start mb-2">
            <div>
              <h4 class="font-bold text-navy">${esc(d.title)}</h4>
              <div class="text-xs text-slate-500">${esc(d.source)} ${d.publication_date ? '· ' + esc(d.publication_date) : ''}</div>
            </div>
            <div class="flex gap-2">
              <button class="btn btn-ghost !py-1 !px-3 text-xs text-red-600 border-red-200 hover:bg-red-50" onclick="rejectDoc('${d.document_id}')">Reject</button>
              <button class="btn btn-primary !py-1 !px-3 text-xs" onclick="approveDoc('${d.document_id}')">Approve & Index</button>
            </div>
          </div>
          <p class="text-xs text-slate-600 line-clamp-3 mt-2">${esc(d.text)}</p>
        </div>
      `).join('');
    } catch (e) { toast('Failed to load queue', 'error'); }
  };

  // Expose functions for inline onclick
  window.approveDoc = async (id) => {
    try {
      const btn = event.target; btn.disabled = true; btn.textContent = 'Indexing...';
      const res = await api.post(`/api/knowledge/${id}/approve`, { reviewer: 'Development Admin' });
      toast(`Approved & indexed ${res.chunks_indexed} chunks`, 'ok');
      loadStats(); loadReview();
    } catch (e) { toast(e.message, 'error'); }
  };
  window.rejectDoc = async (id) => {
    try {
      await api.post(`/api/knowledge/${id}/reject`, { reviewer: 'Development Admin', reason: 'Not clinically relevant' });
      toast('Document rejected', 'ok');
      loadStats(); loadReview();
    } catch (e) { toast(e.message, 'error'); }
  };

  $('btn-upload').onclick = async () => {
    const title = $('up-title').value.trim();
    const source = $('up-source').value.trim() || 'Manual Upload';
    const text = $('up-text').value.trim();
    if (!title || !text) return toast('Title and text are required', 'error');
    try {
      $('btn-upload').disabled = true; $('btn-upload').textContent = 'Uploading...';
      await api.post('/api/knowledge/upload', { title, source, text });
      $('up-title').value = ''; $('up-text').value = '';
      toast('Added to review queue', 'ok');
      loadStats(); loadReview();
    } catch (e) { toast(e.message, 'error'); }
    $('btn-upload').disabled = false; $('btn-upload').textContent = 'Upload to Review Queue';
  };

  $('btn-pubmed').onclick = async () => {
    const q = $('pubmed-q').value.trim();
    if (!q) return toast('Enter a search query', 'error');
    try {
      $('btn-pubmed').disabled = true; $('btn-pubmed').textContent = 'Searching...';
      const res = await api.post('/api/knowledge/external-search', { query: q });
      toast(`Fetched ${res.retrieved} articles from PubMed`, 'ok');
      $('pubmed-q').value = '';
      loadStats(); loadReview();
    } catch (e) { toast(e.message, 'error'); }
    $('btn-pubmed').disabled = false; $('btn-pubmed').textContent = 'Search';
  };

  $('btn-search').onclick = async () => {
    const q = $('search-q').value.trim();
    if (!q) return;
    try {
      $('btn-search').disabled = true; $('search-q').disabled = true;
      $('search-results').innerHTML = '<p class="text-sm text-slate-500 animate-pulse">Searching LanceDB...</p>';
      const res = await api.post('/api/knowledge/search', { query: q });
      if (!res.results.length) {
        $('search-results').innerHTML = '<p class="text-sm text-slate-500">No relevant chunks found in the approved knowledge base.</p>';
      } else {
        $('search-results').innerHTML = res.results.map((r, i) => `
          <div class="p-3 border border-slate-200 rounded-lg bg-white">
            <div class="flex justify-between items-start mb-1">
              <div class="font-bold text-sm text-navy">${esc(r.title)}</div>
              <span class="chip chip-teal">Match ${i+1}</span>
            </div>
            <div class="text-[10px] text-slate-500 mb-2 uppercase font-mono tracking-wider">Source: ${esc(r.source)}</div>
            <p class="text-xs text-slate-600 leading-relaxed">${esc(r.text)}</p>
          </div>
        `).join('');
      }
    } catch (e) { toast(e.message, 'error'); $('search-results').innerHTML = ''; }
    $('btn-search').disabled = false; $('search-q').disabled = false;
  };

  loadStats();
  loadReview();
}