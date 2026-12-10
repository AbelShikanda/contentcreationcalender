let currentTaskId = null;
let pendingDeleteId = null;
let generatedResult = null;
let dayTaskTimes = [];
let dayTaskTimesDate = null;
let draggedTaskId = null;
let currentTask = null;
let currentRevisions = [];
let initialSnapshot = '';
let drawerTrigger = null;
let drawerCloseTimer = null;
const todayIso = (function () {
  const now = new Date();
  return now.getFullYear() + '-' + String(now.getMonth() + 1).padStart(2, '0') + '-' + String(now.getDate()).padStart(2, '0');
})();

const EDITABLE_FIELDS = [
  'drawer-title-input', 'drawer-platform-select', 'drawer-date-input', 'drawer-time',
  'drawer-status-select', 'drawer-content', 'drawer-link', 'drawer-notes',
  'revision-description', 'revision-description-sidebar'
];

function $(id) { return document.getElementById(id); }
function fieldValue(id) { const el = $(id); return el ? el.value : ''; }
function openNativePicker(id) {
  const input = $(id);
  if (!input || input.disabled) return;
  input.focus({ preventScroll: true });
  if (typeof input.showPicker === 'function') {
    try { input.showPicker(); return; } catch (err) {}
  }
  input.click();
}
function parseJson(value, fallback) {
  try { return JSON.parse(value || ''); } catch (err) { return fallback; }
}
function escapeText(value) { return value == null ? '' : String(value); }

