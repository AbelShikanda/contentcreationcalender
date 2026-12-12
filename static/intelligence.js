(function () {
  'use strict';

  const node = document.getElementById('intel-data');
  if (!node) return;
  const config = JSON.parse(node.textContent || '{}');
  const state = {
    matches: Array.isArray(config.matches) ? config.matches : [],
    orgId: config.orgId,
    watchTopics: Array.isArray(config.watchTopics) ? config.watchTopics : [],
    metrics: config.metrics || {},
    tab: 'all',
    query: '',
    topic: '',
    range: 'all',
    selectedId: null,
    suggestions: []
  };

  const $ = (id) => document.getElementById(id);
  const qs = (selector, root) => (root || document).querySelector(selector);
  const qsa = (selector, root) => Array.from((root || document).querySelectorAll(selector));

  const IMPACT_LABELS = {
    regulatory_change: 'Regulatory change',
    competitive_development: 'Competitive development',
    customer_interest: 'Customer interest',
    opportunity: 'Market opportunity',
    general_information: 'General information'
  };

  const CATEGORY_ICONS = {
    technology: '<path d="M8 3v3M16 3v3M8 18v3M16 18v3M3 8h3M18 8h3M3 16h3M18 16h3"/><rect x="7" y="7" width="10" height="10" rx="2"/>',
    business: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    economy: '<path d="m3 17 5-5 4 3 7-8"/><path d="M14 7h5v5"/>',
    finance: '<circle cx="12" cy="12" r="8"/><path d="M12 7v10M15 9.5c-.7-.8-1.7-1.2-3-1.2-1.8 0-3 .8-3 2s1 1.8 3 2.2 3 1 3 2.2-1.2 2-3 2c-1.3 0-2.3-.4-3-1.2"/>',
    regulation: '<path d="M12 3v18M5 7h14M6 7l-3 6h6ZM18 7l-3 6h6Z"/><path d="M3 21h18"/>',
    innovation: '<path d="M9 18h6M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.2 1 2V17h6v-.3c0-.8.4-1.5 1-2A7 7 0 0 0 12 2Z"/>',
    default: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l2.5 2"/>'
  };

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[ch]);
  }

  function norm(value) {
    return String(value == null ? '' : value).toLowerCase().trim();
  }

  function safeUrl(value) {
    try {
      const url = new URL(String(value || ''));
      return (url.protocol === 'http:' || url.protocol === 'https:') ? url.href : '';
    } catch (err) {
      return '';
    }
  }

  function safeDate(value) {
    if (!value) return null;
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function formatDate(value) {
    const date = safeDate(value);
    if (!date) return value || 'Unknown date';
    return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  }

  function daysAgo(value) {
    const date = safeDate(value);
    if (!date) return null;
    return Math.floor((Date.now() - date.getTime()) / 86400000);
  }

  function levelClass(level) {
    if (level === 'high') return 'level-high';
    if (level === 'medium') return 'level-medium';
    if (level === 'low') return 'level-low';
    return 'level-muted';
  }

  function levelLabel(level) {
    return level === 'not_relevant' ? 'Low signal' : String(level || 'signal').replace(/_/g, ' ');
  }

  function labelize(value) {
    const text = String(value || '').replace(/_/g, ' ').trim();
    return text ? text.charAt(0).toUpperCase() + text.slice(1) : 'Other';
  }

  function categoryIcon(category) {
    return CATEGORY_ICONS[norm(category)] || CATEGORY_ICONS.default;
  }

  function keywords(match) {
    return String(match.matched_keywords || '')
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean)
      .slice(0, 5);
  }

  function isDismissed(match) { return Boolean(match.dismissed_at); }
  function isSaved(match) { return Boolean(match.saved_at) && !isDismissed(match); }
  function isReviewed(match) {
    return !isDismissed(match) && Boolean(match.reviewed_at || ['accepted', 'reviewed', 'rejected'].includes(match.review_status));
  }
  function isOpportunity(match) { return Boolean(match.content_idea_id || match.content_opportunity); }

  function recalcMetrics() {
    const active = state.matches.filter((match) => !isDismissed(match));
    state.metrics.total = active.length;
    state.metrics.high = active.filter((match) => match.relevance_level === 'high').length;
    state.metrics.pending = active.filter((match) => (match.review_status || 'pending') === 'pending').length;
    state.metrics.saved = active.filter(isSaved).length;
    state.metrics.converted = state.matches.filter((match) => Boolean(match.content_idea_id)).length;
    state.metrics.dismissed = state.matches.filter(isDismissed).length;
    state.metrics.reviewed = active.filter(isReviewed).length;
  }

  function updateMetrics() {
    const values = {
      'metric-total': state.metrics.total,
      'metric-high': state.metrics.high,
      'metric-pending': state.metrics.pending,
      'metric-saved': state.metrics.saved,
      'metric-converted': state.metrics.converted
    };
    Object.keys(values).forEach((id) => {
      const el = $(id);
      if (el) el.textContent = values[id];
    });
  }

  function tabMatches(tab) {
    if (tab === 'dismissed') return state.matches.filter(isDismissed);
    const active = state.matches.filter((match) => !isDismissed(match));
    if (tab === 'high') return active.filter((match) => match.relevance_level === 'high');
    if (tab === 'opportunity') return active.filter(isOpportunity);
    if (tab === 'saved') return active.filter(isSaved);
    if (tab === 'reviewed') return active.filter(isReviewed);
    return active;
  }

  function updateTabCounts() {
    const counts = {
      all: tabMatches('all').length,
      high: tabMatches('high').length,
      opportunity: tabMatches('opportunity').length,
      saved: tabMatches('saved').length,
      reviewed: tabMatches('reviewed').length,
      dismissed: tabMatches('dismissed').length
    };
    Object.keys(counts).forEach((key) => {
      const el = qs('[data-count="' + key + '"]');
      if (el) el.textContent = counts[key];
    });
  }

  function matchesRange(match) {
    if (state.range === 'all') return true;
    const days = daysAgo(match.published_at || match.discovered_at || match.event_date);
    if (days === null) return true;
    return days <= Number(state.range);
  }

  function matchesTopic(match) {
    if (!state.topic) return true;
    const topic = norm(state.topic);
    const haystack = norm([
      match.title, match.description, match.category, match.matched_keywords, match.impact_type
    ].join(' '));
    if (haystack.includes(topic)) return true;
    const watch = state.watchTopics.find((item) => norm(item.topic) === topic);
    if (!watch) return false;
    return String(watch.keywords || '')
      .split(',')
      .map(norm)
      .filter(Boolean)
      .some((keyword) => haystack.includes(keyword));
  }

  function matchesQuery(match) {
    if (!state.query) return true;
    const text = norm([
      match.title, match.description, match.category, match.source_name,
      match.match_reason, match.matched_keywords, match.impact_type
    ].join(' '));
    return text.includes(norm(state.query));
  }

  function visibleMatches() {
    return tabMatches(state.tab)
      .filter((match) => matchesRange(match) && matchesTopic(match) && matchesQuery(match))
      .sort((a, b) => {
        const score = (b.relevance_score || 0) - (a.relevance_score || 0);
        if (score !== 0) return score;
        return (safeDate(b.published_at) || new Date(0)) - (safeDate(a.published_at) || new Date(0));
      });
  }

  function scoreRing(value) {
    const score = Math.max(0, Math.min(100, Math.round(Number(value) || 0)));
    const color = score >= 70 ? 'var(--danger)' : score >= 40 ? 'var(--warning)' : 'var(--accent-2)';
    return '<span class="intel-score" style="--score:' + score + ';--score-color:' + color + '"><span>' + score + '</span></span>';
  }

  function cardActions(match) {
    const saved = isSaved(match);
    const idea = Boolean(match.content_idea_id);
    const dismissed = isDismissed(match);
    return '' +
      '<div class="intel-card-actions">' +
        (dismissed
          ? '<button type="button" class="ws-btn ws-btn-ghost" data-action="restore" data-id="' + match.id + '">Restore</button>'
          : '<button type="button" class="ws-btn ws-btn-ghost" data-action="save" data-id="' + match.id + '">' + (saved ? 'Unsave' : 'Save') + '</button>' +
            '<button type="button" class="ws-btn ws-btn-ghost" data-action="idea" data-id="' + match.id + '"' + (idea ? ' disabled' : '') + '>' + (idea ? 'Idea created' : 'Create idea') + '</button>' +
            '<button type="button" class="ws-icon-btn ws-icon-btn-danger" data-action="dismiss" data-id="' + match.id + '" title="Dismiss signal" aria-label="Dismiss signal">' +
              '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="m6 6 12 12M18 6 6 18"/></svg>' +
            '</button>') +
      '</div>';
  }

  function feedCard(match) {
    const chips = keywords(match).map((keyword) => '<span class="ws-chip">' + esc(keyword) + '</span>').join('');
    const reason = match.match_reason ? '<p class="intel-card-reason">' + esc(match.match_reason) + '</p>' : '';
    const aiBadge = match.llm_summary ? '<span class="intel-ai-badge">AI</span>' : '';
    const description = match.llm_summary || match.description || '';
    const ideaBanner = match.content_idea_id
      ? '<span class="intel-converted"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m5 13 4 4L19 7"/></svg> Idea linked</span>'
      : '';
    return '' +
      '<article class="intel-card ' + (isDismissed(match) ? 'is-dismissed' : '') + '" data-id="' + match.id + '">' +
        '<div class="intel-card-hit" data-open="' + match.id + '" tabindex="0" role="button" aria-label="Open ' + esc(match.title) + '">' +
          '<div class="intel-category-icon ' + levelClass(match.relevance_level) + '">' +
            '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + categoryIcon(match.category) + '</svg>' +
          '</div>' +
          '<div class="intel-card-copy">' +
            '<div class="intel-card-top">' +
              '<span class="ws-status ' + levelClass(match.relevance_level) + '">' + esc(levelLabel(match.relevance_level)) + '</span>' +
              aiBadge +
              '<span class="intel-card-source">' + esc(match.source_name || 'Unknown source') + '</span>' +
              '<span class="intel-card-dot"></span>' +
              '<span class="intel-card-date">' + esc(formatDate(match.published_at)) + '</span>' +
              ideaBanner +
            '</div>' +
            '<h3>' + esc(match.title || 'Untitled signal') + '</h3>' +
            '<p class="intel-card-description">' + esc(description.slice(0, 260)) + '</p>' +
            reason +
            (chips ? '<div class="ws-chip-row">' + chips + '</div>' : '') +
          '</div>' +
          '<div class="intel-card-aside">' +
            scoreRing(match.relevance_score) +
            '<span class="intel-impact">' + esc(IMPACT_LABELS[match.impact_type] || 'General signal') + '</span>' +
          '</div>' +
        '</div>' +
        '<div class="intel-card-foot">' +
          '<span class="intel-review-state">' + esc(String(match.review_status || 'pending').replace(/-/g, ' ')) + '</span>' +
          cardActions(match) +
        '</div>' +
      '</article>';
  }

  function emptyFeed() {
    const hasMatches = state.matches.length > 0;
    return '' +
      '<div class="ws-empty-state">' +
        '<span class="ws-empty-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.2-3.2"/></svg></span>' +
        '<h3>' + (hasMatches ? 'No signals match these filters' : 'No intelligence signals yet') + '</h3>' +
        '<p>' + (hasMatches ? 'Try a different tab, watch topic, or search phrase.' : 'Collect global developments, then run relevance matching to build the feed for this organization.') + '</p>' +
        (hasMatches ? '<button type="button" class="ws-btn ws-btn-ghost" id="intel-clear-empty">Clear filters</button>' : '<button type="button" class="ws-btn ws-btn-primary" id="intel-empty-match">Run relevance matching</button>') +
      '</div>';
  }

  function renderFeed() {
    const results = visibleMatches();
    const feed = $('intel-feed');
    if (!feed) return;
    feed.innerHTML = results.length ? results.map(feedCard).join('') : emptyFeed();
    const count = $('intel-result-count');
    if (count) {
      count.textContent = results.length + ' of ' + tabMatches(state.tab).length + ' signals';
    }
    const clear = $('intel-clear-empty');
    if (clear) clear.addEventListener('click', clearFilters);
    const emptyMatch = $('intel-empty-match');
    if (emptyMatch) emptyMatch.addEventListener('click', runMatching);
  }

  function renderSidebar() {
    const active = state.matches.filter((match) => !isDismissed(match));
    const mix = {};
    const sources = {};
    active.forEach((match) => {
      const category = match.category || IMPACT_LABELS[match.impact_type] || 'Other';
      mix[category] = (mix[category] || 0) + 1;
      const source = match.source_name || 'Unknown';
      sources[source] = (sources[source] || 0) + 1;
    });
    const mixEntries = Object.entries(mix).sort((a, b) => b[1] - a[1]).slice(0, 5);
    const mixMax = mixEntries.length ? mixEntries[0][1] : 1;
    const mixEl = $('intel-mix');
    if (mixEl) {
      mixEl.innerHTML = mixEntries.length
        ? mixEntries.map(([name, count]) => '' +
            '<div class="ws-mix-row"><div><span>' + esc(labelize(name)) + '</span><strong>' + count + '</strong></div>' +
            '<span class="ws-mix-bar"><span style="width:' + Math.max(8, Math.round((count / mixMax) * 100)) + '%"></span></span></div>'
          ).join('')
        : '<p class="ws-empty-copy">Signal composition appears after matching.</p>';
    }
    const sourceEntries = Object.entries(sources).sort((a, b) => b[1] - a[1]).slice(0, 5);
    const sourceEl = $('intel-sources');
    if (sourceEl) {
      sourceEl.innerHTML = sourceEntries.length
        ? sourceEntries.map(([name, count]) => '' +
            '<div class="ws-source-row"><span class="ws-source-avatar">' + esc(String(name).charAt(0).toUpperCase()) + '</span>' +
            '<span><strong>' + esc(name) + '</strong><small>' + count + ' signal' + (count === 1 ? '' : 's') + '</small></span></div>'
          ).join('')
        : '<p class="ws-empty-copy">No sources yet.</p>';
    }
    const queue = active
      .filter((match) => !isOpportunity(match) && (match.relevance_level === 'high' || match.relevance_level === 'medium'))
      .sort((a, b) => (b.relevance_score || 0) - (a.relevance_score || 0))
      .slice(0, 4);
    const queueEl = $('intel-queue');
    if (queueEl) {
      queueEl.innerHTML = queue.length
        ? queue.map((match) => '' +
            '<button type="button" class="ws-queue-item" data-open="' + match.id + '">' +
              '<span class="ws-queue-score">' + Math.round(match.relevance_score || 0) + '</span>' +
              '<span><strong>' + esc(match.title || 'Untitled') + '</strong><small>' + esc(match.source_name || 'Source') + '</small></span>' +
            '</button>'
          ).join('')
        : '<p class="ws-empty-copy">No unassigned opportunities. Convert a signal or run matching to refresh.</p>';
    }
    qsa('.ws-watch-item').forEach((button) => {
      button.classList.toggle('active', norm(button.dataset.topic) === norm(state.topic));
    });
  }

  function renderAll() {
    recalcMetrics();
    updateMetrics();
    updateTabCounts();
    renderFeed();
    renderSidebar();
    if (state.selectedId) populateDrawer(state.selectedId);
  }

  function selectedMatch() {
    return state.matches.find((match) => String(match.id) === String(state.selectedId));
  }

  function populateDrawer(id) {
    const match = state.matches.find((item) => String(item.id) === String(id));
    if (!match) return;
    state.selectedId = match.id;
    const title = $('intel-drawer-title');
    const kicker = $('intel-drawer-kicker');
    if (title) title.textContent = match.title || 'Untitled signal';
    if (kicker) kicker.textContent = String(match.category || 'Signal').replace(/_/g, ' ') + ' · ' + (match.source_name || 'Source');
    const meta = $('intel-detail-meta');
    if (meta) {
      meta.innerHTML = '' +
        '<span class="ws-status ' + levelClass(match.relevance_level) + '">' + esc(levelLabel(match.relevance_level)) + '</span>' +
        '<span class="ws-chip">Score ' + Math.round(match.relevance_score || 0) + '</span>' +
        (isSaved(match) ? '<span class="ws-status level-cyan">Saved</span>' : '') +
        (isOpportunity(match) ? '<span class="ws-status level-green">Idea linked</span>' : '') +
        (isDismissed(match) ? '<span class="ws-status level-muted">Dismissed</span>' : '');
    }
    const description = $('intel-detail-description');
    if (description) description.textContent = match.description || 'No description supplied.';
    const reason = $('intel-detail-reason');
    if (reason) reason.textContent = match.match_reason || 'No relevance explanation is available for this signal.';
    const aiBlock = $('intel-ai-block');
    if (aiBlock) {
      const hasAi = Boolean(match.llm_analysis || match.llm_summary || match.llm_angle);
      aiBlock.hidden = !hasAi;
      const relevance = $('intel-ai-relevance');
      if (relevance) {
        relevance.textContent = match.llm_relevance
          ? 'AI ' + Math.round(match.llm_relevance) + '%' + (match.llm_level ? ' · ' + labelize(match.llm_level) : '')
          : '';
      }
      const analysis = $('intel-ai-analysis');
      if (analysis) analysis.textContent = match.llm_analysis || match.llm_summary || '';
      const angle = $('intel-ai-angle');
      if (angle) angle.textContent = match.llm_angle ? 'Angle: ' + match.llm_angle : '';
    }
    const aiStatus = $('intel-ai-status');
    if (aiStatus) aiStatus.textContent = '';
    const keywordRow = $('intel-detail-keywords');
    if (keywordRow) {
      keywordRow.innerHTML = keywords(match).map((keyword) => '<span class="ws-chip">' + esc(keyword) + '</span>').join('') || '<span class="ws-empty-copy">No matched keywords.</span>';
    }
    const source = $('intel-detail-source');
    if (source) source.textContent = match.source_name || 'Unknown source';
    const date = $('intel-detail-date');
    if (date) date.textContent = formatDate(match.published_at);
    const impact = $('intel-detail-impact');
    if (impact) impact.textContent = IMPACT_LABELS[match.impact_type] || 'General signal';
    const status = $('intel-detail-status');
    if (status) status.textContent = String(match.review_status || 'pending').replace(/-/g, ' ');
    const trace = $('intel-source-trace');
    const sourceUrl = safeUrl(match.source_url);
    if (trace) {
      trace.innerHTML = sourceUrl
        ? '<a class="ws-source-link" href="' + esc(sourceUrl) + '" target="_blank" rel="noopener noreferrer"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 3h7v7M10 14 21 3M21 14v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h6"/></svg> Open original source</a>'
        : '<span class="ws-empty-copy">No source URL was supplied.</span>';
    }
    const ideaTitle = $('intel-idea-title');
    if (ideaTitle) ideaTitle.value = match.content_idea_id ? '' : ('Idea: ' + (match.title || 'Untitled signal')).slice(0, 160);
    const ideaPillar = $('intel-idea-pillar');
    if (ideaPillar) ideaPillar.value = match.category ? String(match.category).replace(/_/g, ' ') : '';
    const ideaPriority = $('intel-idea-priority');
    if (ideaPriority) ideaPriority.value = (match.relevance_score || 0) >= 70 ? 'high' : 'medium';
    const ideaNotes = $('intel-idea-notes');
    if (ideaNotes) ideaNotes.value = '';
    const ideaError = $('intel-idea-error');
    if (ideaError) ideaError.textContent = '';
    const saveBtn = $('intel-action-save');
    if (saveBtn) saveBtn.textContent = isSaved(match) ? 'Remove saved' : 'Save signal';
    const dismissBtn = $('intel-action-dismiss');
    if (dismissBtn) dismissBtn.textContent = isDismissed(match) ? 'Restore' : 'Dismiss';
    const reviewBtn = $('intel-action-review');
    if (reviewBtn) reviewBtn.disabled = isDismissed(match);
    const createBtn = $('intel-create-idea');
    if (createBtn) {
      createBtn.disabled = Boolean(match.content_idea_id);
      createBtn.textContent = match.content_idea_id ? 'Idea already created' : 'Create idea';
    }
    const form = $('intel-idea-form');
    if (form) form.hidden = Boolean(match.content_idea_id);
    if (sourceUrl && trace) {
      const link = qs('.ws-source-link', trace);
      if (link) link.href = sourceUrl;
    }
  }

  function openDrawer(id, focusIdea) {
    populateDrawer(id);
    const drawer = $('intel-drawer');
    if (!drawer) return;
    drawer.classList.add('open');
    drawer.setAttribute('aria-hidden', 'false');
    document.body.classList.add('ws-drawer-open');
    if (focusIdea) {
      setTimeout(() => {
        const input = $('intel-idea-title');
        if (input && !input.closest('form').hidden) input.focus();
      }, 80);
    }
  }

  function closeDrawer() {
    const drawer = $('intel-drawer');
    if (!drawer) return;
    drawer.classList.remove('open');
    drawer.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('ws-drawer-open');
    state.selectedId = null;
  }

  async function postJSON(url, payload) {
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload || {})
    });
    let data = {};
    try { data = await response.json(); } catch (err) { data = {}; }
    if (!response.ok || data.ok === false) {
      throw new Error(data.error || 'Request failed');
    }
    return data;
  }

  function applyActionResponse(id, result) {
    const match = state.matches.find((item) => String(item.id) === String(id));
    if (!match) return;
    if ('saved_at' in result) match.saved_at = result.saved_at;
    if ('dismissed_at' in result) match.dismissed_at = result.dismissed_at;
    if ('review_status' in result) match.review_status = result.review_status;
    if (result.action === 'mark_reviewed') match.reviewed_at = new Date().toISOString();
  }

  async function runAction(id, action) {
    try {
      const result = await postJSON('/api/matches/' + id + '/action', { action: action });
      applyActionResponse(id, result);
      renderAll();
      if (action === 'dismiss') {
        if (String(state.selectedId) === String(id)) closeDrawer();
        showToast('Signal dismissed', 'success');
      } else if (action === 'restore') {
        showToast('Signal restored', 'success');
      } else if (action === 'save') {
        showToast('Signal saved', 'success');
      } else if (action === 'unsave') {
        showToast('Signal removed from saved', 'success');
      } else if (action === 'mark_reviewed') {
        showToast('Signal marked reviewed', 'success');
      }
    } catch (err) {
      showToast(err.message || 'Could not update signal', 'error');
    }
  }

  async function createIdea() {
    const match = selectedMatch();
    if (!match) return;
    const titleInput = $('intel-idea-title');
    const title = titleInput ? titleInput.value.trim() : '';
    if (!title) {
      const error = $('intel-idea-error');
      if (error) error.textContent = 'Add a title before creating the idea.';
      if (titleInput) titleInput.focus();
      return;
    }
    const button = $('intel-create-idea');
    if (button) { button.disabled = true; button.textContent = 'Creating…'; }
    try {
      const data = await postJSON('/api/matches/' + match.id + '/create-idea', {
        title: title,
        pillar: ($('intel-idea-pillar') || {}).value || '',
        priority: ($('intel-idea-priority') || {}).value || 'medium',
        notes: ($('intel-idea-notes') || {}).value || ''
      });
      match.content_idea_id = data.idea_id;
      match.content_opportunity = 1;
      match.review_status = 'accepted';
      match.saved_at = match.saved_at || new Date().toISOString();
      renderAll();
      showToast('Idea created from signal', 'success');
    } catch (err) {
      const error = $('intel-idea-error');
      if (error) error.textContent = err.message || 'Could not create idea';
      if (button) { button.disabled = false; button.textContent = 'Create idea'; }
    }
  }

  function clearFilters() {
    state.query = '';
    state.topic = '';
    state.range = 'all';
    const search = $('intel-search');
    if (search) search.value = '';
    const topic = $('intel-topic-filter');
    if (topic) topic.value = '';
    const range = $('intel-range');
    if (range) range.value = 'all';
    renderAll();
  }

  async function runMatching() {
    const button = $('intel-match');
    if (!button) return;
    const original = button.innerHTML;
    button.disabled = true;
    button.textContent = 'Matching…';
    try {
      const data = await postJSON('/api/orgs/' + state.orgId + '/intelligence/match', {});
      showToast('Matched ' + (data.matched || 0) + ' developments', 'success');
      setTimeout(() => window.location.reload(), 650);
    } catch (err) {
      showToast(err.message || 'Matching failed', 'error');
      button.disabled = false;
      button.innerHTML = original;
    }
  }

  async function collectSignals() {
    const button = $('intel-collect');
    if (!button) return;
    const original = button.innerHTML;
    button.disabled = true;
    button.textContent = 'Collecting…';
    try {
      const data = await postJSON('/api/intelligence/collect', {});
      showToast('Collected ' + (data.inserted || 0) + ' new items' + (data.errors ? ' (' + data.errors + ' errors)' : ''), data.errors ? 'error' : 'success');
      if (data.inserted) setTimeout(() => window.location.reload(), 900);
      else { button.disabled = false; button.innerHTML = original; }
    } catch (err) {
      showToast(err.message || 'Collection failed', 'error');
      button.disabled = false;
      button.innerHTML = original;
    }
  }

  async function runAiEnrich() {
    const button = $('intel-ai-enrich');
    if (!button) return;
    const original = button.textContent;
    button.disabled = true;
    button.textContent = 'Enriching…';
    try {
      const data = await postJSON('/api/orgs/' + state.orgId + '/intelligence/enrich', { limit: 15 });
      showToast('AI enriched ' + (data.updated || 0) + ' signals', 'success');
      if (data.updated) setTimeout(() => window.location.reload(), 700);
    } catch (err) {
      showToast(err.message || 'AI enrich failed', 'error');
    } finally {
      button.disabled = false;
      button.textContent = original;
    }
  }

  function renderBrief(content) {
    const panel = $('intel-brief-panel');
    const body = $('intel-brief-body');
    if (!panel || !body) return;
    body.textContent = content;
    panel.hidden = false;
    panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  async function runAiBrief() {
    const button = $('intel-ai-brief');
    if (!button) return;
    const original = button.textContent;
    button.disabled = true;
    button.textContent = 'Writing…';
    try {
      const data = await postJSON('/api/orgs/' + state.orgId + '/intelligence/brief', {});
      renderBrief((data.brief || {}).content || 'No brief content returned.');
      showToast('Market brief ready', 'success');
    } catch (err) {
      showToast(err.message || 'AI brief failed', 'error');
    } finally {
      button.disabled = false;
      button.textContent = original;
    }
  }

  async function suggestTopics() {
    const button = $('intel-suggest-topics');
    if (!button) return;
    button.disabled = true;
    try {
      const data = await postJSON('/api/orgs/' + state.orgId + '/intelligence/suggest-topics', { limit: 5 });
      state.suggestions = data.topics || [];
      const list = $('intel-watchlist');
      if (!list) return;
      const existing = qs('.intel-suggestion', list);
      if (existing) existing.remove();
      if (!state.suggestions.length) {
        showToast('No new topics suggested', 'info');
        return;
      }
      const wrap = document.createElement('div');
      wrap.className = 'intel-suggestion';
      wrap.innerHTML = '<span class="ws-eyebrow">AI suggestions</span>' +
        state.suggestions.map((topic, index) => '' +
          '<div class="intel-suggestion-row">' +
            '<span class="ws-watch-copy"><strong>' + esc(topic.topic) + '</strong><small>' + esc(topic.reason || topic.category || '') + '</small></span>' +
            '<button type="button" class="ws-btn ws-btn-ghost" data-accept-topic="' + index + '">Add</button>' +
          '</div>').join('');
      list.appendChild(wrap);
      showToast('Suggested ' + state.suggestions.length + ' topics', 'success');
    } catch (err) {
      showToast(err.message || 'Could not suggest topics', 'error');
    } finally {
      button.disabled = false;
    }
  }

  async function analyzeSelected() {
    const match = selectedMatch();
    const button = $('intel-analyze');
    if (!match || !button) return;
    const original = button.textContent;
    button.disabled = true;
    button.textContent = 'Analyzing…';
    const status = $('intel-ai-status');
    if (status) status.textContent = '';
    try {
      const data = await postJSON('/api/orgs/' + state.orgId + '/intelligence/analyze', { match_ids: [match.id] });
      const item = (data.items || [])[0];
      if (item) {
        match.llm_relevance = item.relevance;
        match.llm_level = item.level;
        match.llm_confidence = item.confidence;
        match.llm_analysis = item.analysis;
        match.llm_angle = item.angle;
      }
      renderAll();
      showToast('AI analysis complete', 'success');
    } catch (err) {
      if (status) status.textContent = err.message || 'Analysis failed';
      showToast(err.message || 'AI analysis failed', 'error');
    } finally {
      button.disabled = false;
      button.textContent = original;
    }
  }

  async function synthesizeOpportunities() {
    const button = $('intel-synthesize');
    if (!button) return;
    button.disabled = true;
    try {
      const data = await postJSON('/api/orgs/' + state.orgId + '/intelligence/opportunities/synthesize', { limit: 10 });
      showToast('Synthesized ' + (data.updated || 0) + ' opportunities', 'success');
    } catch (err) {
      showToast(err.message || 'Could not synthesize opportunities', 'error');
    } finally {
      button.disabled = false;
    }
  }

  function bind() {
    qsa('.ws-tab').forEach((tab) => {
      tab.addEventListener('click', () => {
        state.tab = tab.dataset.tab;
        qsa('.ws-tab').forEach((item) => {
          const active = item === tab;
          item.classList.toggle('active', active);
          item.setAttribute('aria-selected', String(active));
        });
        renderFeed();
      });
    });
    const search = $('intel-search');
    if (search) search.addEventListener('input', () => { state.query = search.value; renderFeed(); });
    const topic = $('intel-topic-filter');
    if (topic) topic.addEventListener('change', () => { state.topic = topic.value; renderAll(); });
    const range = $('intel-range');
    if (range) range.addEventListener('change', () => { state.range = range.value; renderFeed(); });
    const matchBtn = $('intel-match');
    if (matchBtn) matchBtn.addEventListener('click', runMatching);
    const collectBtn = $('intel-collect');
    if (collectBtn) collectBtn.addEventListener('click', collectSignals);
    const enrichBtn = $('intel-ai-enrich');
    if (enrichBtn) enrichBtn.addEventListener('click', runAiEnrich);
    const briefBtn = $('intel-ai-brief');
    if (briefBtn) briefBtn.addEventListener('click', runAiBrief);
    const briefClose = $('intel-brief-close');
    if (briefClose) briefClose.addEventListener('click', () => { const panel = $('intel-brief-panel'); if (panel) panel.hidden = true; });
    const briefCopy = $('intel-brief-copy');
    if (briefCopy) briefCopy.addEventListener('click', async () => {
      const body = $('intel-brief-body');
      if (!body) return;
      try {
        await navigator.clipboard.writeText(body.textContent || '');
        showToast('Brief copied', 'success');
      } catch (err) {
        showToast('Could not copy brief', 'error');
      }
    });
    const suggestBtn = $('intel-suggest-topics');
    if (suggestBtn) suggestBtn.addEventListener('click', suggestTopics);
    const analyzeBtn = $('intel-analyze');
    if (analyzeBtn) analyzeBtn.addEventListener('click', analyzeSelected);
    const synthBtn = $('intel-synthesize');
    if (synthBtn) synthBtn.addEventListener('click', synthesizeOpportunities);
    const watchlist = $('intel-watchlist');
    if (watchlist) watchlist.addEventListener('click', async (event) => {
      const accept = event.target.closest('[data-accept-topic]');
      if (!accept) return;
      const topic = state.suggestions[Number(accept.dataset.acceptTopic)];
      if (!topic) return;
      accept.disabled = true;
      try {
        await postJSON('/api/orgs/' + state.orgId + '/watch-topics', topic);
        const row = accept.closest('.intel-suggestion-row');
        if (row) row.remove();
        showToast('Watch topic added', 'success');
      } catch (err) {
        accept.disabled = false;
        showToast(err.message || 'Could not add topic', 'error');
      }
    });
    const feed = $('intel-feed');
    if (feed) {
      feed.addEventListener('click', (event) => {
        const action = event.target.closest('[data-action]');
        if (action) {
          event.stopPropagation();
          if (action.dataset.action === 'idea') openDrawer(action.dataset.id, true);
          else if (action.dataset.action === 'save') {
            const match = state.matches.find((m) => String(m.id) === String(action.dataset.id));
            runAction(action.dataset.id, match && isSaved(match) ? 'unsave' : 'save');
          }
          else if (action.dataset.action === 'dismiss') runAction(action.dataset.id, 'dismiss');
          else if (action.dataset.action === 'restore') runAction(action.dataset.id, 'restore');
          return;
        }
        const open = event.target.closest('[data-open]');
        if (open) openDrawer(open.dataset.open);
      });
      feed.addEventListener('keydown', (event) => {
        if ((event.key === 'Enter' || event.key === ' ') && event.target.matches('[data-open]')) {
          event.preventDefault();
          openDrawer(event.target.dataset.open);
        }
      });
    }
    const queue = $('intel-queue');
    if (queue) queue.addEventListener('click', (event) => {
      const item = event.target.closest('[data-open]');
      if (item) openDrawer(item.dataset.open);
    });
    qsa('.ws-watch-item').forEach((item) => item.addEventListener('click', () => {
      state.topic = norm(item.dataset.topic) === norm(state.topic) ? '' : item.dataset.topic;
      if (topic) topic.value = state.topic;
      renderAll();
    }));
    qsa('[data-close-drawer]').forEach((el) => el.addEventListener('click', closeDrawer));
    const save = $('intel-action-save');
    if (save) save.addEventListener('click', () => {
      const match = selectedMatch();
      if (match) runAction(match.id, isSaved(match) ? 'unsave' : 'save');
    });
    const review = $('intel-action-review');
    if (review) review.addEventListener('click', () => {
      const match = selectedMatch();
      if (match) runAction(match.id, 'mark_reviewed');
    });
    const dismiss = $('intel-action-dismiss');
    if (dismiss) dismiss.addEventListener('click', () => {
      const match = selectedMatch();
      if (match) runAction(match.id, isDismissed(match) ? 'restore' : 'dismiss');
    });
    const create = $('intel-create-idea');
    if (create) create.addEventListener('click', createIdea);
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') closeDrawer();
    });
  }

  bind();
  renderAll();

  const params = new URLSearchParams(window.location.search);
  if (params.get('match')) openDrawer(params.get('match'));
})();
