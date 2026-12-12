(function () {
  const dataEl = document.getElementById('knowledge-data');
  if (!dataEl) return;
  const data = JSON.parse(dataEl.textContent || '{}');
  const ORG_ID = data.orgId;
  const state = {
    items: Array.isArray(data.items) ? data.items : [],
    categories: Array.isArray(data.categories) ? data.categories : [],
    metrics: data.metrics || {},
    category: 'All Knowledge',
    query: '',
    sort: 'updated',
    view: 'grid',
    docMatches: {},
    currentDoc: null,
    currentApproved: null,
    currentRecord: null,
    docEditing: false,
    uploadFile: null,
    replaceDocId: null,
  };

  function $(id) { return document.getElementById(id); }
  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function safeUrl(value) {
    try {
      const url = new URL(String(value || ''));
      return (url.protocol === 'http:' || url.protocol === 'https:') ? url.href : '';
    } catch (err) { return ''; }
  }
  function formatBytes(value) {
    let size = Number(value || 0);
    const units = ['B', 'KB', 'MB', 'GB'];
    let i = 0;
    while (size >= 1024 && i < units.length - 1) { size /= 1024; i += 1; }
    return (i === 0 ? Math.round(size) : size.toFixed(1)) + ' ' + units[i];
  }
  function formatDate(value) {
    if (!value) return 'No date';
    const d = new Date(String(value).replace(' ', 'T'));
    if (isNaN(d.getTime())) return String(value).slice(0, 10);
    return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  }
  function tagsOf(item) { return Array.isArray(item.tags) ? item.tags.filter(Boolean) : []; }
  function showToast(message, kind) {
    if (window.showToast) window.showToast(message, kind || 'success');
  }
  function syncBodyLock() {
    const open = document.querySelector('.ws-drawer.open, .ws-modal.open');
    document.body.classList.toggle('ws-drawer-open', !!open);
  }
  function openModal(el) { if (!el) return; el.classList.add('open'); el.setAttribute('aria-hidden', 'false'); syncBodyLock(); }
  function closeModal(el) { if (!el) return; el.classList.remove('open'); el.setAttribute('aria-hidden', 'true'); syncBodyLock(); }

  async function api(url, method, body) {
    const response = await fetch(url, {
      method: method || 'GET',
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error || ('HTTP ' + response.status));
    return payload;
  }

  function iconFor(item) {
    if (item.kind === 'document') {
      const type = (item.file_type || '').toLowerCase();
      const label = type ? type.toUpperCase().slice(0, 4) : 'DOC';
      return '<span class="knowledge-type-icon type-' + esc(type) + '">' + esc(label) + '</span>';
    }
    const icons = {
      profile: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
      context: '<rect x="3" y="4" width="18" height="17" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
      activity: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
      pillar: '<path d="M12 3v18M5 8h14M7 16h10"/>',
      watch: '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
      social: '<circle cx="6" cy="12" r="3"/><circle cx="18" cy="6" r="3"/><circle cx="18" cy="18" r="3"/><path d="M8.7 10.7 15.3 7M8.7 13.3l6.6 3.7"/>',
      approved: '<path d="M9 11l3 3 8-8"/><path d="M21 12a9 9 0 1 1-5.6-8.3"/>',
    };
    return '<span class="knowledge-type-icon kind-' + esc(item.kind) + '"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (icons[item.kind] || icons.context) + '</svg></span>';
  }

  function statusTone(status) {
    const value = String(status || '').toLowerCase();
    if (['done', 'active', 'verified', 'inspectable', 'complete', 'approved'].includes(value)) return 'level-green';
    if (['error', 'failed', 'blocked', 'incomplete'].includes(value)) return 'level-high';
    if (['pending', 'extracting', 'processing', 'paused', 'upcoming'].includes(value)) return 'level-medium';
    return 'level-muted';
  }

  function itemSearchText(item) {
    return [
      item.title, item.description, item.category, item.source, item.file_type,
      tagsOf(item).join(' '), item.text_preview || '',
    ].join(' ').toLowerCase();
  }

  function filteredItems() {
    const q = state.query.trim().toLowerCase();
    return state.items.filter((item) => {
      if (state.category !== 'All Knowledge' && item.category !== state.category) return false;
      if (!q) return true;
      if (itemSearchText(item).includes(q)) return true;
      return item.kind === 'document' && !!state.docMatches[item.record_id];
    }).sort((a, b) => {
      if (state.sort === 'name') return String(a.title).localeCompare(String(b.title));
      if (state.sort === 'created') return String(b.created_at || b.updated_at || '').localeCompare(String(a.created_at || a.updated_at || ''));
      if (state.sort === 'type') {
        const kindCompare = String(a.kind).localeCompare(String(b.kind));
        return kindCompare || String(a.title).localeCompare(String(b.title));
      }
      return String(b.updated_at || '').localeCompare(String(a.updated_at || ''));
    });
  }

  function cardMenu(item) {
    const safeId = esc(item.id);
    return '' +
      '<div class="knowledge-card-actions">' +
      '<button type="button" class="ws-btn ws-btn-ghost" data-knowledge-action="open" data-knowledge-id="' + safeId + '">Open</button>' +
      '<div class="knowledge-card-more">' +
      '<button type="button" class="ws-icon-btn" data-knowledge-menu="' + safeId + '" aria-label="More actions" aria-expanded="false"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/></svg></button>' +
      '<div class="knowledge-card-menu" data-knowledge-menu-panel="' + safeId + '" hidden>' +
      '<button type="button" data-knowledge-action="edit" data-knowledge-id="' + safeId + '">' + (item.kind === 'document' ? 'Edit metadata' : (item.kind === 'approved' ? 'View content' : 'Edit record')) + '</button>' +
      (item.kind === 'document' ? '<button type="button" data-knowledge-action="download" data-knowledge-id="' + safeId + '">Download</button>' : '') +
      (item.kind === 'document' ? '<button type="button" data-knowledge-action="replace" data-knowledge-id="' + safeId + '">Replace file</button>' : '') +
      (item.kind !== 'profile' ? '<button type="button" class="is-danger" data-knowledge-action="delete" data-knowledge-id="' + safeId + '">Delete</button>' : '') +
      '</div></div></div>';
  }

  function cardHtml(item) {
    const tags = tagsOf(item).slice(0, 3).map((tag) => '<span class="ws-chip">' + esc(tag) + '</span>').join('');
    const snippet = state.docMatches[item.record_id] && item.kind === 'document'
      ? state.docMatches[item.record_id]
      : item.description || item.text_preview || 'No description yet.';
    return '' +
      '<article class="knowledge-card" data-knowledge-item="' + esc(item.id) + '">' +
      '<div class="knowledge-card-head">' + iconFor(item) +
      '<div class="knowledge-card-title"><span class="knowledge-card-category">' + esc(item.category) + '</span><h3>' + esc(item.title) + '</h3></div>' +
      '<span class="ws-status ' + statusTone(item.status) + '">' + esc(String(item.status || 'active').replace(/_/g, ' ')) + '</span>' +
      '</div>' +
      '<p class="knowledge-card-description">' + esc(snippet) + '</p>' +
      '<div class="knowledge-card-tags">' + tags + '</div>' +
      '<div class="knowledge-card-meta"><span>' + esc(item.source || 'Knowledge record') + '</span><span>' + esc(formatDate(item.updated_at)) + '</span></div>' +
      cardMenu(item) +
      '</article>';
  }

  function listRowHtml(item) {
    const snippet = state.docMatches[item.record_id] && item.kind === 'document'
      ? state.docMatches[item.record_id]
      : item.description || item.text_preview || 'No description yet.';
    return '' +
      '<article class="knowledge-list-row" data-knowledge-item="' + esc(item.id) + '">' + iconFor(item) +
      '<div class="knowledge-list-copy"><div><span class="knowledge-card-category">' + esc(item.category) + '</span><h3>' + esc(item.title) + '</h3></div>' +
      '<p>' + esc(snippet) + '</p><div class="knowledge-list-meta"><span>' + esc(item.source || 'Knowledge record') + '</span><span>' + esc(formatDate(item.updated_at)) + '</span><span class="ws-status ' + statusTone(item.status) + '">' + esc(String(item.status || 'active').replace(/_/g, ' ')) + '</span></div></div>' +
      cardMenu(item) + '</article>';
  }

  function renderCategories() {
    const counts = { 'All Knowledge': state.items.length };
    state.items.forEach((item) => { counts[item.category] = (counts[item.category] || 0) + 1; });
    document.querySelectorAll('[data-category-count]').forEach((el) => {
      const name = el.dataset.categoryCount;
      el.textContent = counts[name] || 0;
    });
    const total = $('knowledge-category-total');
    if (total) total.textContent = state.items.length;
    const kpiDocs = $('knowledge-kpi-documents');
    if (kpiDocs) kpiDocs.textContent = state.items.filter((item) => item.kind === 'document').length;
    const kpiSources = $('knowledge-kpi-sources');
    if (kpiSources) kpiSources.textContent = state.items.filter((item) => item.kind !== 'document' && item.kind !== 'profile').length;
  }

  function render() {
    const items = filteredItems();
    const grid = $('knowledge-grid');
    const list = $('knowledge-list');
    const empty = $('knowledge-empty');
    if (grid) {
      grid.innerHTML = items.map(cardHtml).join('');
      grid.hidden = state.view !== 'grid' || !items.length;
    }
    if (list) {
      list.innerHTML = items.map(listRowHtml).join('');
      list.hidden = state.view !== 'list' || !items.length;
    }
    if (empty) empty.hidden = !!items.length;
    const result = $('knowledge-result-count');
    if (result) result.textContent = items.length + ' item' + (items.length === 1 ? '' : 's');
    const active = $('knowledge-active-category');
    if (active) active.textContent = state.category === 'All Knowledge' ? 'All knowledge' : state.category;
    const filters = $('knowledge-active-filters');
    if (filters) {
      const parts = [];
      if (state.category !== 'All Knowledge') parts.push('<span class="ws-chip">Category: ' + esc(state.category) + '</span>');
      if (state.query) parts.push('<span class="ws-chip">Search: ' + esc(state.query) + '</span>');
      filters.innerHTML = parts.join('');
      filters.hidden = !parts.length;
    }
    document.querySelectorAll('[data-knowledge-view]').forEach((button) => {
      button.classList.toggle('active', button.dataset.knowledgeView === state.view);
    });
    renderCategories();
  }

  function openItem(id, editMode) {
    const item = state.items.find((entry) => entry.id === id);
    if (!item) return;
    if (item.kind === 'document') openDocument(item, !!editMode);
    else if (item.kind === 'approved') openApproved(item);
    else openRecord(item.kind, item.record_id, !!editMode);
  }

  function approvedBodyHtml(item) {
    return '' +
      '<div class="knowledge-doc-meta">' +
      '<span class="knowledge-type-icon kind-approved"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 11l3 3 8-8"/><path d="M21 12a9 9 0 1 1-5.6-8.3"/></svg></span>' +
      '<div><strong>' + esc(item.title || 'Approved content') + '</strong><small>' + esc(item.platform || 'Completed content') + ' · ' + esc(formatDate(item.created_at)) + '</small></div>' +
      '<span class="ws-status level-green">approved</span></div>' +
      '<section class="knowledge-doc-section"><h3>Content</h3><pre class="knowledge-doc-text">' + esc(item.content || '') + '</pre></section>';
  }

  async function openApproved(item) {
    const drawer = $('knowledge-doc-drawer');
    if (!drawer) return;
    state.currentDoc = null;
    state.currentApproved = null;
    state.docEditing = false;
    const body = $('knowledge-doc-body');
    if (body) body.innerHTML = '<div class="ws-loading"><span class="ws-loading-dot"></span><span class="ws-loading-dot"></span><span class="ws-loading-dot"></span></div>';
    const title = $('knowledge-doc-title');
    if (title) title.textContent = item.title || 'Approved content';
    ['knowledge-doc-edit', 'knowledge-doc-reprocess', 'knowledge-doc-download'].forEach((id) => {
      const el = $(id);
      if (el) el.hidden = true;
    });
    const del = $('knowledge-doc-delete');
    if (del) { del.hidden = false; del.textContent = 'Delete'; }
    openModal(drawer);
    try {
      const payload = await api('/api/content-knowledge/' + item.record_id);
      state.currentApproved = payload.item;
      renderApprovedDrawer();
    } catch (error) {
      if (body) body.innerHTML = '<div class="knowledge-doc-processing"><span class="ws-status level-high">error</span><p>' + esc(error.message) + '</p></div>';
    }
  }

  function renderApprovedDrawer() {
    const item = state.currentApproved;
    if (!item) return;
    const title = $('knowledge-doc-title');
    if (title) title.textContent = item.title || 'Approved content';
    const body = $('knowledge-doc-body');
    if (body) body.innerHTML = approvedBodyHtml(item);
    ['knowledge-doc-edit', 'knowledge-doc-reprocess', 'knowledge-doc-download'].forEach((id) => {
      const el = $(id);
      if (el) el.hidden = true;
    });
  }

  /* ---------- Document drawer ---------- */
  function docBodyHtml(doc, editing) {
    const sourceUrl = safeUrl(doc.source_url);
    const status = doc.extraction_status || 'pending';
    if (editing) {
      return '' +
        '<div class="knowledge-form-grid">' +
        '<label class="ws-field knowledge-field-full"><span>Title</span><input type="text" id="knowledge-doc-title-input" value="' + esc(doc.title || '') + '"></label>' +
        '<label class="ws-field"><span>Category</span><select id="knowledge-doc-category-input">' + (data.documentCategories || []).map((category) => '<option value="' + esc(category) + '"' + (doc.category === category ? ' selected' : '') + '>' + esc(category) + '</option>').join('') + '</select></label>' +
        '<label class="ws-field"><span>Tags <small>comma separated</small></span><input type="text" id="knowledge-doc-tags-input" value="' + esc(doc.tags || '') + '"></label>' +
        '<label class="ws-field knowledge-field-full"><span>Description</span><textarea id="knowledge-doc-description-input" rows="3">' + esc(doc.description || '') + '</textarea></label>' +
        '<label class="ws-field"><span>Source name</span><input type="text" id="knowledge-doc-source-name-input" value="' + esc(doc.source_name || '') + '"></label>' +
        '<label class="ws-field"><span>Source URL</span><input type="url" id="knowledge-doc-source-url-input" value="' + esc(doc.source_url || '') + '"></label>' +
        '</div>' +
        '<p class="ws-form-error" id="knowledge-doc-form-error"></p>';
    }
    const text = doc.extracted_text || '';
    const preview = status === 'done'
      ? '<pre class="knowledge-doc-text">' + esc(text || 'No extracted text found.') + '</pre>'
      : '<div class="knowledge-doc-processing"><span class="ws-status ' + statusTone(status) + '">' + esc(status) + '</span><p>' + esc(doc.extraction_error || 'Text extraction has not completed yet.') + '</p></div>';
    return '' +
      '<div class="knowledge-doc-meta">' +
      '<span class="knowledge-type-icon type-' + esc((doc.file_type || '').toLowerCase()) + '">' + esc((doc.file_type || 'DOC').toUpperCase().slice(0, 4)) + '</span>' +
      '<div><strong>' + esc(doc.title || doc.original_filename || 'Document') + '</strong><small>' + esc(doc.file_type || 'file') + ' · ' + formatBytes(doc.file_size) + ' · ' + esc(doc.category || 'Custom Knowledge') + '</small></div>' +
      '<span class="ws-status ' + statusTone(status) + '">' + esc(status) + '</span></div>' +
      '<div class="knowledge-doc-facts">' +
      '<div><span>Created</span><strong>' + esc(formatDate(doc.created_at)) + '</strong></div>' +
      '<div><span>Updated</span><strong>' + esc(formatDate(doc.updated_at)) + '</strong></div>' +
      '<div><span>Source</span><strong>' + esc(doc.source_name || 'Uploaded document') + '</strong></div>' +
      '<div><span>File</span><strong>' + esc(doc.original_filename || doc.filename || '—') + '</strong></div>' +
      '</div>' +
      (doc.description ? '<section class="knowledge-doc-section"><h3>Description</h3><p>' + esc(doc.description) + '</p></section>' : '') +
      (String(doc.tags || '').trim() ? '<div class="knowledge-card-tags">' + String(doc.tags || '').split(',').map((tag) => tag.trim()).filter(Boolean).map((tag) => '<span class="ws-chip">' + esc(tag) + '</span>').join('') + '</div>' : '') +
      (sourceUrl ? '<section class="knowledge-doc-section"><h3>Source</h3><a class="ws-source-link" href="' + esc(sourceUrl) + '" target="_blank" rel="noopener noreferrer">' + esc(sourceUrl) + '</a></section>' : '') +
      '<section class="knowledge-doc-section"><div class="knowledge-doc-section-head"><h3>Extracted content</h3><span>' + text.length.toLocaleString() + ' characters</span></div>' + preview + '</section>';
  }

  async function openDocument(item, editMode) {
    const drawer = $('knowledge-doc-drawer');
    if (!drawer) return;
    state.docEditing = !!editMode;
    state.currentDoc = null;
    state.currentApproved = null;
    ['knowledge-doc-edit', 'knowledge-doc-reprocess', 'knowledge-doc-download'].forEach((id) => {
      const el = $(id);
      if (el) el.hidden = false;
    });
    const del = $('knowledge-doc-delete');
    if (del) { del.hidden = false; del.textContent = 'Delete'; }
    const body = $('knowledge-doc-body');
    if (body) body.innerHTML = '<div class="ws-loading"><span class="ws-loading-dot"></span><span class="ws-loading-dot"></span><span class="ws-loading-dot"></span></div>';
    openModal(drawer);
    try {
      const payload = await api('/api/documents/' + item.record_id);
      state.currentDoc = payload.document;
      renderDocumentDrawer();
    } catch (error) {
      if (body) body.innerHTML = '<div class="knowledge-doc-processing"><span class="ws-status level-high">error</span><p>' + esc(error.message) + '</p></div>';
    }
  }

  function renderDocumentDrawer() {
    const doc = state.currentDoc;
    if (!doc) return;
    const title = $('knowledge-doc-title');
    if (title) title.textContent = doc.title || doc.original_filename || 'Document';
    const body = $('knowledge-doc-body');
    if (body) body.innerHTML = docBodyHtml(doc, state.docEditing);
    const edit = $('knowledge-doc-edit');
    if (edit) edit.textContent = state.docEditing ? 'Save metadata' : 'Edit metadata';
    const download = $('knowledge-doc-download');
    if (download) {
      download.hidden = false;
      download.href = '/api/documents/' + doc.id + '/download';
      download.setAttribute('download', doc.original_filename || '');
    }
  }

  function closeDocumentDrawer() {
    closeModal($('knowledge-doc-drawer'));
    state.currentDoc = null;
    state.currentApproved = null;
    state.docEditing = false;
  }

  async function saveDocumentMetadata() {
    const doc = state.currentDoc;
    if (!doc) return;
    const error = $('knowledge-doc-form-error');
    const payload = {
      title: ($('knowledge-doc-title-input') || {}).value || '',
      category: ($('knowledge-doc-category-input') || {}).value || 'Custom Knowledge',
      tags: ($('knowledge-doc-tags-input') || {}).value || '',
      description: ($('knowledge-doc-description-input') || {}).value || '',
      source_name: ($('knowledge-doc-source-name-input') || {}).value || '',
      source_url: ($('knowledge-doc-source-url-input') || {}).value || '',
    };
    if (!String(payload.title).trim()) {
      if (error) error.textContent = 'A document title is required.';
      return;
    }
    if (error) error.textContent = '';
    const button = $('knowledge-doc-edit');
    if (button) { button.disabled = true; button.textContent = 'Saving…'; }
    try {
      const result = await api('/api/documents/' + doc.id, 'POST', payload);
      state.currentDoc = result.document || { ...doc, ...payload };
      updateDocumentItem(state.currentDoc);
      state.docEditing = false;
      renderDocumentDrawer();
      render();
      showToast('Document metadata saved');
    } catch (err) {
      if (error) error.textContent = err.message;
      if (button) { button.disabled = false; button.textContent = 'Save metadata'; }
    }
  }

  async function reprocessDocument() {
    const doc = state.currentDoc;
    if (!doc) return;
    try {
      await api('/api/documents/' + doc.id + '/process', 'POST');
      const payload = await api('/api/documents/' + doc.id);
      state.currentDoc = payload.document;
      updateDocumentItem(state.currentDoc);
      renderDocumentDrawer();
      render();
      showToast('Document reprocessed');
    } catch (error) { showToast(error.message, 'error'); }
  }

  async function deleteDocument() {
    if (state.currentApproved) {
      const item = state.currentApproved;
      if (!confirm('Delete this approved content from the knowledge base?')) return;
      try {
        await api('/api/content-knowledge/' + item.id, 'DELETE');
        state.items = state.items.filter((entry) => !(entry.kind === 'approved' && entry.record_id === item.id));
        closeDocumentDrawer();
        render();
        showToast('Approved content deleted');
      } catch (error) { showToast(error.message, 'error'); }
      return;
    }
    const doc = state.currentDoc;
    if (!doc) return;
    if (!confirm('Delete this document and its uploaded file?')) return;
    try {
      await api('/api/documents/' + doc.id, 'DELETE');
      state.items = state.items.filter((item) => !(item.kind === 'document' && item.record_id === doc.id));
      closeDocumentDrawer();
      render();
      showToast('Document deleted');
    } catch (error) { showToast(error.message, 'error'); }
  }

  function updateDocumentItem(doc) {
    const id = 'doc-' + doc.id;
    const existing = state.items.find((item) => item.id === id);
    const tags = String(doc.tags || '').split(',').map((tag) => tag.trim()).filter(Boolean);
    const updated = {
      id,
      kind: 'document',
      record_id: doc.id,
      title: doc.title || doc.original_filename || 'Document',
      description: doc.description || '',
      category: doc.category || 'Custom Knowledge',
      source: doc.source_name || 'Uploaded document',
      source_url: doc.source_url || '',
      status: doc.extraction_status || 'pending',
      tags,
      file_type: doc.file_type || '',
      file_size: doc.file_size || 0,
      created_at: doc.created_at || new Date().toISOString(),
      updated_at: doc.updated_at || new Date().toISOString(),
      text_preview: doc.text_preview || (doc.extracted_text || '').slice(0, 260),
    };
    if (existing) Object.assign(existing, updated);
    else state.items.unshift(updated);
  }

  /* ---------- Record drawer ---------- */
  function field(label, id, value, options) {
    const opts = options || {};
    const full = opts.full ? ' knowledge-field-full' : '';
    const hint = opts.hint ? '<small>' + esc(opts.hint) + '</small>' : '';
    if (opts.type === 'textarea') {
      return '<label class="ws-field' + full + '"><span>' + esc(label) + ' ' + hint + '</span><textarea id="' + id + '" rows="' + (opts.rows || 3) + '">' + esc(value || '') + '</textarea></label>';
    }
    if (opts.type === 'select') {
      return '<label class="ws-field' + full + '"><span>' + esc(label) + ' ' + hint + '</span><select id="' + id + '">' + (opts.options || []).map((option) => {
        const entry = Array.isArray(option) ? { value: option[0], label: option[1] } : option;
        return '<option value="' + esc(entry.value) + '"' + (String(value || '') === String(entry.value) ? ' selected' : '') + '>' + esc(entry.label) + '</option>';
      }).join('') + '</select></label>';
    }
    return '<label class="ws-field' + full + '"><span>' + esc(label) + ' ' + hint + '</span><input type="' + (opts.type || 'text') + '" id="' + id + '" value="' + esc(value || '') + '" placeholder="' + esc(opts.placeholder || '') + '"></label>';
  }

  function recordDefinitions(kind, record) {
    const r = record || {};
    if (kind === 'profile') {
      const p = data.profile || r || {};
      return {
        title: 'Organization profile',
        type: 'Organization profile',
        fields: [
          field('Company name', 'kr-company-name', p.company_name || data.organizationName, { hint: 'required' }),
          field('Industry', 'kr-industry', p.industry),
          field('Sub-industry', 'kr-sub-industry', p.sub_industry),
          field('Website', 'kr-website', p.website, { type: 'url' }),
          field('Country', 'kr-country', p.country),
          field('City', 'kr-city', p.city),
          field('Operating region', 'kr-operating-region', p.operating_region),
          field('Contact email', 'kr-contact-email', p.contact_email, { type: 'email' }),
          field('Contact phone', 'kr-contact-phone', p.contact_phone),
          field('Company description', 'kr-company-description', p.company_description, { type: 'textarea', full: true, rows: 4 }),
          field('Products', 'kr-products', p.products, { type: 'textarea' }),
          field('Services', 'kr-services', p.services, { type: 'textarea' }),
          field('Target audience', 'kr-target-audience', p.target_audience, { type: 'textarea' }),
          field('Customer demographics', 'kr-customer-demographics', p.customer_demographics, { type: 'textarea' }),
          field('Unique selling points', 'kr-unique-selling-points', p.unique_selling_points, { type: 'textarea' }),
          field('Brand positioning', 'kr-brand-positioning', p.brand_positioning, { type: 'textarea' }),
          field('Brand voice', 'kr-brand-voice', p.brand_voice, { type: 'textarea' }),
          field('Writing style', 'kr-communication-style', p.communication_style, { type: 'textarea' }),
          field('Preferred terminology', 'kr-preferred-terminology', p.preferred_terminology, { type: 'textarea' }),
          field('Brand guidelines', 'kr-brand-guidelines', p.brand_guidelines, { type: 'textarea', full: true }),
          field('Competitors', 'kr-competitors', p.competitors, { type: 'textarea' }),
          field('Industry keywords', 'kr-industry-keywords', p.industry_keywords, { type: 'textarea' }),
          field('Keywords to avoid', 'kr-keywords-to-avoid', p.keywords_to_avoid, { type: 'textarea' }),
          field('Preferred language', 'kr-preferred-language', p.preferred_language),
          field('Notes', 'kr-notes', p.notes, { type: 'textarea', full: true }),
        ],
        payload: () => ({
          company_name: ($('kr-company-name') || {}).value || '',
          industry: ($('kr-industry') || {}).value || '',
          sub_industry: ($('kr-sub-industry') || {}).value || '',
          website: ($('kr-website') || {}).value || '',
          country: ($('kr-country') || {}).value || '',
          city: ($('kr-city') || {}).value || '',
          operating_region: ($('kr-operating-region') || {}).value || '',
          contact_email: ($('kr-contact-email') || {}).value || '',
          contact_phone: ($('kr-contact-phone') || {}).value || '',
          company_description: ($('kr-company-description') || {}).value || '',
          products: ($('kr-products') || {}).value || '',
          services: ($('kr-services') || {}).value || '',
          target_audience: ($('kr-target-audience') || {}).value || '',
          customer_demographics: ($('kr-customer-demographics') || {}).value || '',
          unique_selling_points: ($('kr-unique-selling-points') || {}).value || '',
          brand_positioning: ($('kr-brand-positioning') || {}).value || '',
          brand_voice: ($('kr-brand-voice') || {}).value || '',
          communication_style: ($('kr-communication-style') || {}).value || '',
          preferred_terminology: ($('kr-preferred-terminology') || {}).value || '',
          brand_guidelines: ($('kr-brand-guidelines') || {}).value || '',
          competitors: ($('kr-competitors') || {}).value || '',
          industry_keywords: ($('kr-industry-keywords') || {}).value || '',
          keywords_to_avoid: ($('kr-keywords-to-avoid') || {}).value || '',
          preferred_language: ($('kr-preferred-language') || {}).value || '',
          notes: ($('kr-notes') || {}).value || '',
        }),
      };
    }
    if (kind === 'context') {
      return {
        title: r.id ? 'Edit context' : 'Add context',
        type: 'Market research',
        fields: [
          field('Title', 'kr-context-title', r.title, { hint: 'required', full: true }),
          field('Category', 'kr-context-category', r.category),
          field('Start date', 'kr-context-start', r.start_date, { type: 'date' }),
          field('End date', 'kr-context-end', r.end_date, { type: 'date' }),
          field('Status', 'kr-context-status', r.status || 'active', { type: 'select', options: [['active','Active'],['planned','Planned'],['completed','Completed'],['archived','Archived']] }),
          field('Priority', 'kr-context-priority', r.priority || 'medium', { type: 'select', options: [['low','Low'],['medium','Medium'],['high','High']] }),
          field('Source', 'kr-context-source', r.source),
          field('Description', 'kr-context-description', r.description, { type: 'textarea', full: true }),
          field('Notes', 'kr-context-notes', r.notes, { type: 'textarea', full: true }),
        ],
        payload: () => ({
          title: ($('kr-context-title') || {}).value || '',
          category: ($('kr-context-category') || {}).value || '',
          start_date: ($('kr-context-start') || {}).value || '',
          end_date: ($('kr-context-end') || {}).value || '',
          status: ($('kr-context-status') || {}).value || 'active',
          priority: ($('kr-context-priority') || {}).value || 'medium',
          source: ($('kr-context-source') || {}).value || '',
          description: ($('kr-context-description') || {}).value || '',
          notes: ($('kr-context-notes') || {}).value || '',
        }),
      };
    }
    if (kind === 'activity') {
      return {
        title: r.id ? 'Edit activity' : 'Add activity',
        type: 'Company activity',
        fields: [
          field('Title', 'kr-activity-title', r.title, { hint: 'required', full: true }),
          field('Activity type', 'kr-activity-type', r.activity_type),
          field('Start date', 'kr-activity-start', r.start_date, { type: 'date' }),
          field('End date', 'kr-activity-end', r.end_date, { type: 'date' }),
          field('Priority', 'kr-activity-priority', r.priority || 'medium', { type: 'select', options: [['low','Low'],['medium','Medium'],['high','High']] }),
          field('Status', 'kr-activity-status', r.status || 'upcoming', { type: 'select', options: [['upcoming','Upcoming'],['active','Active'],['completed','Completed'],['cancelled','Cancelled']] }),
          field('Source', 'kr-activity-source', r.source),
          field('Verification', 'kr-activity-verification', r.verification_status || 'unverified', { type: 'select', options: [['unverified','Unverified'],['verified','Verified']] }),
          field('Content relevance', 'kr-activity-relevance', r.content_relevance),
          field('Description', 'kr-activity-description', r.description, { type: 'textarea', full: true }),
          field('Shareable publicly', 'kr-activity-shareable', r.shareable ? '1' : '', { type: 'select', options: [['','No'],['1','Yes']] }),
          field('Requires approval', 'kr-activity-approval', r.requires_approval ? '1' : '', { type: 'select', options: [['','No'],['1','Yes']] }),
        ],
        payload: () => ({
          title: ($('kr-activity-title') || {}).value || '',
          activity_type: ($('kr-activity-type') || {}).value || '',
          start_date: ($('kr-activity-start') || {}).value || '',
          end_date: ($('kr-activity-end') || {}).value || '',
          priority: ($('kr-activity-priority') || {}).value || 'medium',
          status: ($('kr-activity-status') || {}).value || 'upcoming',
          source: ($('kr-activity-source') || {}).value || '',
          verification_status: ($('kr-activity-verification') || {}).value || 'unverified',
          content_relevance: ($('kr-activity-relevance') || {}).value || '',
          description: ($('kr-activity-description') || {}).value || '',
          shareable: ($('kr-activity-shareable') || {}).value === '1',
          requires_approval: ($('kr-activity-approval') || {}).value === '1',
        }),
      };
    }
    if (kind === 'pillar') {
      return {
        title: r.id ? 'Edit content pillar' : 'Add content pillar',
        type: 'Content strategy',
        fields: [
          field('Name', 'kr-pillar-name', r.name, { hint: 'required', full: true }),
          field('Type', 'kr-pillar-type', r.pillar_type || 'primary', { type: 'select', options: [['primary','Primary'],['secondary','Secondary']] }),
          field('Sort order', 'kr-pillar-sort', r.sort_order == null ? 0 : r.sort_order, { type: 'number' }),
          field('Active', 'kr-pillar-active', r.active === 0 ? '0' : '1', { type: 'select', options: [['1','Active'],['0','Paused']] }),
          field('Description', 'kr-pillar-description', r.description, { type: 'textarea', full: true }),
        ],
        payload: () => ({
          name: ($('kr-pillar-name') || {}).value || '',
          pillar_type: ($('kr-pillar-type') || {}).value || 'primary',
          sort_order: parseInt(($('kr-pillar-sort') || {}).value || '0', 10),
          active: ($('kr-pillar-active') || {}).value === '1',
          description: ($('kr-pillar-description') || {}).value || '',
        }),
      };
    }
    if (kind === 'watch') {
      return {
        title: r.id ? 'Edit watch topic' : 'Add watch topic',
        type: 'Intelligence watch topic',
        fields: [
          field('Topic', 'kr-watch-topic', r.topic, { hint: 'required', full: true }),
          field('Category', 'kr-watch-category', r.category),
          field('Keywords', 'kr-watch-keywords', r.keywords, { hint: 'comma separated' }),
          field('Excluded keywords', 'kr-watch-excluded', r.excluded_keywords),
          field('Geographic scope', 'kr-watch-geo', r.geographic_scope || 'global'),
          field('Priority', 'kr-watch-priority', r.priority || 'medium', { type: 'select', options: [['low','Low'],['medium','Medium'],['high','High']] }),
          field('Active', 'kr-watch-active', r.active === 0 ? '0' : '1', { type: 'select', options: [['1','Active'],['0','Paused']] }),
        ],
        payload: () => ({
          topic: ($('kr-watch-topic') || {}).value || '',
          category: ($('kr-watch-category') || {}).value || '',
          keywords: ($('kr-watch-keywords') || {}).value || '',
          excluded_keywords: ($('kr-watch-excluded') || {}).value || '',
          geographic_scope: ($('kr-watch-geo') || {}).value || 'global',
          priority: ($('kr-watch-priority') || {}).value || 'medium',
          active: ($('kr-watch-active') || {}).value === '1',
        }),
      };
    }
    return {
      title: r.id ? 'Edit social source' : 'Add social source',
      type: 'Social source',
      fields: [
        field('Platform', 'kr-social-platform', r.platform, { hint: 'required' }),
        field('Profile URL', 'kr-social-url', r.url, { hint: 'required', type: 'url', full: true }),
      ],
      payload: () => ({
        platform: ($('kr-social-platform') || {}).value || '',
        url: ($('kr-social-url') || {}).value || '',
      }),
    };
  }

  function recordFromState(kind, id) {
    if (kind === 'profile') return data.profile || {};
    const records = data.records || {};
    if (kind === 'context') return (records.context || []).find((row) => Number(row.id) === Number(id)) || {};
    if (kind === 'activity') return (records.activities || []).find((row) => Number(row.id) === Number(id)) || {};
    if (kind === 'pillar') return (records.pillars || []).find((row) => Number(row.id) === Number(id)) || {};
    if (kind === 'watch') return (records.watch || []).find((row) => Number(row.id) === Number(id)) || {};
    if (kind === 'social') return (records.social || []).find((row) => Number(row.id) === Number(id)) || {};
    return {};
  }

  function openRecord(kind, recordId, editMode) {
    const record = recordId ? recordFromState(kind, recordId) : {};
    state.currentRecord = { kind, id: recordId || null, editMode: !!editMode };
    const definition = recordDefinitions(kind, record);
    const title = $('knowledge-record-title');
    const type = $('knowledge-record-type');
    const form = $('knowledge-record-form');
    if (title) title.textContent = definition.title;
    if (type) type.textContent = definition.type;
    if (form) form.innerHTML = '<div class="knowledge-form-grid record-form-grid">' + definition.fields.join('') + '</div>';
    const error = $('knowledge-record-error');
    if (error) error.textContent = '';
    openModal($('knowledge-record-drawer'));
  }

  function closeRecord() {
    closeModal($('knowledge-record-drawer'));
    state.currentRecord = null;
  }

  async function saveRecord() {
    const current = state.currentRecord;
    if (!current) return;
    const definition = recordDefinitions(current.kind, current.id ? recordFromState(current.kind, current.id) : {});
    const payload = definition.payload();
    const error = $('knowledge-record-error');
    if (current.kind === 'profile' && !String(payload.company_name || '').trim()) {
      if (error) error.textContent = 'Company name is required.';
      return;
    }
    if (current.kind === 'context' && !String(payload.title || '').trim()) {
      if (error) error.textContent = 'Title is required.';
      return;
    }
    if (current.kind === 'activity' && !String(payload.title || '').trim()) {
      if (error) error.textContent = 'Title is required.';
      return;
    }
    if (current.kind === 'pillar' && !String(payload.name || '').trim()) {
      if (error) error.textContent = 'Name is required.';
      return;
    }
    if (current.kind === 'watch' && !String(payload.topic || '').trim()) {
      if (error) error.textContent = 'Topic is required.';
      return;
    }
    if (current.kind === 'social' && (!String(payload.platform || '').trim() || !String(payload.url || '').trim())) {
      if (error) error.textContent = 'Platform and URL are required.';
      return;
    }
    if (error) error.textContent = '';
    const button = $('knowledge-record-save');
    if (button) { button.disabled = true; button.textContent = 'Saving…'; }
    try {
      if (current.kind === 'profile') {
        await api('/api/orgs/' + ORG_ID + '/profile', 'POST', payload);
      } else if (current.kind === 'context') {
        await api(current.id ? '/api/context/' + current.id : '/api/orgs/' + ORG_ID + '/context', current.id ? 'PUT' : 'POST', payload);
      } else if (current.kind === 'activity') {
        await api(current.id ? '/api/activities/' + current.id : '/api/orgs/' + ORG_ID + '/activities', current.id ? 'PUT' : 'POST', payload);
      } else if (current.kind === 'pillar') {
        await api(current.id ? '/api/pillars/' + current.id : '/api/orgs/' + ORG_ID + '/pillars', current.id ? 'PUT' : 'POST', payload);
      } else if (current.kind === 'watch') {
        await api(current.id ? '/api/watch-topics/' + current.id : '/api/orgs/' + ORG_ID + '/watch-topics', current.id ? 'PUT' : 'POST', payload);
      } else {
        await api(current.id ? '/api/social-profiles/' + current.id : '/api/orgs/' + ORG_ID + '/social-profiles', current.id ? 'PUT' : 'POST', payload);
      }
      closeRecord();
      showToast('Knowledge record saved');
      setTimeout(() => window.location.reload(), 450);
    } catch (err) {
      if (error) error.textContent = err.message;
      if (button) { button.disabled = false; button.textContent = 'Save record'; }
    }
  }

  async function deleteItem(id) {
    const item = state.items.find((entry) => entry.id === id);
    if (!item || item.kind === 'profile') return;
    if (!confirm('Delete “' + item.title + '”?')) return;
    const endpoints = {
      document: '/api/documents/',
      context: '/api/context/',
      activity: '/api/activities/',
      pillar: '/api/pillars/',
      watch: '/api/watch-topics/',
      social: '/api/social-profiles/',
      approved: '/api/content-knowledge/',
    };
    try {
      await api(endpoints[item.kind] + item.record_id, 'DELETE');
      state.items = state.items.filter((entry) => entry.id !== id);
      render();
      showToast('Knowledge item deleted');
      if (item.kind !== 'document') setTimeout(() => window.location.reload(), 450);
    } catch (error) { showToast(error.message, 'error'); }
  }

  /* ---------- Upload ---------- */
  function openUpload() {
    const form = $('knowledge-upload-form');
    if (form) form.reset();
    state.uploadFile = null;
    const name = $('knowledge-file-name');
    if (name) name.textContent = 'No file selected';
    const progress = $('knowledge-upload-progress');
    if (progress) progress.hidden = true;
    const error = $('knowledge-upload-error');
    if (error) error.textContent = '';
    setUploadBusy(false);
    openModal($('knowledge-upload-drawer'));
  }

  function setUploadBusy(busy) {
    const button = $('knowledge-upload-submit');
    if (button) { button.disabled = busy; button.textContent = busy ? 'Uploading…' : 'Upload and process'; }
  }

  function selectUploadFile(file) {
    state.uploadFile = file || null;
    const name = $('knowledge-file-name');
    if (name) name.textContent = file ? file.name + ' · ' + formatBytes(file.size) : 'No file selected';
  }

  function submitUpload() {
    const error = $('knowledge-upload-error');
    if (!state.uploadFile) {
      if (error) error.textContent = 'Choose a document to upload.';
      return;
    }
    if (state.uploadFile.size > 16 * 1024 * 1024) {
      if (error) error.textContent = 'This file exceeds the 16 MB upload limit.';
      return;
    }
    if (error) error.textContent = '';
    const fd = new FormData();
    fd.append('file', state.uploadFile);
    fd.append('title', ($('knowledge-upload-title') || {}).value || '');
    fd.append('category', ($('knowledge-upload-category') || {}).value || 'Custom Knowledge');
    fd.append('description', ($('knowledge-upload-description') || {}).value || '');
    fd.append('tags', ($('knowledge-upload-tags') || {}).value || '');
    fd.append('source_name', ($('knowledge-upload-source-name') || {}).value || '');
    fd.append('source_url', ($('knowledge-upload-source-url') || {}).value || '');
    setUploadBusy(true);
    const progress = $('knowledge-upload-progress');
    if (progress) progress.hidden = false;
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/orgs/' + ORG_ID + '/documents');
    xhr.upload.onprogress = (event) => {
      if (!event.lengthComputable) return;
      const pct = Math.round((event.loaded / event.total) * 100);
      const bar = $('knowledge-upload-bar');
      const percent = $('knowledge-upload-percent');
      const status = $('knowledge-upload-state');
      if (bar) bar.style.width = pct + '%';
      if (percent) percent.textContent = pct + '%';
      if (status) status.textContent = pct >= 100 ? 'Processing text…' : 'Uploading…';
    };
    xhr.onload = () => {
      let payload = {};
      try { payload = JSON.parse(xhr.responseText || '{}'); } catch (err) {}
      if (xhr.status < 200 || xhr.status >= 300) {
        if (error) error.textContent = payload.error || ('Upload failed (HTTP ' + xhr.status + ')');
        setUploadBusy(false);
        return;
      }
      if (payload.document) {
        updateDocumentItem(payload.document);
        render();
      }
      closeModal($('knowledge-upload-drawer'));
      if (payload.error) showToast('Document uploaded, but extraction failed: ' + payload.error, 'error');
      else showToast('Document uploaded and processed');
    };
    xhr.onerror = () => {
      if (error) error.textContent = 'Upload failed — server unreachable.';
      setUploadBusy(false);
    };
    xhr.send(fd);
  }

  async function replaceDocument(file) {
    const id = state.replaceDocId;
    state.replaceDocId = null;
    if (!file || !id) return;
    const fd = new FormData();
    fd.append('file', file);
    showToast('Replacing document…');
    try {
      const response = await fetch('/api/documents/' + id + '/replace', { method: 'POST', body: fd });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.error || 'Replace failed');
      if (payload.document) updateDocumentItem(payload.document);
      if (state.currentDoc && Number(state.currentDoc.id) === Number(id)) {
        const refreshed = await api('/api/documents/' + id);
        state.currentDoc = refreshed.document;
        state.docEditing = false;
        renderDocumentDrawer();
      }
      render();
      if (payload.error) showToast('File replaced, but extraction failed: ' + payload.error, 'error');
      else showToast('Document replaced and processed');
    } catch (error) { showToast(error.message, 'error'); }
  }

  /* ---------- Search ---------- */
  let searchTimer = null;
  async function runDocumentSearch() {
    const q = state.query.trim();
    state.docMatches = {};
    if (q.length < 2) { render(); return; }
    try {
      const response = await fetch('/api/orgs/' + ORG_ID + '/documents/search?q=' + encodeURIComponent(q));
      const payload = await response.json().catch(() => ({}));
      if (response.ok) {
        (payload.documents || []).forEach((doc) => {
          state.docMatches[doc.id] = doc.match_snippet || doc.description || 'Matched extracted document text.';
        });
      }
    } catch (err) {}
    render();
  }

  /* ---------- Events ---------- */
  function bind() {
    const search = $('knowledge-search');
    if (search) {
      search.addEventListener('input', () => {
        state.query = search.value;
        render();
        clearTimeout(searchTimer);
        searchTimer = setTimeout(runDocumentSearch, 260);
      });
    }
    document.querySelectorAll('[data-category]').forEach((button) => {
      button.addEventListener('click', () => {
        state.category = button.dataset.category || 'All Knowledge';
        document.querySelectorAll('.knowledge-category').forEach((entry) => entry.classList.toggle('active', entry === button));
        render();
      });
    });
    const sort = $('knowledge-sort');
    if (sort) sort.addEventListener('change', () => { state.sort = sort.value; render(); });
    document.querySelectorAll('[data-knowledge-view]').forEach((button) => {
      button.addEventListener('click', () => { state.view = button.dataset.knowledgeView || 'grid'; render(); });
    });
    const add = $('knowledge-add');
    if (add) add.addEventListener('click', () => openModal($('knowledge-add-modal')));
    const emptyAdd = $('knowledge-empty-add');
    if (emptyAdd) emptyAdd.addEventListener('click', () => openModal($('knowledge-add-modal')));
    const upload = $('knowledge-upload');
    if (upload) upload.addEventListener('click', openUpload);
    const addSource = $('knowledge-add-source');
    if (addSource) addSource.addEventListener('click', () => openRecord('social', null, true));
    const sideAddSource = $('knowledge-side-add-source');
    if (sideAddSource) sideAddSource.addEventListener('click', () => openRecord('social', null, true));
    document.querySelectorAll('[data-knowledge-modal-close]').forEach((el) => el.addEventListener('click', () => closeModal($('knowledge-add-modal'))));
    document.querySelectorAll('[data-knowledge-upload-close]').forEach((el) => el.addEventListener('click', () => closeModal($('knowledge-upload-drawer'))));
    document.querySelectorAll('[data-knowledge-doc-close]').forEach((el) => el.addEventListener('click', closeDocumentDrawer));
    document.querySelectorAll('[data-knowledge-record-close]').forEach((el) => el.addEventListener('click', closeRecord));
    document.querySelectorAll('[data-knowledge-add-kind]').forEach((button) => {
      button.addEventListener('click', () => {
        const kind = button.dataset.knowledgeAddKind;
        closeModal($('knowledge-add-modal'));
        if (kind === 'document') openUpload();
        else openRecord(kind, null, true);
      });
    });
    document.querySelectorAll('[data-knowledge-open-kind]').forEach((button) => {
      button.addEventListener('click', () => openRecord(button.dataset.knowledgeOpenKind, button.dataset.knowledgeOpenRecord || null, true));
    });
    const file = $('knowledge-file');
    if (file) file.addEventListener('change', () => selectUploadFile(file.files && file.files[0]));
    const dropzone = $('knowledge-dropzone');
    if (dropzone) {
      ['dragenter', 'dragover'].forEach((eventName) => dropzone.addEventListener(eventName, (event) => {
        event.preventDefault();
        dropzone.classList.add('is-dragging');
      }));
      ['dragleave', 'drop'].forEach((eventName) => dropzone.addEventListener(eventName, (event) => {
        event.preventDefault();
        dropzone.classList.remove('is-dragging');
      }));
      dropzone.addEventListener('drop', (event) => {
        const dropped = event.dataTransfer && event.dataTransfer.files ? event.dataTransfer.files[0] : null;
        if (dropped) selectUploadFile(dropped);
      });
    }
    const submit = $('knowledge-upload-submit');
    if (submit) submit.addEventListener('click', submitUpload);
    const docEdit = $('knowledge-doc-edit');
    if (docEdit) docEdit.addEventListener('click', () => {
      if (state.docEditing) saveDocumentMetadata();
      else { state.docEditing = true; renderDocumentDrawer(); }
    });
    const docReprocess = $('knowledge-doc-reprocess');
    if (docReprocess) docReprocess.addEventListener('click', reprocessDocument);
    const docDelete = $('knowledge-doc-delete');
    if (docDelete) docDelete.addEventListener('click', deleteDocument);
    const replaceInput = $('knowledge-replace-file');
    if (replaceInput) replaceInput.addEventListener('change', () => replaceDocument(replaceInput.files && replaceInput.files[0]));
    const recordSave = $('knowledge-record-save');
    if (recordSave) recordSave.addEventListener('click', saveRecord);
    const grid = $('knowledge-grid');
    const list = $('knowledge-list');
    [grid, list].forEach((host) => {
      if (!host) return;
      host.addEventListener('click', (event) => {
        const menuButton = event.target.closest('[data-knowledge-menu]');
        if (menuButton) {
          const id = menuButton.dataset.knowledgeMenu;
          const panel = host.querySelector('[data-knowledge-menu-panel="' + id + '"]');
          const willOpen = panel && panel.hidden;
          host.querySelectorAll('[data-knowledge-menu-panel]').forEach((entry) => { entry.hidden = true; });
          if (panel) panel.hidden = !willOpen;
          menuButton.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
          event.stopPropagation();
          return;
        }
        const action = event.target.closest('[data-knowledge-action]');
        if (action) {
          const id = action.dataset.knowledgeId;
          const type = action.dataset.knowledgeAction;
          const item = state.items.find((entry) => entry.id === id);
          if (!item) return;
          if (type === 'open') openItem(id, false);
          else if (type === 'edit') openItem(id, true);
          else if (type === 'delete') deleteItem(id);
          else if (type === 'download') window.location.href = '/api/documents/' + item.record_id + '/download';
          else if (type === 'replace') { state.replaceDocId = item.record_id; replaceInput && replaceInput.click(); }
          event.stopPropagation();
          return;
        }
        const card = event.target.closest('[data-knowledge-item]');
        if (card) openItem(card.dataset.knowledgeItem, false);
      });
    });
    document.querySelectorAll('[data-knowledge-recent]').forEach((button) => {
      button.addEventListener('click', () => openItem(button.dataset.knowledgeRecent, false));
    });
    document.addEventListener('click', (event) => {
      if (!event.target.closest('.knowledge-card-more')) {
        document.querySelectorAll('[data-knowledge-menu-panel]').forEach((entry) => { entry.hidden = true; });
      }
    });
    document.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape') return;
      if ($('knowledge-add-modal').classList.contains('open')) closeModal($('knowledge-add-modal'));
      else if ($('knowledge-upload-drawer').classList.contains('open')) closeModal($('knowledge-upload-drawer'));
      else if ($('knowledge-doc-drawer').classList.contains('open')) closeDocumentDrawer();
      else if ($('knowledge-record-drawer').classList.contains('open')) closeRecord();
    });
  }

  bind();
  render();

  const params = new URLSearchParams(window.location.search);
  const requestedCategory = params.get('category');
  if (requestedCategory) {
    const nav = document.querySelector('[data-category="' + CSS.escape(requestedCategory) + '"]');
    if (nav) {
      state.category = requestedCategory;
      document.querySelectorAll('.knowledge-category').forEach((entry) => entry.classList.toggle('active', entry === nav));
      render();
    }
  }
})();