function formatIsoDate(iso, withYear) {
  if (!iso) return '—';
  const d = new Date(iso + 'T12:00:00');
  if (isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, withYear
    ? { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' }
    : { weekday: 'short', month: 'short', day: 'numeric' });
}

function prettyTimestamp(ts) {
  if (!ts) return '—';
  const d = new Date(String(ts).replace(' ', 'T'));
  if (isNaN(d.getTime())) return ts;
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

function isEditorReadOnly() {
  return !!(currentTask && currentTask.task_date && currentTask.task_date < todayIso);
}

function safeHttpUrl(value) {
  try {
    const url = new URL(value);
    return (url.protocol === 'http:' || url.protocol === 'https:') ? url.href : '';
  } catch (err) {
    return '';
  }
}

function selectedPlatform() {
  const sel = $('drawer-platform-select');
  if (!sel || sel.selectedIndex < 0) return null;
  return sel.options[sel.selectedIndex] || null;
}

function selectedPlatformName() {
  const opt = selectedPlatform();
  if (!opt) return '';
  return (opt.textContent || '').split(' — ')[0];
}

function setStatus(status) {
  const clean = ['pending', 'done', 'skip'].includes(status) ? status : 'pending';
  const badge = $('drawer-status');
  if (badge) {
    badge.textContent = clean;
    badge.className = 'badge status-' + clean;
  }
  const select = $('drawer-status-select');
  if (select) select.value = clean;
  updateReadiness();
}

function setTier(tier) {
  const raw = tier || '';
  const key = String(raw).toLowerCase().replace('tier', '').trim().replace(/\s+/g, '-') || '3';
  ['drawer-tier', 'drawer-tier-prop'].forEach(function (id) {
    const el = $(id);
    if (!el) return;
    el.textContent = raw ? raw.toUpperCase() : '—';
    el.className = 'tier tier-' + key;
  });
}

function updateHeaderTitle() {
  const platform = selectedPlatformName();
  const typed = fieldValue('drawer-title-input').trim();
  const title = $('drawer-title');
  if (title) title.textContent = typed || platform || 'Untitled content';
}

function updatePlatformMeta() {
  const opt = selectedPlatform();
  const name = selectedPlatformName();
  const format = opt ? (opt.dataset.format || '—') : '—';
  const tier = opt ? (opt.dataset.tier || '') : '';
  if ($('drawer-platform')) $('drawer-platform').textContent = name || '—';
  if ($('drawer-format')) $('drawer-format').textContent = format;
  if ($('drawer-format-prop')) $('drawer-format-prop').textContent = format;
  if ($('drawer-platform-prop')) $('drawer-platform-prop').textContent = name || '—';
  if ($('prop-platform')) $('prop-platform').textContent = name || '—';
  if ($('editor-platform-crumb')) {
    $('editor-platform-crumb').textContent = [name, format === '—' ? '' : format].filter(Boolean).join(' · ');
  }
  setTier(tier);
  updateHeaderTitle();
}

function updateDateMeta() {
  const iso = fieldValue('drawer-date-input');
  const time = fieldValue('drawer-time');
  if ($('prop-date')) $('prop-date').textContent = iso ? formatIsoDate(iso, true) : 'Not scheduled';
  if ($('prop-time')) $('prop-time').textContent = time || '—';
  if ($('editor-date-crumb')) $('editor-date-crumb').textContent = iso ? formatIsoDate(iso, false) : 'Unscheduled';
}

function updateCounts() {
  const text = fieldValue('drawer-content');
  const words = text.trim() ? text.trim().split(/\s+/).length : 0;
  const count = $('editor-count');
  if (count) count.textContent = words + ' word' + (words === 1 ? '' : 's') + ' · ' + text.length + ' characters';
}

function updateReadiness() {
  const readiness = $('drawer-readiness');
  if (!readiness) return;
  const content = fieldValue('drawer-content').trim();
  const date = fieldValue('drawer-date-input');
  const time = fieldValue('drawer-time');
  let label = 'Needs content';
  let state = 'warn';
  if (isEditorReadOnly()) {
    label = 'Read only';
    state = 'muted';
  } else if (content && date && time) {
    label = 'Ready to schedule';
    state = 'ok';
  } else if (content) {
    label = 'Needs schedule';
  }
  readiness.textContent = label;
  readiness.dataset.state = state;
}

function updateMediaPreview() {
  const box = $('media-preview');
  if (!box) return;
  const link = fieldValue('drawer-link').trim();
  box.textContent = '';
  if (!link) {
    box.className = 'media-preview editor-empty';
    box.textContent = 'No media reference yet.';
    return;
  }
  box.className = 'media-preview';
  if (/\.(png|jpe?g|gif|webp|svg)(\?.*)?$/i.test(link)) {
    const img = document.createElement('img');
    img.alt = 'Media preview';
    img.src = link;
    img.onerror = function () {
      box.textContent = '';
      const note = document.createElement('span');
      note.className = 'editor-kicker';
      note.textContent = 'Image preview unavailable. The link is still saved.';
      box.appendChild(note);
    };
    box.appendChild(img);
    return;
  }
  const safe = safeHttpUrl(link);
  if (safe) {
    const a = document.createElement('a');
    a.href = safe;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    a.textContent = link;
    box.appendChild(a);
  } else {
    const note = document.createElement('span');
    note.className = 'editor-kicker';
    note.textContent = link;
    box.appendChild(note);
  }
}

function updateMediaConceptFromGenerated() {
  const box = $('media-concept');
  if (!box || !generatedResult) return;
  const content = generatedResult.content || {};
  const concept = content.media_concept || content.carousel_outline || content.video_scene_suggestions || '';
  if (concept) {
    box.className = 'media-concept';
    box.textContent = concept;
  }
}

function updateMediaConceptFromHistory() {
  if (generatedResult) return;
  const box = $('media-concept');
  if (!box) return;
  for (let i = 0; i < currentRevisions.length; i += 1) {
    const fields = parseJson(currentRevisions[i].platform_fields, {});
    const concept = fields.media_concept || fields.carousel_outline || fields.video_scene_suggestions || '';
    if (concept) {
      box.className = 'media-concept';
      box.textContent = concept;
      return;
    }
  }
  box.className = 'media-concept editor-empty';
  box.textContent = 'No generated media concept yet.';
}

function editorSnapshot() {
  return JSON.stringify({
    title: fieldValue('drawer-title-input'),
    platform: fieldValue('drawer-platform-select'),
    date: fieldValue('drawer-date-input'),
    time: fieldValue('drawer-time'),
    status: fieldValue('drawer-status-select'),
    content: fieldValue('drawer-content'),
    link: fieldValue('drawer-link'),
    notes: fieldValue('drawer-notes')
  });
}

function isDirty() { return !!initialSnapshot && editorSnapshot() !== initialSnapshot; }
function refreshDirty() {
  const unsaved = $('drawer-unsaved');
  if (unsaved) unsaved.hidden = !isDirty();
}
function setSnapshot() {
  initialSnapshot = editorSnapshot();
  refreshDirty();
}

function setEditorReadOnly(readonly) {
  EDITABLE_FIELDS.forEach(function (id) {
    const el = $(id);
    if (el) el.disabled = readonly;
  });
  document.querySelectorAll('.editor-tool, .editor-picker-btn').forEach(function (btn) { btn.disabled = readonly; });
  ['save-draft-btn', 'schedule-btn', 'schedule-menu-btn', 'generate-content-btn'].forEach(function (id) {
    const el = $(id);
    if (el) el.hidden = readonly;
  });
  ['apply-generated-btn', 'regenerate-btn'].forEach(function (id) {
    const el = $(id);
    if (el && readonly) el.hidden = true;
  });
  document.querySelectorAll('button[onclick="createRevision()"]').forEach(function (btn) { btn.disabled = readonly; });
  const readonlyBadge = $('editor-readonly');
  if (readonlyBadge) readonlyBadge.hidden = !readonly;
  const badge = $('drawer-status');
  if (badge) badge.style.cursor = readonly ? 'default' : 'pointer';
  if (readonly) closeScheduleMenu();
}

function showDrawer() {
  const drawer = $('task-drawer');
  if (!drawer) return;
  clearTimeout(drawerCloseTimer);
  drawer.style.display = 'block';
  drawer.setAttribute('aria-hidden', 'false');
  updateMediaPreview();
  updateMediaConceptFromHistory();
  requestAnimationFrame(function () { drawer.classList.add('open'); });
  document.body.classList.add('editor-open');
  setTimeout(function () {
    const title = $('drawer-title-input');
    if (title && !title.disabled) {
      title.focus();
      try { title.setSelectionRange(0, 0); } catch (err) {}
      title.scrollLeft = 0;
    }
  }, 90);
}

function resetEditorUi() {
  switchEditorTab('content');
  closeDrawerProperties();
  closeScheduleMenu();
  closePreview();
  generatedResult = null;
  const preview = $('drawer-generation-preview');
  if (preview) preview.hidden = true;
  if ($('apply-generated-btn')) $('apply-generated-btn').hidden = true;
  if ($('regenerate-btn')) $('regenerate-btn').hidden = true;
  if ($('gen-status')) {
    $('gen-status').textContent = 'Idle';
    $('gen-status').dataset.state = '';
  }
  if ($('gen-content')) $('gen-content').textContent = '';
  if ($('gen-warnings')) $('gen-warnings').textContent = '';
  if ($('gen-meta')) $('gen-meta').textContent = '';
  if ($('gen-quality')) $('gen-quality').textContent = '';
  if ($('revision-description')) $('revision-description').value = '';
  if ($('revision-description-sidebar')) $('revision-description-sidebar').value = '';
  if ($('media-concept')) {
    $('media-concept').className = 'media-concept editor-empty';
    $('media-concept').textContent = 'No generated media concept yet.';
  }
}

function openTaskDrawer(taskId) {
  if (!taskId) return;
  drawerTrigger = document.activeElement;
  currentTaskId = taskId;
  fetch('/api/task/' + taskId)
    .then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    })
    .then(function (data) {
      currentTask = data;
      const isPast = !!(data.task_date && data.task_date < todayIso);

      $('drawer-id').value = data.id;
      if ($('editor-task-number')) $('editor-task-number').textContent = data.id;
      if ($('drawer-title-input')) $('drawer-title-input').value = data.title || '';
      if ($('drawer-date-input')) $('drawer-date-input').value = data.task_date || '';
      if ($('drawer-time')) $('drawer-time').value = data.best_time || '';
      if ($('drawer-content')) $('drawer-content').value = data.content || '';
      if ($('drawer-link')) $('drawer-link').value = data.link || '';
      if ($('drawer-notes')) $('drawer-notes').value = data.notes || '';
      if ($('drawer-last-saved')) $('drawer-last-saved').textContent = prettyTimestamp(data.created_at);
      if ($('drawer-save-summary')) {
        $('drawer-save-summary').textContent = isPast
          ? 'Past task · read only'
          : (data.task_date ? 'Scheduled content' : 'Unscheduled content');
      }

      const platformSelect = $('drawer-platform-select');
      if (platformSelect) platformSelect.value = String(data.platform_id || '');
      setStatus(data.status || 'pending');
      updatePlatformMeta();
      updateDateMeta();
      updateCounts();
      updateMediaPreview();
      updateReadiness();
      setEditorReadOnly(isPast);
      updateHeaderTitle();
      resetEditorUi();
      setSnapshot();
      loadRevisions(data.id);
      loadDayTaskTimes(data.task_date, true);
      showDrawer();
    })
    .catch(function () { showInfoModal('Failed to load task details.'); });
}

