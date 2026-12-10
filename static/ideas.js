(function () {
  'use strict';

  const node = document.getElementById('ideas-data');
  if (!node) return;
  const config = JSON.parse(node.textContent || '{}');
  const state = {
    ideas: Array.isArray(config.ideas) ? config.ideas : [],
    orgId: config.orgId,
    platforms: Array.isArray(config.platforms) ? config.platforms : [],
    pillars: Array.isArray(config.pillars) ? config.pillars : [],
    metrics: config.metrics || {},
    query: '',
    pillar: '',
    priority: '',
    source: '',
    sort: 'newest',
    view: 'board',
    currentId: null,
    mode: 'edit',
    scheduleId: null,
    calendarDate: new Date()
  };

  const $ = (id) => document.getElementById(id);
  const qsa = (selector, root) => Array.from((root || document).querySelectorAll(selector));

  const STAGES = [
    { key: 'idea', title: 'Ideas', hint: 'Raw concepts and sparks', tone: 'slate' },
    { key: 'in-progress', title: 'In review', hint: 'Being shaped and validated', tone: 'cyan' },
    { key: 'approved', title: 'Approved', hint: 'Cleared for production', tone: 'violet' },
    { key: 'scheduled', title: 'Scheduled', hint: 'Linked to calendar content', tone: 'amber' },
    { key: 'archived', title: 'Archived', hint: 'Reference and retired ideas', tone: 'muted' }
  ];

  const TRANSITIONS = {
    idea: ['idea', 'in-progress', 'approved', 'archived'],
    'in-progress': ['idea', 'in-progress', 'approved', 'archived'],
    approved: ['idea', 'in-progress', 'approved', 'scheduled', 'archived'],
    scheduled: ['approved', 'scheduled', 'archived'],
    published: ['scheduled', 'archived'],
    archived: ['idea', 'archived']
  };

  const SOURCE_LABELS = {
    intelligence: 'Intelligence',
    watch_topic: 'Watch topic',
    company_context: 'Company context',
    company_activity: 'Company activity',
    manual: 'Manual',
    generated: 'Generated',
    profile: 'Company profile'
  };

  const PRIORITY_ORDER = { high: 0, medium: 1, low: 2 };

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[ch]);
  }

  function norm(value) { return String(value == null ? '' : value).toLowerCase().trim(); }
  function safeUrl(value) {
    try {
      const url = new URL(String(value || ''));
      return (url.protocol === 'http:' || url.protocol === 'https:') ? url.href : '';
    } catch (err) {
      return '';
    }
  }
  function stageKey(idea) {
    if (idea.status === 'published') return 'scheduled';
    return idea.status || 'idea';
  }
  function stageMatches(idea, stage) {
    if (stage === 'scheduled') return idea.status === 'scheduled' || idea.status === 'published';
    return stageKey(idea) === stage || idea.status === stage;
  }
  function priorityClass(value) { return 'priority-' + (value || 'medium'); }
  function sourceLabel(value) { return SOURCE_LABELS[value] || (value ? String(value).replace(/_/g, ' ') : 'Manual'); }
  function statusLabel(value) {
    return ({ idea: 'Idea', 'in-progress': 'In review', approved: 'Approved', scheduled: 'Scheduled', published: 'Published', archived: 'Archived' })[value] || value || 'Idea';
  }
  function isoDay(value) {
    const text = String(value || '');
    const match = text.match(/^(\d{4}-\d{2}-\d{2})/);
    return match ? match[1] : '';
  }
  function dayDate(value) {
    const iso = isoDay(value);
    if (!iso) return null;
    const parts = iso.split('-').map(Number);
    const date = new Date(parts[0], parts[1] - 1, parts[2]);
    return Number.isNaN(date.getTime()) ? null : date;
  }
  function formatDate(value) {
    const date = dayDate(value);
    return date ? date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : '';
  }
  function shortDate(value) {
    const date = dayDate(value);
    return date ? date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : '';
  }
  function platformName(idea) {
    if (idea.platform_name) return idea.platform_name;
    const platform = state.platforms.find((item) => String(item.id) === String(idea.platform_id));
    return platform ? platform.name : '';
  }

  function filteredIdeas() {
    const query = norm(state.query);
    return state.ideas.filter((idea) => {
      if (query) {
        const haystack = norm([
          idea.title, idea.description, idea.notes, idea.tags, idea.pillar,
          idea.campaign, idea.target_audience, idea.source_title
        ].join(' '));
        if (!haystack.includes(query)) return false;
      }
      if (state.pillar && idea.pillar !== state.pillar) return false;
      if (state.priority && idea.priority !== state.priority) return false;
      if (state.source && idea.source_kind !== state.source) return false;
      return true;
    }).sort((a, b) => {
      if (state.sort === 'priority') {
        const diff = (PRIORITY_ORDER[a.priority] ?? 3) - (PRIORITY_ORDER[b.priority] ?? 3);
        if (diff !== 0) return diff;
      }
      if (state.sort === 'target_date') {
        const aDate = isoDay(a.target_date);
        const bDate = isoDay(b.target_date);
        if (aDate && bDate && aDate !== bDate) return aDate.localeCompare(bDate);
        if (aDate && !bDate) return -1;
        if (!aDate && bDate) return 1;
      }
      if (state.sort === 'title') return String(a.title || '').localeCompare(String(b.title || ''), undefined, { sensitivity: 'base' });
      return String(b.created_at || '').localeCompare(String(a.created_at || '')) || (b.id - a.id);
    });
  }

  function recalcMetrics() {
    const counts = { idea: 0, 'in-progress': 0, approved: 0, scheduled: 0, published: 0, archived: 0 };
    state.ideas.forEach((idea) => { counts[idea.status || 'idea'] = (counts[idea.status || 'idea'] || 0) + 1; });
    state.metrics = {
      total: state.ideas.length,
      ideas: counts.idea,
      in_review: counts['in-progress'],
      approved: counts.approved,
      scheduled: counts.scheduled + counts.published,
      published: counts.published,
      archived: counts.archived,
      linked: state.ideas.filter((idea) => idea.converted_task_id).length
    };
  }

  function updateMetrics() {
    recalcMetrics();
    const map = {
      'ideas-metric-total': state.metrics.total,
      'ideas-metric-review': state.metrics.in_review,
      'ideas-metric-approved': state.metrics.approved,
      'ideas-metric-scheduled': state.metrics.scheduled,
      'ideas-metric-archived': state.metrics.archived
    };
    Object.keys(map).forEach((id) => {
      const el = $(id);
      if (el) el.textContent = map[id];
    });
  }

  function refreshPillarOptions() {
    state.pillars = Array.from(new Set(state.ideas.map((idea) => idea.pillar).filter(Boolean))).sort();
    const select = $('ideas-pillar-filter');
    if (select) {
      const current = select.value;
      select.innerHTML = '<option value="">All pillars</option>' + state.pillars.map((pillar) => '<option value="' + esc(pillar) + '">' + esc(pillar) + '</option>').join('');
      select.value = state.pillars.includes(current) ? current : '';
    }
  }

  function cardHTML(idea) {
    const platform = platformName(idea);
    const date = idea.target_date ? formatDate(idea.target_date) : '';
    const converted = idea.converted_task_id ? '<span class="idea-card-linked">Task #' + idea.converted_task_id + '</span>' : '';
    return '' +
      '<article class="idea-card" draggable="true" data-id="' + idea.id + '" data-stage="' + stageKey(idea) + '">' +
        '<div class="idea-card-top">' +
          '<span class="idea-priority ' + priorityClass(idea.priority) + '" title="' + esc(idea.priority || 'medium') + ' priority"></span>' +
          '<span class="idea-source-tag">' + esc(sourceLabel(idea.source_kind)) + '</span>' +
          (idea.status === 'published' ? '<span class="ws-status level-green">Published</span>' : '') +
          '<button type="button" class="ws-icon-btn idea-open-btn" data-open="' + idea.id + '" aria-label="Open ' + esc(idea.title) + '">' +
            '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M7 17 17 7M9 7h8v8"/></svg>' +
          '</button>' +
        '</div>' +
        '<h3>' + esc(idea.title || 'Untitled idea') + '</h3>' +
        (idea.description ? '<p>' + esc(idea.description.slice(0, 150)) + '</p>' : '') +
        '<div class="idea-card-chips">' +
          (idea.pillar ? '<span class="ws-chip">' + esc(idea.pillar) + '</span>' : '') +
          (platform ? '<span class="ws-chip ws-chip-muted">' + esc(platform) + '</span>' : '') +
          (idea.format ? '<span class="ws-chip ws-chip-muted">' + esc(idea.format) + '</span>' : '') +
        '</div>' +
        '<footer class="idea-card-foot">' +
          '<span class="idea-card-date">' + (date ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="17" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/></svg>' + esc(date) : 'No target date') + '</span>' +
          converted +
        '</footer>' +
      '</article>';
  }

  function renderBoard() {
    const board = $('ideas-board');
    if (!board) return;
    const ideas = filteredIdeas();
    board.innerHTML = STAGES.map((stage) => {
      const items = ideas.filter((idea) => stageMatches(idea, stage.key));
      return '' +
        '<section class="ideas-column tone-' + stage.tone + '" data-stage="' + stage.key + '">' +
          '<header class="ideas-column-head">' +
            '<div><span class="ideas-column-dot"></span><h2>' + stage.title + '</h2><span class="ideas-column-count">' + items.length + '</span></div>' +
            '<button type="button" class="ws-icon-btn" data-new-stage="' + stage.key + '" aria-label="Add idea to ' + stage.title + '">' +
              '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>' +
            '</button>' +
          '</header>' +
          '<p class="ideas-column-hint">' + stage.hint + '</p>' +
          '<div class="ideas-column-body" data-drop-stage="' + stage.key + '">' +
            (items.length ? items.map(cardHTML).join('') : '<div class="ideas-column-empty">Drop an idea here or create one.</div>') +
          '</div>' +
        '</section>';
    }).join('');
    bindBoard();
  }

  function renderList() {
    const list = $('ideas-list');
    if (!list) return;
    const ideas = filteredIdeas();
    list.innerHTML = !ideas.length
      ? '<div class="ws-empty-state"><h3>No ideas found</h3><p>Adjust the filters or create a new idea.</p></div>'
      : '<div class="ideas-table-wrap"><table class="ideas-table"><thead><tr>' +
          '<th>Idea</th><th>Stage</th><th>Priority</th><th>Pillar</th><th>Platform</th><th>Target</th><th>Source</th><th></th>' +
        '</tr></thead><tbody>' + ideas.map((idea) => '' +
          '<tr data-open="' + idea.id + '">' +
            '<td><strong>' + esc(idea.title || 'Untitled idea') + '</strong>' + (idea.description ? '<span>' + esc(idea.description.slice(0, 90)) + '</span>' : '') + '</td>' +
            '<td><span class="ws-status stage-' + stageKey(idea) + '">' + esc(statusLabel(idea.status)) + '</span></td>' +
            '<td><span class="idea-priority ' + priorityClass(idea.priority) + '"></span> ' + esc(idea.priority || 'medium') + '</td>' +
            '<td>' + esc(idea.pillar || '—') + '</td>' +
            '<td>' + esc(platformName(idea) || '—') + '</td>' +
            '<td>' + esc(shortDate(idea.target_date) || '—') + '</td>' +
            '<td>' + esc(sourceLabel(idea.source_kind)) + '</td>' +
            '<td><button type="button" class="ws-icon-btn" data-open="' + idea.id + '" aria-label="Open idea">' +
              '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18l6-6-6-6"/></svg>' +
            '</button></td>' +
          '</tr>'
        ).join('') + '</tbody></table></div>';
    qsa('.ideas-table tbody tr', list).forEach((row) => {
      row.addEventListener('click', (event) => {
        event.stopPropagation();
        openIdea(row.dataset.open);
      });
    });
  }

  function renderCalendar() {
    const grid = $('ideas-calendar');
    const monthLabel = $('ideas-calendar-month');
    if (!grid) return;
    const current = state.calendarDate;
    const year = current.getFullYear();
    const month = current.getMonth();
    if (monthLabel) monthLabel.textContent = new Date(year, month, 1).toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
    const first = new Date(year, month, 1);
    const offset = (first.getDay() + 6) % 7;
    const start = new Date(year, month, 1 - offset);
    const ideas = filteredIdeas();
    const byDate = {};
    ideas.forEach((idea) => {
      const iso = isoDay(idea.target_date);
      if (iso) (byDate[iso] = byDate[iso] || []).push(idea);
    });
    const today = new Date();
    const todayIso = today.getFullYear() + '-' + String(today.getMonth() + 1).padStart(2, '0') + '-' + String(today.getDate()).padStart(2, '0');
    let html = '';
    for (let i = 0; i < 42; i += 1) {
      const date = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i);
      const iso = date.getFullYear() + '-' + String(date.getMonth() + 1).padStart(2, '0') + '-' + String(date.getDate()).padStart(2, '0');
      const items = byDate[iso] || [];
      const outside = date.getMonth() !== month;
      html += '' +
        '<div class="ideas-calendar-day ' + (outside ? 'is-outside' : '') + ' ' + (iso === todayIso ? 'is-today' : '') + '">' +
          '<span class="ideas-calendar-date">' + date.getDate() + '</span>' +
          '<div class="ideas-calendar-items">' +
            items.slice(0, 3).map((idea) => '<button type="button" class="ideas-calendar-chip ' + priorityClass(idea.priority) + '" data-open="' + idea.id + '">' + esc(idea.title) + '</button>').join('') +
            (items.length > 3 ? '<span class="ideas-calendar-more">+' + (items.length - 3) + ' more</span>' : '') +
          '</div>' +
        '</div>';
    }
    grid.innerHTML = html;
    const unscheduled = ideas.filter((idea) => !isoDay(idea.target_date) && idea.status !== 'archived');
    const tray = $('ideas-unscheduled');
    if (tray) {
      tray.innerHTML = '<div class="ideas-unscheduled-head"><span class="ws-eyebrow">No target date</span><strong>' + unscheduled.length + ' idea' + (unscheduled.length === 1 ? '' : 's') + '</strong></div>' +
        '<div class="ideas-unscheduled-chips">' + (unscheduled.length
          ? unscheduled.slice(0, 12).map((idea) => '<button type="button" class="ideas-calendar-chip ' + priorityClass(idea.priority) + '" data-open="' + idea.id + '">' + esc(idea.title) + '</button>').join('')
          : '<span class="ws-empty-copy">Every visible idea has a target date.</span>') + '</div>';
    }
    qsa('[data-open]', grid).forEach((item) => item.addEventListener('click', () => openIdea(item.dataset.open)));
    if (tray) qsa('[data-open]', tray).forEach((item) => item.addEventListener('click', () => openIdea(item.dataset.open)));
  }

  function renderAll() {
    updateMetrics();
    renderBoard();
    renderList();
    renderCalendar();
  }

  function bindBoard() {
    const board = $('ideas-board');
    if (!board) return;
    qsa('.idea-card', board).forEach((card) => {
      card.addEventListener('dragstart', (event) => {
        state.draggingId = card.dataset.id;
        card.classList.add('is-dragging');
        if (event.dataTransfer) {
          event.dataTransfer.effectAllowed = 'move';
          event.dataTransfer.setData('text/plain', card.dataset.id);
        }
      });
      card.addEventListener('dragend', () => {
        state.draggingId = null;
        card.classList.remove('is-dragging');
        qsa('.ideas-column-body').forEach((body) => body.classList.remove('is-drop-target'));
      });
      card.addEventListener('click', (event) => {
        if (event.target.closest('.idea-open-btn')) return;
        openIdea(card.dataset.id);
      });
    });
    qsa('[data-drop-stage]', board).forEach((body) => {
      body.addEventListener('dragover', (event) => {
        if (state.draggingId) {
          event.preventDefault();
          body.classList.add('is-drop-target');
        }
      });
      body.addEventListener('dragleave', (event) => {
        if (!body.contains(event.relatedTarget)) body.classList.remove('is-drop-target');
      });
      body.addEventListener('drop', (event) => {
        event.preventDefault();
        body.classList.remove('is-drop-target');
        const id = event.dataTransfer ? event.dataTransfer.getData('text/plain') : state.draggingId;
        if (id) moveIdea(id, body.dataset.dropStage);
      });
    });
    qsa('[data-open]', board).forEach((button) => button.addEventListener('click', (event) => {
      event.stopPropagation();
      openIdea(button.dataset.open);
    }));
    qsa('[data-new-stage]', board).forEach((button) => button.addEventListener('click', () => {
      openIdea(null, 'new', button.dataset.newStage);
    }));
  }

  async function postJSON(url, payload) {
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload || {})
    });
    let data = {};
    try { data = await response.json(); } catch (err) { data = {}; }
    if (!response.ok || data.ok === false) throw new Error(data.error || 'Request failed');
    return data;
  }

  function upsertIdea(idea) {
    if (!idea) return;
    const index = state.ideas.findIndex((item) => String(item.id) === String(idea.id));
    if (index >= 0) state.ideas[index] = idea;
    else state.ideas.unshift(idea);
  }

  function mayTransition(from, to) {
    if (from === to) return true;
    const allowed = TRANSITIONS[from] || [];
    return allowed.includes(to);
  }

  async function moveIdea(id, stage) {
    const idea = state.ideas.find((item) => String(item.id) === String(id));
    if (!idea) return;
    if (stage === 'scheduled') {
      openScheduleModal(id);
      return;
    }
    if (!mayTransition(stageKey(idea), stage)) {
      showToast('Move this idea through review or approval first', 'error');
      return;
    }
    if (stageKey(idea) === stage) return;
    if (stageKey(idea) === 'scheduled' && idea.converted_task_id) {
      showToast('This idea is already linked to a content task. Update the Scheduler task if needed.', 'error');
    }
    try {
      const data = await postJSON('/api/ideas/' + id, { status: stage });
      upsertIdea(data.idea);
      refreshPillarOptions();
      renderAll();
      showToast('Moved to ' + STAGES.find((item) => item.key === stage).title, 'success');
    } catch (err) {
      showToast(err.message || 'Could not move idea', 'error');
    }
  }

  function fillDrawer(idea, mode, stage) {
    state.mode = mode;
    state.currentId = idea ? idea.id : null;
    const isNew = mode === 'new';
    const title = $('idea-drawer-title');
    const kicker = $('idea-drawer-kicker');
    if (title) title.textContent = isNew ? 'New idea' : (idea.title || 'Idea');
    if (kicker) kicker.textContent = isNew ? 'Create from scratch' : ('Idea #' + idea.id + ' · ' + sourceLabel(idea.source_kind));
    const values = {
      'idea-title': idea ? idea.title : '',
      'idea-description': idea ? idea.description : '',
      'idea-status': isNew ? (stage || 'idea') : idea.status,
      'idea-priority': idea ? (idea.priority || 'medium') : 'medium',
      'idea-pillar': idea ? (idea.pillar || '') : '',
      'idea-platform': idea && idea.platform_id ? idea.platform_id : '',
      'idea-format': idea ? (idea.format || '') : '',
      'idea-target-date': idea ? isoDay(idea.target_date) : '',
      'idea-audience': idea ? (idea.target_audience || '') : '',
      'idea-campaign': idea ? (idea.campaign || '') : '',
      'idea-objective': idea ? (idea.objective || '') : '',
      'idea-angle': idea ? (idea.content_angle || '') : '',
      'idea-tags': idea ? (idea.tags || '') : '',
      'idea-notes': idea ? (idea.notes || '') : '',
      'idea-review-notes': idea ? (idea.review_notes || '') : ''
    };
    Object.keys(values).forEach((id) => {
      const el = $(id);
      if (el) el.value = values[id] == null ? '' : values[id];
    });
    const error = $('idea-form-error');
    if (error) error.textContent = '';
    const sourceBanner = $('idea-source-banner');
    if (sourceBanner) {
      const sourceUrl = isNew || !idea ? '' : safeUrl(idea.source_url);
      if (!isNew && idea && (idea.source_title || sourceUrl)) {
        sourceBanner.hidden = false;
        sourceBanner.innerHTML = '' +
          '<span class="idea-source-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 5h16v14H4Z"/><path d="M8 9h8M8 13h5"/></svg></span>' +
          '<div><span>' + esc(sourceLabel(idea.source_kind)) + '</span><strong>' + esc(idea.source_title || 'Source signal') + '</strong></div>' +
          (sourceUrl ? '<a class="ws-text-link" href="' + esc(sourceUrl) + '" target="_blank" rel="noopener noreferrer">Open source</a>' : '');
      } else {
        sourceBanner.hidden = true;
        sourceBanner.innerHTML = '';
      }
    }
    const linked = $('idea-linked-content');
    if (linked) {
      linked.innerHTML = !isNew && idea && idea.converted_task_id
        ? '<div class="idea-linked-box"><div><span>Linked content task</span><strong>Task #' + idea.converted_task_id + '</strong></div><a class="ws-btn ws-btn-ghost" href="/org/' + state.orgId + '/scheduler">Open Scheduler</a></div>'
        : '';
    }
    const archive = $('idea-archive');
    if (archive) archive.hidden = isNew || idea.status === 'archived';
    const createContent = $('idea-create-content');
    if (createContent) createContent.disabled = isNew;
    const save = $('idea-save');
    if (save) save.textContent = isNew ? 'Create idea' : 'Save changes';
  }

  function openIdea(id, mode, stage) {
    const idea = id == null ? null : state.ideas.find((item) => String(item.id) === String(id));
    if (id != null && !idea) return;
    fillDrawer(idea, mode || 'edit', stage);
    const drawer = $('idea-drawer');
    if (!drawer) return;
    drawer.classList.add('open');
    drawer.setAttribute('aria-hidden', 'false');
    syncBodyLock();
    if (!idea) setTimeout(() => { const title = $('idea-title'); if (title) title.focus(); }, 80);
  }

  function closeIdeaDrawer() {
    const drawer = $('idea-drawer');
    if (!drawer) return;
    drawer.classList.remove('open');
    drawer.setAttribute('aria-hidden', 'true');
    state.currentId = null;
    syncBodyLock();
  }

  function drawerPayload() {
    return {
      title: ($('idea-title') || {}).value || '',
      description: ($('idea-description') || {}).value || '',
      status: ($('idea-status') || {}).value || 'idea',
      priority: ($('idea-priority') || {}).value || 'medium',
      pillar: ($('idea-pillar') || {}).value || '',
      platform_id: ($('idea-platform') || {}).value || null,
      format: ($('idea-format') || {}).value || '',
      target_date: ($('idea-target-date') || {}).value || '',
      target_audience: ($('idea-audience') || {}).value || '',
      campaign: ($('idea-campaign') || {}).value || '',
      objective: ($('idea-objective') || {}).value || '',
      content_angle: ($('idea-angle') || {}).value || '',
      tags: ($('idea-tags') || {}).value || '',
      notes: ($('idea-notes') || {}).value || '',
      review_notes: ($('idea-review-notes') || {}).value || ''
    };
  }

  async function saveIdea() {
    const payload = drawerPayload();
    const error = $('idea-form-error');
    if (!String(payload.title).trim()) {
      if (error) error.textContent = 'Add a title before saving.';
      const title = $('idea-title');
      if (title) title.focus();
      return;
    }
    const button = $('idea-save');
    if (button) { button.disabled = true; button.textContent = 'Saving…'; }
    try {
      const data = state.mode === 'new'
        ? await postJSON('/api/ideas', payload)
        : await postJSON('/api/ideas/' + state.currentId, payload);
      upsertIdea(data.idea);
      refreshPillarOptions();
      renderAll();
      closeIdeaDrawer();
      showToast(state.mode === 'new' ? 'Idea created' : 'Idea saved', 'success');
    } catch (err) {
      if (error) error.textContent = err.message || 'Could not save idea';
      if (button) { button.disabled = false; button.textContent = state.mode === 'new' ? 'Create idea' : 'Save changes'; }
    }
  }

  async function archiveIdea() {
    if (!state.currentId) return;
    try {
      const data = await postJSON('/api/ideas/' + state.currentId, { status: 'archived' });
      upsertIdea(data.idea);
      renderAll();
      closeIdeaDrawer();
      showToast('Idea archived', 'success');
    } catch (err) {
      showToast(err.message || 'Could not archive idea', 'error');
    }
  }

  function syncBodyLock() {
    const drawer = $('idea-drawer');
    const schedule = $('ideas-schedule-modal');
    const generate = $('ideas-generate-modal');
    const locked = (drawer && drawer.classList.contains('open')) ||
      (schedule && schedule.classList.contains('open')) ||
      (generate && generate.classList.contains('open'));
    document.body.classList.toggle('ws-drawer-open', Boolean(locked));
  }

  function openScheduleModal(id) {
    const idea = state.ideas.find((item) => String(item.id) === String(id));
    if (!idea) return;
    state.scheduleId = idea.id;
    const lead = $('ideas-schedule-lead');
    if (lead) lead.textContent = '"' + (idea.title || 'Untitled idea') + '" will become a content task. Add a date to place it on the calendar, or leave it empty for the Unscheduled backlog.';
    const platform = $('ideas-schedule-platform');
    if (platform) platform.value = idea.platform_id ? String(idea.platform_id) : (state.platforms[0] ? String(state.platforms[0].id) : '');
    const date = $('ideas-schedule-date');
    if (date) date.value = isoDay(idea.target_date);
    const time = $('ideas-schedule-time');
    if (time) time.value = '';
    const error = $('ideas-schedule-error');
    if (error) error.textContent = '';
    const modal = $('ideas-schedule-modal');
    if (modal) { modal.classList.add('open'); modal.setAttribute('aria-hidden', 'false'); syncBodyLock(); }
  }

  function closeScheduleModal() {
    const modal = $('ideas-schedule-modal');
    if (!modal) return;
    modal.classList.remove('open');
    modal.setAttribute('aria-hidden', 'true');
    state.scheduleId = null;
    syncBodyLock();
  }

  async function submitSchedule() {
    if (!state.scheduleId) return;
    const error = $('ideas-schedule-error');
    const button = $('ideas-schedule-submit');
    if (button) { button.disabled = true; button.textContent = 'Creating…'; }
    try {
      const data = await postJSON('/api/ideas/' + state.scheduleId + '/create-content', {
        platform_id: ($('ideas-schedule-platform') || {}).value || '',
        task_date: ($('ideas-schedule-date') || {}).value || '',
        best_time: ($('ideas-schedule-time') || {}).value || ''
      });
      upsertIdea(data.idea);
      renderAll();
      closeScheduleModal();
      closeIdeaDrawer();
      showToast(data.already ? 'Content task already linked' : 'Content task created', 'success');
    } catch (err) {
      if (error) error.textContent = err.message || 'Could not create content task';
      if (button) { button.disabled = false; button.textContent = 'Create content task'; }
    }
  }

  function openGenerateModal() {
    const modal = $('ideas-generate-modal');
    if (!modal) return;
    modal.classList.add('open');
    modal.setAttribute('aria-hidden', 'false');
    syncBodyLock();
    generateSuggestions();
  }

  function closeGenerateModal() {
    const modal = $('ideas-generate-modal');
    if (!modal) return;
    modal.classList.remove('open');
    modal.setAttribute('aria-hidden', 'true');
    syncBodyLock();
  }

  async function generateSuggestions() {
    const list = $('idea-suggestions');
    const error = $('ideas-generate-error');
    const button = $('ideas-regenerate');
    if (error) error.textContent = '';
    if (list) list.innerHTML = '<div class="ws-loading"><span class="ws-loading-dot"></span><span class="ws-loading-dot"></span><span class="ws-loading-dot"></span><span>Reading your knowledge signals…</span></div>';
    if (button) button.disabled = true;
    try {
      const data = await postJSON('/api/ideas/generate', { limit: 6 });
      const suggestions = Array.isArray(data.suggestions) ? data.suggestions : [];
      if (list) {
        list.innerHTML = suggestions.length ? suggestions.map((suggestion, index) => '' +
          '<article class="idea-suggestion" data-index="' + index + '">' +
            '<label class="idea-suggestion-check"><input type="checkbox" checked aria-label="Select suggestion"> </label>' +
            '<div class="idea-suggestion-main">' +
              '<input type="text" class="idea-suggestion-title" value="' + esc(suggestion.title) + '" aria-label="Suggestion title">' +
              '<p>' + esc(suggestion.description) + '</p>' +
              '<div class="idea-suggestion-meta"><span class="ws-chip">' + esc(sourceLabel(suggestion.source_kind)) + '</span>' +
                (suggestion.pillar ? '<span class="ws-chip">' + esc(suggestion.pillar) + '</span>' : '') +
                '<span class="ws-status ' + (suggestion.priority === 'high' ? 'level-high' : 'level-medium') + '">' + esc(suggestion.priority) + ' priority</span>' +
              '</div>' +
              '<p class="idea-suggestion-angle">' + esc(suggestion.content_angle) + '</p>' +
            '</div>' +
          '</article>'
        ).join('') : '<div class="ws-empty-state"><h3>No new drafts right now</h3><p>Add watch topics, save signals, or enrich the knowledge base, then try again.</p></div>';
        list.dataset.suggestions = JSON.stringify(suggestions);
      }
    } catch (err) {
      if (error) error.textContent = err.message || 'Could not generate ideas';
      if (list) list.innerHTML = '';
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function saveSuggestions() {
    const list = $('idea-suggestions');
    const error = $('ideas-generate-error');
    if (!list) return;
    let suggestions = [];
    try { suggestions = JSON.parse(list.dataset.suggestions || '[]'); } catch (err) { suggestions = []; }
    const selected = [];
    qsa('.idea-suggestion', list).forEach((card) => {
      const checkbox = card.querySelector('input[type="checkbox"]');
      if (!checkbox || !checkbox.checked) return;
      const suggestion = suggestions[Number(card.dataset.index)];
      const titleInput = card.querySelector('.idea-suggestion-title');
      if (suggestion && titleInput && titleInput.value.trim()) selected.push(Object.assign({}, suggestion, { title: titleInput.value.trim() }));
    });
    if (!selected.length) {
      if (error) error.textContent = 'Select at least one draft to add.';
      return;
    }
    const button = $('ideas-save-suggestions');
    if (button) { button.disabled = true; button.textContent = 'Adding…'; }
    let added = 0;
    try {
      for (const suggestion of selected) {
        const data = await postJSON('/api/ideas', Object.assign({}, suggestion, { status: 'idea' }));
        upsertIdea(data.idea);
        added += 1;
      }
      refreshPillarOptions();
      renderAll();
      closeGenerateModal();
      showToast(added + ' idea draft' + (added === 1 ? '' : 's') + ' added', 'success');
    } catch (err) {
      refreshPillarOptions();
      renderAll();
      if (error) error.textContent = err.message || 'Some drafts could not be saved';
      if (button) { button.disabled = false; button.textContent = 'Add selected'; }
    }
  }

  function setView(view) {
    state.view = view;
    qsa('[data-view]').forEach((button) => button.classList.toggle('active', button.dataset.view === view));
    const board = $('ideas-board-view');
    const list = $('ideas-list-view');
    const calendar = $('ideas-calendar-view');
    if (board) board.hidden = view !== 'board';
    if (list) list.hidden = view !== 'list';
    if (calendar) calendar.hidden = view !== 'calendar';
    if (view === 'list') renderList();
    if (view === 'calendar') renderCalendar();
  }

  function clearFilters() {
    state.query = '';
    state.pillar = '';
    state.priority = '';
    state.source = '';
    const values = { 'ideas-search': '', 'ideas-pillar-filter': '', 'ideas-priority-filter': '', 'ideas-source-filter': '' };
    Object.keys(values).forEach((id) => { const el = $(id); if (el) el.value = values[id]; });
    renderAll();
  }

  function changeCalendar(offset) {
    state.calendarDate = new Date(state.calendarDate.getFullYear(), state.calendarDate.getMonth() + offset, 1);
    renderCalendar();
  }

  function bind() {
    const search = $('ideas-search');
    if (search) search.addEventListener('input', () => { state.query = search.value; renderAll(); });
    const sort = $('ideas-sort');
    if (sort) sort.addEventListener('change', () => { state.sort = sort.value; renderAll(); });
    const pillar = $('ideas-pillar-filter');
    if (pillar) pillar.addEventListener('change', () => { state.pillar = pillar.value; renderAll(); });
    const priority = $('ideas-priority-filter');
    if (priority) priority.addEventListener('change', () => { state.priority = priority.value; renderAll(); });
    const source = $('ideas-source-filter');
    if (source) source.addEventListener('change', () => { state.source = source.value; renderAll(); });
    const clear = $('ideas-clear-filters');
    if (clear) clear.addEventListener('click', clearFilters);
    qsa('[data-view]').forEach((button) => button.addEventListener('click', () => setView(button.dataset.view)));
    const create = $('ideas-new');
    if (create) create.addEventListener('click', () => openIdea(null, 'new', 'idea'));
    const generate = $('ideas-generate');
    if (generate) generate.addEventListener('click', openGenerateModal);
    qsa('[data-generate-close]').forEach((el) => el.addEventListener('click', closeGenerateModal));
    const regenerate = $('ideas-regenerate');
    if (regenerate) regenerate.addEventListener('click', generateSuggestions);
    const saveSuggestionsBtn = $('ideas-save-suggestions');
    if (saveSuggestionsBtn) saveSuggestionsBtn.addEventListener('click', saveSuggestions);
    qsa('[data-idea-close]').forEach((el) => el.addEventListener('click', closeIdeaDrawer));
    const save = $('idea-save');
    if (save) save.addEventListener('click', saveIdea);
    const archive = $('idea-archive');
    if (archive) archive.addEventListener('click', archiveIdea);
    const createContent = $('idea-create-content');
    if (createContent) createContent.addEventListener('click', () => {
      if (state.mode === 'new' || !state.currentId) { showToast('Save the idea before creating content', 'error'); return; }
      openScheduleModal(state.currentId);
    });
    qsa('[data-schedule-close]').forEach((el) => el.addEventListener('click', closeScheduleModal));
    const scheduleSubmit = $('ideas-schedule-submit');
    if (scheduleSubmit) scheduleSubmit.addEventListener('click', submitSchedule);
    const prev = $('ideas-cal-prev');
    if (prev) prev.addEventListener('click', () => changeCalendar(-1));
    const next = $('ideas-cal-next');
    if (next) next.addEventListener('click', () => changeCalendar(1));
    const today = $('ideas-cal-today');
    if (today) today.addEventListener('click', () => { state.calendarDate = new Date(); renderCalendar(); });
    document.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape') return;
      if ($('ideas-schedule-modal') && $('ideas-schedule-modal').classList.contains('open')) closeScheduleModal();
      else if ($('ideas-generate-modal') && $('ideas-generate-modal').classList.contains('open')) closeGenerateModal();
      else closeIdeaDrawer();
    });
  }

  bind();
  renderAll();

  const params = new URLSearchParams(window.location.search);
  if (params.get('new') === '1') {
    openIdea(null, 'new', params.get('stage') || 'idea');
  } else if (params.get('idea')) {
    openIdea(params.get('idea'));
  } else if (params.get('generate') === '1') {
    openGenerateModal();
  }
})();