function requestCloseTaskDrawer() { closeTaskDrawer(false); }

function closeTaskDrawer(force) {
  if (!force && isDirty()) {
    if (!confirm('Discard unsaved changes?')) return;
  }
  closeScheduleMenu();
  closeDrawerProperties();
  closePreview();
  const drawer = $('task-drawer');
  if (!drawer) return;
  drawer.classList.remove('open');
  drawer.setAttribute('aria-hidden', 'true');
  document.body.classList.remove('editor-open');
  drawerCloseTimer = setTimeout(function () { drawer.style.display = 'none'; }, 220);
  currentTaskId = null;
  currentTask = null;
  initialSnapshot = '';
  currentRevisions = [];
  if (drawerTrigger && typeof drawerTrigger.focus === 'function') drawerTrigger.focus();
}

function notifyTaskSaved(taskId, mode, task) {
  if (window.SchedulerApp && typeof window.SchedulerApp.onTaskSaved === 'function') {
    window.SchedulerApp.onTaskSaved(taskId, mode, task);
    return;
  }
  if (mode !== 'draft') setTimeout(function () { location.reload(); }, 140);
}

function notifyTaskDeleted(taskId) {
  if (window.SchedulerApp && typeof window.SchedulerApp.onTaskDeleted === 'function') {
    window.SchedulerApp.onTaskDeleted(taskId);
    return;
  }
  setTimeout(function () { location.reload(); }, 500);
}

function openDrawerProperties() {
  const panel = document.querySelector('.editor-drawer-panel');
  if (panel) panel.classList.add('show-props');
}

function closeDrawerProperties() {
  const panel = document.querySelector('.editor-drawer-panel');
  if (panel) panel.classList.remove('show-props');
}

function switchEditorTab(name) {
  document.querySelectorAll('.editor-tab').forEach(function (tab) {
    const active = tab.dataset.editorTab === name;
    tab.classList.toggle('active', active);
    tab.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  document.querySelectorAll('.editor-pane').forEach(function (pane) {
    pane.classList.toggle('active', pane.dataset.editorPane === name);
  });
  if (name === 'media') updateMediaPreview();
  if (name === 'revisions') renderRevisions();
}

function toggleScheduleMenu(event) {
  if (event) event.stopPropagation();
  const menu = $('schedule-menu');
  const toggle = $('schedule-menu-btn');
  if (!menu || !toggle) return;
  const open = menu.hidden;
  menu.hidden = !open;
  toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
}

function closeScheduleMenu() {
  const menu = $('schedule-menu');
  const toggle = $('schedule-menu-btn');
  if (menu) menu.hidden = true;
  if (toggle) toggle.setAttribute('aria-expanded', 'false');
}

function setSaveState(message, saving) {
  const state = $('drawer-save-state');
  if (!state) return;
  state.textContent = message || '';
  state.classList.toggle('is-saving', !!saving);
}

async function loadDayTaskTimes(date, force) {
  if (!date) {
    dayTaskTimes = [];
    dayTaskTimesDate = null;
    return;
  }
  if (!force && dayTaskTimesDate === date) return;
  try {
    const resp = await fetch('/api/tasks?date=' + encodeURIComponent(date));
    const rows = await resp.json();
    if (Array.isArray(rows)) {
      dayTaskTimes = rows;
      dayTaskTimesDate = date;
    }
  } catch (err) {
    dayTaskTimes = [];
    dayTaskTimesDate = null;
  }
}

async function saveTask(mode) {
  if (!currentTaskId || isEditorReadOnly()) return;
  const savedTaskId = currentTaskId;
  const date = fieldValue('drawer-date-input');
  const time = fieldValue('drawer-time');
  if (!date && mode !== 'draft') {
    showSaveError('Choose a publication date before scheduling.');
    return;
  }
  await loadDayTaskTimes(date, dayTaskTimesDate !== date);
  if (date && time) {
    const clash = dayTaskTimes.find(function (t) {
      return String(t.id) !== String(currentTaskId) && t.best_time === time;
    });
    if (clash) {
      showSaveError('That time is already used by ' + (clash.platform || 'another task') + ' on this day.');
      return;
    }
  }

  let status = fieldValue('drawer-status-select') || 'pending';
  if (mode === 'done') status = 'done';

  const payload = {
    title: fieldValue('drawer-title-input').trim(),
    platform_id: parseInt(fieldValue('drawer-platform-select'), 10),
    task_date: date || null,
    best_time: time,
    status: status,
    content: fieldValue('drawer-content'),
    link: fieldValue('drawer-link'),
    notes: fieldValue('drawer-notes')
  };
  if (!Number.isInteger(payload.platform_id)) delete payload.platform_id;

  setSaveState('Saving…', true);
  const saveButtons = ['save-draft-btn', 'schedule-btn', 'schedule-menu-btn'];
  saveButtons.forEach(function (id) { const el = $(id); if (el) el.disabled = true; });

  fetch('/api/task/' + savedTaskId, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  })
    .then(function (r) { return r.json().then(function (data) { return { ok: r.ok, data: data }; }); })
    .then(function (result) {
      if (!result.ok || !result.data.ok) {
        setSaveState('', false);
        showSaveError('Save failed: ' + (result.data.error || 'unknown error'));
        return;
      }
      setStatus(status);
      updateHeaderTitle();
      updateReadiness();
      if ($('drawer-last-saved')) $('drawer-last-saved').textContent = 'Just now';
      setSnapshot();
      setSaveState('Saved', false);
      showToast(mode === 'draft' ? 'Draft saved' : 'Task scheduled', 'success');
      if (mode === 'draft') {
        setTimeout(function () { if ($('drawer-save-state')) setSaveState('', false); }, 1600);
      } else {
        closeTaskDrawer(true);
      }
      notifyTaskSaved(savedTaskId, mode, payload);
    })
    .catch(function () {
      setSaveState('', false);
      showSaveError('Failed to save task — server unreachable');
    })
    .finally(function () {
      saveButtons.forEach(function (id) {
        const el = $(id);
        if (el) el.disabled = isEditorReadOnly();
      });
    });
}

function copyDrawerContent() {
  const text = fieldValue('drawer-content');
  if (!text) return showInfoModal('There is no content to copy yet.');
  const done = function () { showToast('Content copied to clipboard', 'success'); };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done).catch(function () { showInfoModal('Could not copy content.'); });
  } else {
    const ta = $('drawer-content');
    ta.select();
    try { document.execCommand('copy'); done(); } catch (err) { showInfoModal('Could not copy content.'); }
  }
}

function insertTextAtCursor(text) {
  const ta = $('drawer-content');
  if (!ta || ta.disabled) return;
  ta.focus();
  const start = ta.selectionStart;
  const end = ta.selectionEnd;
  ta.setSelectionRange(start, end);
  if (document.execCommand && document.execCommand('insertText', false, text)) {
    ta.dispatchEvent(new Event('input', { bubbles: true }));
    return;
  }
  ta.setRangeText(text, start, end, 'end');
  ta.dispatchEvent(new Event('input', { bubbles: true }));
}

function wrapSelection(prefix, suffix, placeholder) {
  const ta = $('drawer-content');
  if (!ta || ta.disabled) return;
  ta.focus();
  const start = ta.selectionStart;
  const end = ta.selectionEnd;
  const selected = ta.value.slice(start, end) || placeholder || '';
  const replacement = prefix + selected + suffix;
  ta.setSelectionRange(start, end);
  if (document.execCommand && document.execCommand('insertText', false, replacement)) {
    const cursor = start + prefix.length + selected.length;
    ta.setSelectionRange(cursor, cursor);
  } else {
    ta.setRangeText(replacement, start, end, 'end');
  }
  ta.focus();
  ta.dispatchEvent(new Event('input', { bubbles: true }));
}

function prefixSelectedLines(prefix) {
  const ta = $('drawer-content');
  if (!ta || ta.disabled) return;
  ta.focus();
  const start = ta.selectionStart;
  const end = ta.selectionEnd;
  const lineStart = ta.value.lastIndexOf('\n', start - 1) + 1;
  let lineEnd = ta.value.indexOf('\n', end);
  if (lineEnd === -1) lineEnd = ta.value.length;
  const block = ta.value.slice(lineStart, lineEnd) || 'List item';
  const replacement = block.split('\n').map(function (line) { return prefix + line; }).join('\n');
  ta.setRangeText(replacement, lineStart, lineEnd, 'end');
  ta.focus();
  ta.dispatchEvent(new Event('input', { bubbles: true }));
}

function insertLinkIntoContent() {
  const ta = $('drawer-content');
  if (!ta || ta.disabled) return;
  const start = ta.selectionStart;
  const end = ta.selectionEnd;
  const label = ta.value.slice(start, end) || 'Link text';
  const url = prompt('Link URL:', 'https://');
  if (!url) return;
  ta.setSelectionRange(start, end);
  insertTextAtCursor('[' + label + '](' + url + ')');
}

function insertImageIntoContent() {
  const url = prompt('Image URL:', fieldValue('drawer-link') || 'https://');
  if (!url) return;
  switchEditorTab('content');
  insertTextAtCursor('\n![Image](' + url + ')\n');
}

function openReferenceLink() {
  const link = fieldValue('drawer-link').trim();
  if (!link) return showInfoModal('Add a reference link first.');
  const safe = safeHttpUrl(link);
  if (!safe) return showInfoModal('Only http and https links can be opened.');
  window.open(safe, '_blank', 'noopener');
}

function copyMediaConcept() {
  const text = ($('media-concept') ? $('media-concept').textContent : '').trim();
  if (!text || text === 'No generated media concept yet.') return showInfoModal('No media concept to copy yet.');
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(function () { showToast('Media concept copied', 'success'); });
  } else {
    showInfoModal('Clipboard access is not available in this browser.');
  }
}

function openPreview() {
  const title = fieldValue('drawer-title-input').trim() || ($('drawer-title') ? $('drawer-title').textContent : 'Untitled content');
  const content = fieldValue('drawer-content');
  const link = fieldValue('drawer-link').trim();
  const meta = [
    selectedPlatformName(),
    $('drawer-format') ? $('drawer-format').textContent : '',
    fieldValue('drawer-date-input') ? formatIsoDate(fieldValue('drawer-date-input'), true) : '',
    fieldValue('drawer-time')
  ].filter(Boolean).join(' · ');

  if ($('preview-title')) $('preview-title').textContent = title;
  if ($('preview-meta')) $('preview-meta').textContent = meta;
  const body = $('preview-body');
  if (!body) return;
  body.textContent = '';
  const text = document.createElement('div');
  text.className = 'preview-text';
  text.textContent = content || 'No content written yet.';
  body.appendChild(text);
  if (link) {
    const safe = safeHttpUrl(link);
    const linkEl = document.createElement(safe ? 'a' : 'span');
    linkEl.className = 'preview-link';
    linkEl.textContent = link;
    if (safe) {
      linkEl.href = safe;
      linkEl.target = '_blank';
      linkEl.rel = 'noopener noreferrer';
    }
    body.appendChild(linkEl);
  }
  $('preview-modal').style.display = 'block';
}

function closePreview() {
  const modal = $('preview-modal');
  if (modal) modal.style.display = 'none';
}

function appendGeneratedExtras(content, notes) {
  const extras = [];
  if (content.hook) extras.push('Hook: ' + content.hook);
  if (content.cta) extras.push('CTA: ' + content.cta);
  if (content.hashtags) extras.push(content.hashtags);
  if (content.media_concept) extras.push('Media: ' + content.media_concept);
  if (content.source_references) extras.push('Sources: ' + content.source_references);
  if (!extras.length) return;
  notes.value = (notes.value ? notes.value.replace(/\s*$/, '') + '\n\n' : '') + extras.join('\n');
}

async function generateContent() {
  if (!currentTaskId || isEditorReadOnly()) return;
  const btn = $('generate-content-btn');
  const status = $('gen-status');
  const regenerate = $('regenerate-btn');
  if (btn) btn.disabled = true;
  if (regenerate) regenerate.disabled = true;
  if (status) { status.textContent = 'Generating…'; status.dataset.state = 'working'; }
  const preview = $('drawer-generation-preview');
  if (preview) preview.hidden = true;
  generatedResult = null;

  try {
    const resp = await fetch('/api/task/' + currentTaskId + '/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ preference: 'balanced' })
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) throw data;
    generatedResult = data;
    const content = data.content || {};
    if ($('gen-version')) $('gen-version').textContent = data.version || 1;
    if ($('gen-content')) $('gen-content').textContent = content.main_content || '';
    if ($('gen-warnings')) {
      $('gen-warnings').textContent = (data.warnings && data.warnings.length)
        ? 'Warnings: ' + data.warnings.join('; ')
        : '';
    }
    if ($('gen-quality')) $('gen-quality').textContent = 'Quality ' + (data.quality_score == null ? '—' : data.quality_score) + '/100';
    if ($('gen-meta')) {
      $('gen-meta').textContent = [
        'Idea source: ' + (data.idea_source || '—'),
        'Version ' + (data.version || 1)
      ].join(' · ');
    }
    if (preview) preview.hidden = false;
    if ($('apply-generated-btn')) $('apply-generated-btn').hidden = false;
    if (regenerate) regenerate.hidden = false;
    if (status) { status.textContent = 'Draft ready'; status.dataset.state = 'ok'; }
    updateMediaConceptFromGenerated();
    loadRevisions(currentTaskId);
    showToast('Draft generated', 'success');
  } catch (err) {
    if (status) { status.textContent = 'Failed'; status.dataset.state = 'error'; }
    showSaveError('Generation failed: ' + ((err && err.error) || 'unknown error'));
  } finally {
    if (btn) btn.disabled = false;
    if (regenerate) regenerate.disabled = false;
  }
}

function applyGeneratedContent() {
  if (!generatedResult || isEditorReadOnly()) return;
  const content = generatedResult.content || {};
  const ta = $('drawer-content');
  const notes = $('drawer-notes');
  if (ta && content.main_content) ta.value = content.main_content;
  if (notes) appendGeneratedExtras(content, notes);
  updateCounts();
  updateHeaderTitle();
  updateReadiness();
  updateMediaConceptFromGenerated();
  updateMediaPreview();
  refreshDirty();
  if ($('gen-status')) { $('gen-status').textContent = 'Applied'; $('gen-status').dataset.state = 'ok'; }
  showToast('Generated draft applied', 'success');
}

async function loadRevisions(taskId) {
  try {
    const resp = await fetch('/api/task/' + taskId + '/generation-history');
    const data = await resp.json();
    if (currentTaskId !== taskId) return;
    currentRevisions = (data && data.history) || [];
    renderRevisions();
    updateMediaConceptFromHistory();
  } catch (err) {
    currentRevisions = [];
    renderRevisions();
  }
}

function revisionContext(row) {
  return parseJson(row.context_snapshot, {});
}

function revisionLabel(row) {
  const ctx = revisionContext(row);
  if (ctx && ctx.description) return ctx.description;
  return ctx && ctx.manual_revision ? 'Manual revision' : 'Generated draft';
}

function makeRevisionItem(row, compact) {
  const generated = parseJson(row.generated_content, {});
  const ctx = revisionContext(row);
  const item = document.createElement('div');
  item.className = 'revision-item';

  const head = document.createElement('div');
  head.className = 'revision-head';
  const version = document.createElement('strong');
  version.textContent = 'v' + (row.generation_version || '?');
  head.appendChild(version);
  const kind = document.createElement('span');
  kind.className = 'revision-kind';
  kind.textContent = ctx && ctx.manual_revision ? 'Manual' : 'Generated';
  head.appendChild(kind);
  const time = document.createElement('span');
  time.className = 'revision-time';
  time.textContent = prettyTimestamp(row.created_at);
  head.appendChild(time);
  item.appendChild(head);

  const desc = document.createElement('div');
  desc.className = 'revision-desc';
  desc.textContent = revisionLabel(row);
  item.appendChild(desc);

  if (row.quality_score != null) {
    const quality = document.createElement('div');
    quality.className = 'revision-meta';
    quality.textContent = 'Quality ' + row.quality_score + '/100';
    item.appendChild(quality);
  }

  const actions = document.createElement('div');
  actions.className = 'revision-actions';
  const previewBtn = document.createElement('button');
  previewBtn.type = 'button';
  previewBtn.className = 'editor-text-btn';
  previewBtn.textContent = 'Preview';
  previewBtn.addEventListener('click', function () {
    if ($('preview-title')) $('preview-title').textContent = 'Revision v' + row.generation_version;
    if ($('preview-meta')) $('preview-meta').textContent = revisionLabel(row) + ' · ' + prettyTimestamp(row.created_at);
    const body = $('preview-body');
    if (!body) return;
    body.textContent = '';
    const text = document.createElement('div');
    text.className = 'preview-text';
    text.textContent = generated.main_content || 'This revision has no body content.';
    body.appendChild(text);
    $('preview-modal').style.display = 'block';
  });
  actions.appendChild(previewBtn);

  if (!isEditorReadOnly() && (generated.main_content !== undefined || generated.notes !== undefined)) {
    const loadBtn = document.createElement('button');
    loadBtn.type = 'button';
    loadBtn.className = 'editor-text-btn';
    loadBtn.textContent = 'Load';
    loadBtn.addEventListener('click', function () { loadRevision(generated); });
    actions.appendChild(loadBtn);
  }
  item.appendChild(actions);
  return item;
}

function renderRevisions() {
  ['revision-list', 'revision-list-sidebar'].forEach(function (id) {
    const host = $(id);
    if (!host) return;
    host.textContent = '';
    const compact = id === 'revision-list-sidebar';
    const rows = compact ? currentRevisions.slice(0, 5) : currentRevisions;
    if (!rows.length) {
      const empty = document.createElement('div');
      empty.className = 'editor-empty';
      empty.textContent = 'No revisions yet.';
      host.appendChild(empty);
      return;
    }
    rows.forEach(function (row) { host.appendChild(makeRevisionItem(row, compact)); });
  });
}

async function createRevision() {
  if (!currentTaskId || isEditorReadOnly()) return;
  if (isDirty()) {
    showInfoModal('Save the draft first, then create a revision snapshot of the saved content.');
    return;
  }
  const description = fieldValue('revision-description-sidebar').trim() || fieldValue('revision-description').trim();
  try {
    const resp = await fetch('/api/task/' + currentTaskId + '/revisions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ description: description })
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) throw data;
    if ($('revision-description')) $('revision-description').value = '';
    if ($('revision-description-sidebar')) $('revision-description-sidebar').value = '';
    showToast('Revision v' + data.version + ' created', 'success');
    loadRevisions(currentTaskId);
  } catch (err) {
    showSaveError('Could not create revision: ' + ((err && err.error) || 'unknown error'));
  }
}

function loadRevision(content) {
  if (isEditorReadOnly()) return;
  if (content.title !== undefined) $('drawer-title-input').value = content.title || '';
  if (content.main_content !== undefined) $('drawer-content').value = content.main_content || '';
  if (content.link !== undefined) $('drawer-link').value = content.link || '';
  if (content.notes !== undefined) $('drawer-notes').value = content.notes || '';
  updateHeaderTitle();
  updateCounts();
  updateMediaPreview();
  updateReadiness();
  refreshDirty();
  showToast('Revision loaded — save draft to keep it', 'success');
}

function removeTask(taskId) {
  if ($('delete-message')) $('delete-message').textContent = 'Are you sure you want to remove this platform task?';
  const btn = $('modal-delete-btn');
  if (btn) btn.setAttribute('data-task-id', taskId);
  if ($('delete-modal')) $('delete-modal').style.display = 'block';
}

function deleteFromDrawer() {
  if (!currentTaskId) return;
  closeScheduleMenu();
  removeTask(currentTaskId);
}

function confirmDeleteFromModal() {
  const btn = $('modal-delete-btn');
  if (!btn) return;
  const id = btn.getAttribute('data-task-id');
  if (!id) return;
  btn.removeAttribute('data-task-id');
  closeDeleteModal();
  fetch('/api/task/' + id, { method: 'DELETE' })
    .then(function (r) { return r.json(); })
    .then(function (data) {
      if (data.ok) {
        if (String(currentTaskId) === String(id)) closeTaskDrawer(true);
        showToast('Task deleted', 'success');
        notifyTaskDeleted(id);
      } else {
        showSaveError('Delete failed: ' + (data.error || 'unknown'));
      }
    })
    .catch(function () { showSaveError('Delete failed — server unreachable'); });
}

function closeDeleteModal() {
  const modal = $('delete-modal');
  if (modal) modal.style.display = 'none';
}

function showSaveError(message) {
  const msg = $('save-error-message');
  if (msg) msg.textContent = message;
  const header = $('save-error-modal') ? $('save-error-modal').querySelector('.modal-header h3') : null;
  if (header) header.textContent = 'Save Failed';
  if ($('save-error-modal')) $('save-error-modal').style.display = 'block';
}

function closeSaveErrorModal() {
  if ($('save-error-modal')) $('save-error-modal').style.display = 'none';
}

function showInfoModal(message) {
  const msg = $('save-error-message');
  if (msg) msg.textContent = message;
  const header = $('save-error-modal') ? $('save-error-modal').querySelector('.modal-header h3') : null;
  if (header) header.textContent = 'Notice';
  if ($('save-error-modal')) $('save-error-modal').style.display = 'block';
}

function drawerFocusable() {
  const drawer = $('task-drawer');
  if (!drawer || drawer.style.display === 'none') return [];
  return Array.from(drawer.querySelectorAll('button:not([disabled]):not([hidden]), input:not([disabled]):not([hidden]), select:not([disabled]):not([hidden]), textarea:not([disabled]):not([hidden]), a[href]'))
    .filter(function (el) { return el.offsetParent !== null; });
}

document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('[data-picker-target]').forEach(function (button) {
    button.addEventListener('click', function (event) {
      event.preventDefault();
      openNativePicker(button.getAttribute('data-picker-target'));
    });
  });

  document.querySelectorAll('.editor-tab').forEach(function (tab) {
    tab.addEventListener('click', function () { switchEditorTab(tab.dataset.editorTab); });
  });

  document.querySelectorAll('.editor-tool').forEach(function (btn) {
    btn.addEventListener('click', function () {
      const cmd = btn.dataset.editorCmd;
      if (cmd === 'bold') wrapSelection('**', '**', 'bold text');
      else if (cmd === 'italic') wrapSelection('*', '*', 'italic text');
      else if (cmd === 'underline') wrapSelection('<u>', '</u>', 'underlined text');
      else if (cmd === 'heading') prefixSelectedLines('## ');
      else if (cmd === 'bullet') prefixSelectedLines('- ');
      else if (cmd === 'numbered') prefixSelectedLines('1. ');
      else if (cmd === 'link') insertLinkIntoContent();
      else if (cmd === 'image') insertImageIntoContent();
      else if (cmd === 'undo' || cmd === 'redo') {
        const ta = $('drawer-content');
        if (!ta || ta.disabled) return;
        ta.focus();
        document.execCommand(cmd);
        ta.dispatchEvent(new Event('input', { bubbles: true }));
      }
    });
  });

  EDITABLE_FIELDS.forEach(function (id) {
    const el = $(id);
    if (!el) return;
    const handler = function () {
      if (id === 'drawer-title-input') updateHeaderTitle();
      if (id === 'drawer-platform-select') updatePlatformMeta();
      if (id === 'drawer-status-select') setStatus(fieldValue('drawer-status-select'));
      if (id === 'drawer-date-input') {
        dayTaskTimes = [];
        dayTaskTimesDate = null;
        updateDateMeta();
        loadDayTaskTimes(fieldValue('drawer-date-input'), false);
      }
      if (id === 'drawer-time') updateDateMeta();
      if (id === 'drawer-content') updateCounts();
      if (id === 'drawer-link') updateMediaPreview();
      updateReadiness();
      refreshDirty();
    };
    el.addEventListener('input', handler);
    el.addEventListener('change', handler);
  });

  const statusBadge = $('drawer-status');
  if (statusBadge) {
    statusBadge.addEventListener('click', function () {
      if (isEditorReadOnly()) return;
      const current = fieldValue('drawer-status-select') || 'pending';
      const next = current === 'done' ? 'pending' : 'done';
      setStatus(next);
      refreshDirty();
    });
  }

  document.addEventListener('click', function (e) {
    const removeBtn = e.target.closest ? e.target.closest('.month-task-remove') : null;
    if (removeBtn) {
      e.stopPropagation();
      const taskId = removeBtn.getAttribute('data-task-id');
      if (taskId) removeTask(taskId);
    }
    if (!e.target.closest || !e.target.closest('.editor-split')) closeScheduleMenu();
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') {
      if ($('preview-modal') && $('preview-modal').style.display === 'block') { closePreview(); return; }
      if ($('delete-modal') && $('delete-modal').style.display === 'block') { closeDeleteModal(); return; }
      if ($('save-error-modal') && $('save-error-modal').style.display === 'block') { closeSaveErrorModal(); return; }
      const drawer = $('task-drawer');
      if (drawer && drawer.classList.contains('open')) requestCloseTaskDrawer();
    }
    if (event.key === 'Tab') {
      if ($('preview-modal') && $('preview-modal').style.display === 'block') return;
      if ($('delete-modal') && $('delete-modal').style.display === 'block') return;
      const drawer = $('task-drawer');
      if (!drawer || !drawer.classList.contains('open')) return;
      const focusable = drawerFocusable();
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
  });

  const contentInput = $('drawer-content');
  if (contentInput) {
    contentInput.addEventListener('keydown', function (event) {
      if (!(event.ctrlKey || event.metaKey)) return;
      if (event.key === 'b' || event.key === 'B') { event.preventDefault(); wrapSelection('**', '**', 'bold text'); }
      if (event.key === 'i' || event.key === 'I') { event.preventDefault(); wrapSelection('*', '*', 'italic text'); }
    });
  }
});
