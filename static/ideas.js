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
    calendarDate: new Date(),
    contentIdeaIds: [],
    contentPackage: null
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

  const MULTI_OPTIONS = {
    audience: [
      'Small business owners', 'Startup founders', 'SME decision-makers', 'Enterprise leaders',
      'Marketing managers', 'Brand managers', 'Content creators', 'Social media managers',
      'Operations managers', 'Customer support leaders', 'Sales teams', 'Product managers',
      'Project managers', 'Developers and engineers', 'IT leaders', 'Creative directors',
      'Designers', 'Hospitality owners', 'Hotel and guesthouse managers', 'Tourism operators',
      'Travel planners', 'Travel agents', 'Tour operators', 'Retail store owners',
      'Restaurant owners', 'E-commerce sellers', 'Print shop owners', 'Event planners',
      'Corporate clients', 'Agencies', 'Freelancers', 'Finance teams', 'HR and people teams',
      'Procurement teams', 'Existing clients', 'Prospective clients', 'Partners and resellers',
      'Investors and stakeholders', 'Local community', 'Students and early-career professionals',
      'Non-profit teams', 'Hospitality guests', 'General public'
    ],
    campaign: [
      'Brand awareness', 'Lead generation', 'Product launch', 'Service launch', 'Feature spotlight',
      'Seasonal promotion', 'Holiday campaign', 'Customer retention', 'Re-engagement',
      'Referral program', 'Community building', 'Event promotion', 'Webinar or workshop',
      'Case study series', 'Testimonial series', 'Behind the scenes', 'Hiring and employer brand',
      'Partnership announcement', 'Sustainability initiative', 'Thought leadership',
      'Sales enablement', 'Website relaunch', 'Newsletter series', 'Social proof series',
      'Local market expansion', 'New market entry', 'Customer education', 'Onboarding series',
      'Loyalty program', 'Reputation management', 'Print promotion', 'Open day',
      'Destination campaign', 'Guest experience', 'Familiarisation trip'
    ],
    objective: [
      'Build brand awareness', 'Generate qualified leads', 'Drive website traffic',
      'Increase engagement', 'Educate the audience', 'Build trust and credibility',
      'Position as an industry expert', 'Announce a launch', 'Generate sales',
      'Increase sign-ups', 'Drive event attendance', 'Grow followers', 'Nurture existing leads',
      'Retain customers', 'Reactivate lapsed customers', 'Encourage referrals',
      'Collect testimonials', 'Showcase customer results', 'Attract talent',
      'Support a partnership', 'Shape public perception', 'Address common objections',
      'Explain a complex topic', 'Promote a limited offer', 'Build community',
      'Increase newsletter subscribers', 'Drive downloads', 'Encourage user-generated content',
      'Support product adoption', 'Improve customer satisfaction'
    ],
    angle: [
      'How-to / tutorial', 'Step-by-step guide', 'Myth vs. reality', 'Before and after',
      'Problem and solution', 'Case study', 'Customer story', 'Behind the scenes',
      'Day in the life', 'Lessons learned', 'Common mistakes', 'Checklist', 'Quick tips',
      'Deep dive', 'Contrarian point of view', 'Expert interview', 'Founder point of view',
      'Data and stats breakdown', 'Trend analysis', 'Comparison', 'FAQ', 'Q&A',
      'Storytelling narrative', 'Listicle', 'Carousel explainer', 'Visual breakdown',
      'Infographic', 'Poll or question', 'Live session', 'Challenge series', 'Teaser',
      'Announcement', 'Recap', 'Roundup', 'Glossary explainer', 'Tool recommendation',
      'Template or resource', 'Predictions', 'Lessons from a failure', 'Client spotlight'
    ],
    tags: [
      'AI', 'Automation', 'Software', 'Web development', 'Mobile apps', 'Cloud',
      'Cybersecurity', 'Data', 'Analytics', 'Productivity', 'Operations', 'Customer service',
      'Marketing', 'Branding', 'Design', 'Content marketing', 'SEO', 'Social media',
      'Email marketing', 'Paid ads', 'Sales', 'Strategy', 'Leadership', 'Hiring', 'Finance',
      'Sustainability', 'Hospitality', 'Tourism', 'Travel', 'Retail', 'E-commerce',
      'Food and beverage', 'Local business', 'Startups', 'SMEs', 'Enterprise', 'Partnerships',
      'Customer stories', 'Case studies', 'Events', 'Webinars', 'Launches', 'Behind the scenes',
      'Tips', 'Tutorials', 'Trends', 'Research', 'Community', 'Announcements', 'Promotions',
      'Seasonal', 'Print production', 'Signage', 'Packaging', 'Accommodation', 'Bookings',
      'Itineraries', 'Destination marketing', 'Hospitality technology', 'Travel technology'
    ],
    pillar: [
      'SME Growth', 'Operations', 'Customer Experience', 'Product and Services',
      'Industry Insights', 'Behind the Scenes', 'Company Culture', 'Education and How-To',
      'Case Studies', 'News and Trends', 'Technology', 'AI and Automation', 'Marketing',
      'Brand and Design', 'Sales and Growth', 'Sustainability', 'Hospitality', 'Tourism',
      'Local Community', 'Events', 'Leadership', 'Finance', 'Security', 'Data and Analytics',
      'Partnerships', 'Customer Stories', 'Workplace', 'Innovation'
    ],
    format: [
      'Text post', 'Short caption', 'Long-form article', 'Carousel', 'Single image',
      'Image series', 'Infographic', 'Video', 'Short video / Reel', 'YouTube video',
      'Story', 'Poll', 'Question', 'Quote card', 'Meme', 'Newsletter', 'Email',
      'Blog post', 'Case study', 'Whitepaper', 'Guide / ebook', 'Checklist', 'Template',
      'Live stream', 'Webinar', 'Podcast episode', 'Press release', 'Event page',
      'Landing page', 'Thread', 'Comment / reply', 'Announcement', 'Recap', 'Roundup',
      'Tutorial'
    ]
  };

  const MULTI_CONFIG = {
    audience: { input: 'idea-audience', empty: 'Select audiences', search: 'Search audiences', custom: 'Add a custom audience' },
    campaign: { input: 'idea-campaign', empty: 'Select campaigns', search: 'Search campaigns', custom: 'Add a custom campaign' },
    objective: { input: 'idea-objective', empty: 'Select objectives', search: 'Search objectives', custom: 'Add a custom objective' },
    angle: { input: 'idea-angle', empty: 'Select creative angles', search: 'Search creative angles', custom: 'Add a custom angle' },
    tags: { input: 'idea-tags', empty: 'Select tags', search: 'Search tags', custom: 'Add a custom tag' },
    pillar: { input: 'idea-pillar', empty: 'Select pillars', search: 'Search pillars', custom: 'Add a custom pillar' },
    format: { input: 'idea-format', empty: 'Select formats', search: 'Search formats', custom: 'Add a custom format' }
  };

  const multiCustom = {
    audience: [], campaign: [], objective: [], angle: [], tags: [], pillar: [], format: []
  };

  MULTI_OPTIONS.pillar = Array.from(new Set([...(state.pillars || []), ...MULTI_OPTIONS.pillar])).filter(Boolean);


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

  function splitMulti(value) {
    return String(value == null ? '' : value)
      .split(/[\n,;]+/)
      .map((item) => item.trim())
      .filter(Boolean);
  }

  function joinMulti(values) {
    const seen = new Set();
    const out = [];
    values.forEach((value) => {
      const key = String(value || '').toLowerCase();
      if (value && !seen.has(key)) {
        seen.add(key);
        out.push(value);
      }
    });
    return out.join(', ');
  }

  function multiContainer(name) {
    return qsa('[data-multiselect]').find((el) => el.dataset.multiselect === name) || null;
  }

  function multiInput(name) {
    const config = MULTI_CONFIG[name];
    return config ? $(config.input) : null;
  }

  function multiValues(name) {
    const input = multiInput(name);
    return input ? splitMulti(input.value) : [];
  }

  function allMultiOptions(name) {
    const seen = new Set();
    const options = [];
    (MULTI_OPTIONS[name] || []).concat(multiCustom[name] || []).forEach((option) => {
      const key = String(option || '').toLowerCase();
      if (option && !seen.has(key)) {
        seen.add(key);
        options.push(option);
      }
    });
    return options;
  }

  function addCustomOptions(name, values) {
    const known = new Set(allMultiOptions(name).map((item) => item.toLowerCase()));
    values.forEach((value) => {
      const clean = String(value || '').replace(/[,;]+/g, ' ').trim();
      const key = clean.toLowerCase();
      if (clean && !known.has(key)) {
        multiCustom[name].push(clean);
        known.add(key);
      }
    });
  }

  function setMultiValues(name, value) {
    const input = multiInput(name);
    if (input) input.value = joinMulti(splitMulti(value));
    addCustomOptions(name, splitMulti(value));
    const container = multiContainer(name);
    if (container) renderMulti(container);
  }

  function updateMultiFromCheckboxes(container) {
    const name = container.dataset.multiselect;
    const checked = qsa('[data-multiselect-option]:checked', container).map((input) => input.value);
    const input = multiInput(name);
    if (input) input.value = joinMulti(checked);
    renderMultiChips(container);
    updateMultiLabel(container);
  }

  function renderMultiChips(container) {
    const name = container.dataset.multiselect;
    const host = container.querySelector('[data-multiselect-chips]');
    if (!host) return;
    host.innerHTML = multiValues(name).map((value) => (
      '<span class="idea-multiselect-chip">' + esc(value) +
        '<button type="button" data-multiselect-remove="' + esc(value) + '" aria-label="Remove ' + esc(value) + '">&times;</button>' +
      '</span>'
    )).join('');
  }

  function updateMultiLabel(container) {
    const name = container.dataset.multiselect;
    const config = MULTI_CONFIG[name] || {};
    const label = container.querySelector('[data-multiselect-label]');
    const values = multiValues(name);
    if (label) {
      label.textContent = values.length === 0
        ? (config.empty || 'Select options')
        : (values.length === 1 ? values[0] : values.length + ' selected');
    }
  }

  function renderMultiOptions(container) {
    const name = container.dataset.multiselect;
    const host = container.querySelector('[data-multiselect-options]');
    if (!host) return;
    const selected = new Set(multiValues(name).map((item) => item.toLowerCase()));
    host.innerHTML = allMultiOptions(name).map((option) => (
      '<label class="idea-multiselect-option">' +
        '<input type="checkbox" data-multiselect-option value="' + esc(option) + '"' + (selected.has(option.toLowerCase()) ? ' checked' : '') + '>' +
        '<span>' + esc(option) + '</span>' +
      '</label>'
    )).join('');
  }

  function filterMultiOptions(container, query) {
    const needle = norm(query);
    qsa('.idea-multiselect-option', container).forEach((option) => {
      option.hidden = Boolean(needle) && !norm(option.textContent).includes(needle);
    });
  }

  function renderMulti(container) {
    renderMultiOptions(container);
    renderMultiChips(container);
    updateMultiLabel(container);
    const search = container.querySelector('[data-multiselect-search]');
    if (search) filterMultiOptions(container, search.value);
  }

  function closeMultiPanels(except) {
    qsa('[data-multiselect]').forEach((container) => {
      if (container === except) return;
      const panel = container.querySelector('[data-multiselect-panel]');
      const toggle = container.querySelector('[data-multiselect-toggle]');
      if (panel) panel.hidden = true;
      if (toggle) toggle.setAttribute('aria-expanded', 'false');
    });
  }

  function initMultiSelects() {
    qsa('[data-multiselect]').forEach((container) => {
      const name = container.dataset.multiselect;
      const config = MULTI_CONFIG[name];
      if (!config) return;
      const toggle = container.querySelector('[data-multiselect-toggle]');
      const panel = container.querySelector('[data-multiselect-panel]');
      const search = container.querySelector('[data-multiselect-search]');
      const custom = container.querySelector('[data-multiselect-custom]');
      const add = container.querySelector('[data-multiselect-add]');
      const clear = container.querySelector('[data-multiselect-clear]');
      if (search) search.placeholder = config.search;
      if (custom) custom.placeholder = config.custom;
      if (toggle && panel) {
        toggle.addEventListener('click', () => {
          const opening = panel.hidden;
          closeMultiPanels(container);
          panel.hidden = !opening;
          toggle.setAttribute('aria-expanded', opening ? 'true' : 'false');
          if (opening && search) {
            search.value = '';
            filterMultiOptions(container, '');
            search.focus();
          }
        });
      }
      container.addEventListener('change', (event) => {
        if (event.target.matches('[data-multiselect-option]')) updateMultiFromCheckboxes(container);
      });
      container.addEventListener('click', (event) => {
        const remove = event.target.closest('[data-multiselect-remove]');
        if (!remove) return;
        const input = multiInput(name);
        const value = remove.dataset.multiselectRemove;
        if (input) input.value = joinMulti(multiValues(name).filter((item) => item !== value));
        renderMulti(container);
        event.preventDefault();
      });
      if (search) search.addEventListener('input', () => filterMultiOptions(container, search.value));
      if (add && custom) {
        const addCustom = () => {
          const value = String(custom.value || '').replace(/[,;]+/g, ' ').trim();
          if (!value) return;
          addCustomOptions(name, [value]);
          const input = multiInput(name);
          if (input) input.value = joinMulti(multiValues(name).concat([value]));
          custom.value = '';
          renderMulti(container);
        };
        add.addEventListener('click', addCustom);
        custom.addEventListener('keydown', (event) => {
          if (event.key === 'Enter') {
            event.preventDefault();
            addCustom();
          }
        });
      }
      if (clear) {
        clear.addEventListener('click', () => {
          const input = multiInput(name);
          if (input) input.value = '';
          renderMulti(container);
        });
      }
      setMultiValues(name, multiInput(name) ? multiInput(name).value : '');
    });
    document.addEventListener('click', (event) => {
      if (!event.target.closest('[data-multiselect]')) closeMultiPanels();
    });
  }

  function syncAllMultiSelects() {
    Object.keys(MULTI_CONFIG).forEach((name) => {
      const input = multiInput(name);
      const container = multiContainer(name);
      if (!container) return;
      addCustomOptions(name, splitMulti(input ? input.value : ''));
      renderMulti(container);
    });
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
      if (state.pillar && !splitMulti(idea.pillar).includes(state.pillar)) return false;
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
    const known = new Set(state.pillars || []);
    state.ideas.forEach((idea) => splitMulti(idea.pillar).forEach((pillar) => known.add(pillar)));
    state.pillars = Array.from(known).filter(Boolean).sort((a, b) => a.localeCompare(b));
    const select = $('ideas-pillar-filter');
    if (select) {
      const current = select.value;
      select.innerHTML = '<option value="">All pillars</option>' + state.pillars.map((pillar) => '<option value="' + esc(pillar) + '">' + esc(pillar) + '</option>').join('');
      select.value = state.pillars.includes(current) ? current : '';
      if (!select.value) state.pillar = '';
    }
    MULTI_OPTIONS.pillar = Array.from(new Set([...(MULTI_OPTIONS.pillar || []), ...state.pillars])).filter(Boolean);
    const container = multiContainer('pillar');
    if (container) renderMulti(container);
  }

  function cardHTML(idea) {
    const platform = platformName(idea);
    const date = idea.target_date ? formatDate(idea.target_date) : '';
    const linkedCount = Number(idea.linked_task_count || (idea.converted_task_id ? 1 : 0));
    const converted = linkedCount ? '<span class="idea-card-linked">' + linkedCount + ' linked task' + (linkedCount === 1 ? '' : 's') + '</span>' : '';
    const pillars = splitMulti(idea.pillar);
    const formats = splitMulti(idea.format);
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
          pillars.slice(0, 3).map((pillar) => '<span class="ws-chip">' + esc(pillar) + '</span>').join('') +
          (platform ? '<span class="ws-chip ws-chip-muted">' + esc(platform) + '</span>' : '') +
          formats.slice(0, 2).map((format) => '<span class="ws-chip ws-chip-muted">' + esc(format) + '</span>').join('') +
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
    syncAllMultiSelects();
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
      const linkedCount = idea ? Number(idea.linked_task_count || (idea.converted_task_id ? 1 : 0)) : 0;
      linked.innerHTML = !isNew && idea && linkedCount
        ? '<div class="idea-linked-box"><div><span>Linked content</span><strong>' + linkedCount + ' task' + (linkedCount === 1 ? '' : 's') + '</strong></div><a class="ws-btn ws-btn-ghost" href="/org/' + state.orgId + '/scheduler">Open Scheduler</a></div>'
        : '';
    }
    const archive = $('idea-archive');
    if (archive) archive.hidden = isNew || idea.status === 'archived';
    const createContent = $('idea-create-content');
    if (createContent) createContent.disabled = isNew;
    const generatePackage = $('idea-generate-package');
    if (generatePackage) generatePackage.disabled = isNew;
    const save = $('idea-save');
    if (save) {
      save.disabled = false;
      save.textContent = isNew ? 'Create idea' : 'Save changes';
    }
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
    const content = $('ideas-content-modal');
    const locked = (drawer && drawer.classList.contains('open')) ||
      (schedule && schedule.classList.contains('open')) ||
      (generate && generate.classList.contains('open')) ||
      (content && content.classList.contains('open'));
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

  function localIsoDate(value) {
    const dateObj = value || new Date();
    const year = dateObj.getFullYear();
    const month = String(dateObj.getMonth() + 1).padStart(2, '0');
    const day = String(dateObj.getDate()).padStart(2, '0');
    return year + '-' + month + '-' + day;
  }

  function addDaysIso(days) {
    const dateObj = new Date();
    dateObj.setDate(dateObj.getDate() + days);
    return localIsoDate(dateObj);
  }

  function isClockTime(value) {
    return /^([01]\d|2[0-3]):[0-5]\d$/.test(String(value || ''));
  }

  function contentIdeas() {
    return state.ideas.filter((idea) => idea.status !== 'archived');
  }

  function updateContentSelected() {
    const el = $('ideas-content-selected');
    if (el) el.textContent = state.contentIdeaIds.length + ' selected';
    const ideas = contentIdeas();
    const allSelected = ideas.length > 0 && ideas.every((idea) => state.contentIdeaIds.includes(Number(idea.id)));
    const selectAll = $('ideas-content-select-all');
    if (selectAll) selectAll.textContent = allSelected ? 'Clear' : 'Select all';
  }

  function renderContentIdeaList() {
    const host = $('ideas-content-idea-list');
    if (!host) return;
    const ideas = contentIdeas();
    host.innerHTML = ideas.length ? ideas.map((idea) => {
      const checked = state.contentIdeaIds.includes(Number(idea.id));
      const meta = [statusLabel(idea.status), idea.pillar, idea.target_date ? shortDate(idea.target_date) : ''].filter(Boolean).join(' · ');
      return '<label class="idea-content-idea">' +
        '<input type="checkbox" class="idea-content-idea-check" value="' + idea.id + '"' + (checked ? ' checked' : '') + '>' +
        '<span class="idea-content-idea-copy"><strong>' + esc(idea.title || 'Untitled idea') + '</strong><small>' + esc(meta) + '</small></span>' +
      '</label>';
    }).join('') : '<p class="ws-empty-copy">No ideas available. Create an idea first.</p>';
    qsa('.idea-content-idea-check', host).forEach((input) => {
      input.addEventListener('change', () => {
        const id = Number(input.value);
        if (input.checked) {
          if (!state.contentIdeaIds.includes(id)) state.contentIdeaIds.push(id);
        } else {
          state.contentIdeaIds = state.contentIdeaIds.filter((value) => value !== id);
        }
        updateContentSelected();
      });
    });
    updateContentSelected();
  }

  function renderContentPlatforms() {
    const host = $('ideas-content-platforms');
    if (!host) return;
    host.innerHTML = state.platforms.map((platform) => {
      const meta = [platform.format, platform.frequency, platform.best_time].filter(Boolean).join(' · ');
      return '<label class="idea-content-platform">' +
        '<input type="checkbox" class="idea-content-platform-check" value="' + platform.id + '" checked>' +
        '<span><strong>' + esc(platform.name) + '</strong><small>' + esc(meta) + '</small></span>' +
      '</label>';
    }).join('');
  }

  function syncContentPlatforms() {
    const auto = $('ideas-content-auto-platforms');
    const wrap = $('ideas-content-platforms-wrap');
    if (wrap) wrap.hidden = !auto || auto.checked;
  }

  function showContentSetup() {
    const setup = $('ideas-content-setup');
    const preview = $('ideas-content-preview');
    if (setup) setup.hidden = false;
    if (preview) preview.hidden = true;
    if ($('ideas-content-back')) $('ideas-content-back').hidden = true;
    if ($('ideas-content-generate')) $('ideas-content-generate').hidden = false;
    if ($('ideas-content-insert')) $('ideas-content-insert').hidden = true;
    const error = $('ideas-content-error');
    if (error) error.textContent = '';
  }

  function showContentPreview() {
    const setup = $('ideas-content-setup');
    const preview = $('ideas-content-preview');
    if (setup) setup.hidden = true;
    if (preview) preview.hidden = false;
    if ($('ideas-content-back')) $('ideas-content-back').hidden = false;
    if ($('ideas-content-generate')) $('ideas-content-generate').hidden = true;
    if ($('ideas-content-insert')) $('ideas-content-insert').hidden = false;
  }

  function openContentModal(ideaId) {
    const modal = $('ideas-content-modal');
    if (!modal) return;
    state.contentIdeaIds = ideaId ? [Number(ideaId)] : [];
    state.contentPackage = null;
    const today = localIsoDate();
    if ($('ideas-content-start')) $('ideas-content-start').value = today;
    if ($('ideas-content-end')) $('ideas-content-end').value = addDaysIso(27);
    if ($('ideas-content-max')) $('ideas-content-max').value = '1';
    if ($('ideas-content-max-platforms')) $('ideas-content-max-platforms').value = '6';
    if ($('ideas-content-auto-platforms')) $('ideas-content-auto-platforms').checked = true;
    if ($('ideas-content-auto-reschedule')) $('ideas-content-auto-reschedule').checked = true;
    const error = $('ideas-content-error');
    if (error) error.textContent = '';
    const previewError = $('ideas-content-preview-error');
    if (previewError) previewError.textContent = '';
    renderContentIdeaList();
    renderContentPlatforms();
    syncContentPlatforms();
    showContentSetup();
    modal.classList.add('open');
    modal.setAttribute('aria-hidden', 'false');
    syncBodyLock();
  }

  function closeContentModal() {
    const modal = $('ideas-content-modal');
    if (!modal) return;
    modal.classList.remove('open');
    modal.setAttribute('aria-hidden', 'true');
    state.contentPackage = null;
    syncBodyLock();
  }

  function pieceHTML(piece, index) {
    const content = esc(piece.content || piece.main_content || '');
    const title = esc(piece.content_title || piece.title || '');
    const dateValue = esc(piece.task_date || '');
    const timeValue = isClockTime(piece.best_time) ? esc(piece.best_time) : '';
    const warnings = Array.isArray(piece.warnings) ? piece.warnings.filter(Boolean) : [];
    if (piece.scheduling_conflict) warnings.push(piece.scheduling_conflict);
    const meta = [];
    if (piece.format) meta.push('<span class="ws-status level-muted">' + esc(piece.format) + '</span>');
    if (piece.hashtags) meta.push('<span class="ws-chip">' + esc(piece.hashtags) + '</span>');
    if (piece.media_concept) meta.push('<span>Media: ' + esc(piece.media_concept) + '</span>');
    if (warnings.length) meta.push('<span class="idea-content-warning">' + esc(warnings.join(' ')) + '</span>');
    return '<article class="idea-content-piece" data-index="' + index + '">' +
      '<header class="idea-content-piece-head">' +
        '<label class="idea-content-piece-include"><input type="checkbox" class="piece-include" checked> Include</label>' +
        '<span class="ws-chip">' + esc(piece.platform_name) + '</span>' +
        '<span class="ws-chip ws-chip-muted">' + esc(piece.idea_title) + '</span>' +
        '<button type="button" class="ws-text-link piece-regenerate" data-index="' + index + '">Regenerate</button>' +
      '</header>' +
      '<label class="ws-field"><span>Content title</span><input type="text" class="piece-title" value="' + title + '"></label>' +
      '<label class="ws-field"><span>Content</span><textarea class="piece-content" rows="8">' + content + '</textarea></label>' +
      '<div class="ws-form-grid">' +
        '<label class="ws-field"><span>Publish date</span><input type="date" class="piece-date" value="' + dateValue + '"></label>' +
        '<label class="ws-field"><span>Publish time</span><input type="time" class="piece-time" value="' + timeValue + '"></label>' +
      '</div>' +
      (meta.length ? '<div class="idea-content-piece-meta">' + meta.join('') + '</div>' : '') +
    '</article>';
  }

  function renderContentPreview() {
    const data = state.contentPackage;
    if (!data) return;
    const summary = $('ideas-content-summary');
    const piecesHost = $('ideas-content-pieces');
    const pieces = Array.isArray(data.pieces) ? data.pieces : [];
    const dates = pieces.map((piece) => piece.task_date).filter(Boolean).sort();
    if (summary) {
      const warnings = (data.warnings || []).slice();
      const conflicts = (data.conflicts || []).map((item) => (
        (item.platform || item.piece || 'Piece') + ': ' + (item.reason || 'conflict')
      ));
      const excluded = data.excluded_platforms || [];
      summary.innerHTML =
        '<div class="idea-content-summary-grid">' +
          '<div><span>Group</span><strong>' + esc(String(data.group_id || '').slice(0, 10)) + '</strong></div>' +
          '<div><span>Pieces</span><strong>' + pieces.length + '</strong></div>' +
          '<div><span>Window</span><strong>' + esc(dates[0] || '—') + ' → ' + esc(dates[dates.length - 1] || '—') + '</strong></div>' +
          '<div><span>Excluded</span><strong>' + excluded.length + '</strong></div>' +
        '</div>' +
        (warnings.length ? '<p class="idea-content-warning">' + esc(warnings.join(' ')) + '</p>' : '') +
        (conflicts.length ? '<p class="idea-content-warning">' + esc(conflicts.join(' · ')) + '</p>' : '') +
        (excluded.length ? '<p class="idea-content-excluded">Skipped: ' + excluded.map((item) => esc(item.platform || ('#' + item.platform_id)) + ' (' + esc(item.reason) + ')').join('; ') + '</p>' : '');
    }
    if (piecesHost) {
      piecesHost.innerHTML = pieces.map(pieceHTML).join('') || '<div class="ws-empty-state"><h3>No pieces generated</h3><p>Try a wider date range or different platforms.</p></div>';
      qsa('.piece-regenerate', piecesHost).forEach((button) => {
        button.addEventListener('click', () => regenerateContentPiece(Number(button.dataset.index)));
      });
    }
  }

  function syncContentPieces() {
    if (!state.contentPackage) return;
    qsa('.idea-content-piece').forEach((card) => {
      const index = Number(card.dataset.index);
      const piece = (state.contentPackage.pieces || [])[index];
      if (!piece) return;
      piece.include = Boolean(card.querySelector('.piece-include') && card.querySelector('.piece-include').checked);
      piece.content_title = (card.querySelector('.piece-title') || {}).value || '';
      piece.content = (card.querySelector('.piece-content') || {}).value || '';
      piece.task_date = (card.querySelector('.piece-date') || {}).value || '';
      piece.best_time = (card.querySelector('.piece-time') || {}).value || '';
    });
  }

  async function generateContentPackage() {
    const error = $('ideas-content-error');
    if (error) error.textContent = '';
    if (!state.contentIdeaIds.length) {
      if (error) error.textContent = 'Select at least one idea.';
      return;
    }
    const auto = $('ideas-content-auto-platforms') ? $('ideas-content-auto-platforms').checked : true;
    let platformIds = null;
    if (!auto) {
      platformIds = qsa('.idea-content-platform-check').filter((input) => input.checked).map((input) => Number(input.value));
      if (!platformIds.length) {
        if (error) error.textContent = 'Select at least one platform, or turn on auto-selection.';
        return;
      }
    }
    const payload = {
      idea_ids: state.contentIdeaIds.slice(),
      platform_ids: platformIds,
      start: ($('ideas-content-start') || {}).value || '',
      end: ($('ideas-content-end') || {}).value || '',
      max_per_day: Number(($('ideas-content-max') || {}).value || 1),
      max_platforms_per_idea: Number(($('ideas-content-max-platforms') || {}).value || 6)
    };
    const button = $('ideas-content-generate');
    if (button) { button.disabled = true; button.textContent = 'Generating…'; }
    try {
      const data = await postJSON('/api/ideas/generate-package', payload);
      state.contentPackage = data;
      (data.pieces || []).forEach((piece) => { piece.include = true; });
      renderContentPreview();
      showContentPreview();
      const previewError = $('ideas-content-preview-error');
      if (previewError) previewError.textContent = '';
    } catch (err) {
      if (error) error.textContent = err.message || 'Could not generate content.';
    } finally {
      if (button) { button.disabled = false; button.textContent = 'Generate preview'; }
    }
  }

  async function regenerateContentPiece(index) {
    const data = state.contentPackage;
    if (!data || !data.pieces || !data.pieces[index]) return;
    syncContentPieces();
    const existing = data.pieces[index];
    const previewError = $('ideas-content-preview-error');
    if (previewError) previewError.textContent = '';
    try {
      const result = await postJSON('/api/ideas/generate-piece', {
        idea_id: existing.idea_id,
        platform_id: existing.platform_id,
        content_group: data.group_id,
        variant: Date.now()
      });
      const fresh = result.piece || {};
      fresh.task_date = existing.task_date;
      fresh.best_time = existing.best_time;
      fresh.include = existing.include !== false;
      data.pieces[index] = fresh;
      renderContentPreview();
      showToast('Piece regenerated', 'success');
    } catch (err) {
      if (previewError) previewError.textContent = err.message || 'Could not regenerate this piece.';
    }
  }

  async function insertContentPackage() {
    const data = state.contentPackage;
    const previewError = $('ideas-content-preview-error');
    if (previewError) previewError.textContent = '';
    if (!data) return;
    syncContentPieces();
    const selected = (data.pieces || []).filter((piece) => piece.include !== false && String(piece.content || '').trim() && String(piece.task_date || '').trim());
    if (!selected.length) {
      if (previewError) previewError.textContent = 'Include at least one piece with a date and content.';
      return;
    }
    const button = $('ideas-content-insert');
    if (button) { button.disabled = true; button.textContent = 'Inserting…'; }
    try {
      const result = await postJSON('/api/ideas/insert-package', {
        group_id: data.group_id,
        pieces: selected,
        window_end: (data.window || {}).end || '',
        max_per_day: data.max_per_day || Number(($('ideas-content-max') || {}).value || 1),
        auto_reschedule: $('ideas-content-auto-reschedule') ? $('ideas-content-auto-reschedule').checked : true
      });
      const conflicts = result.conflicts || [];
      const moved = (result.inserted || []).filter((item) => item.moved);
      const notes = [];
      if (conflicts.length) {
        notes.push(conflicts.map((item) => (item.platform || item.piece || 'Piece') + ': ' + (item.reason || 'conflict')).join(' · '));
      }
      if (moved.length) {
        notes.push('Rescheduled: ' + moved.map((item) => item.platform + ' ' + item.original_date + ' → ' + item.task_date).join(' · '));
      }
      if (notes.length && previewError) previewError.textContent = notes.join(' · ');
      if (result.count) {
        showToast(result.count + ' content piece' + (result.count === 1 ? '' : 's') + ' inserted into the calendar', 'success');
        setTimeout(() => location.reload(), (conflicts.length || moved.length) ? 2600 : 900);
      } else if (!conflicts.length) {
        if (previewError) previewError.textContent = 'Nothing was inserted.';
      }
    } catch (err) {
      if (previewError) previewError.textContent = err.message || 'Could not insert content.';
    } finally {
      if (button) { button.disabled = false; button.textContent = 'Insert approved'; }
    }
  }

  function bind() {
    initMultiSelects();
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
    const contentButton = $('ideas-content');
    if (contentButton) contentButton.addEventListener('click', () => openContentModal());
    const generatePackage = $('idea-generate-package');
    if (generatePackage) generatePackage.addEventListener('click', () => {
      if (state.mode === 'new' || !state.currentId) { showToast('Save the idea before generating a package', 'error'); return; }
      openContentModal(state.currentId);
    });
    qsa('[data-content-close]').forEach((el) => el.addEventListener('click', closeContentModal));
    const selectAllIdeas = $('ideas-content-select-all');
    if (selectAllIdeas) selectAllIdeas.addEventListener('click', () => {
      const ideas = contentIdeas();
      const allSelected = ideas.length > 0 && ideas.every((idea) => state.contentIdeaIds.includes(Number(idea.id)));
      state.contentIdeaIds = allSelected ? [] : ideas.map((idea) => Number(idea.id));
      renderContentIdeaList();
    });
    const autoPlatforms = $('ideas-content-auto-platforms');
    if (autoPlatforms) autoPlatforms.addEventListener('change', syncContentPlatforms);
    const generateContent = $('ideas-content-generate');
    if (generateContent) generateContent.addEventListener('click', generateContentPackage);
    const insertContent = $('ideas-content-insert');
    if (insertContent) insertContent.addEventListener('click', insertContentPackage);
    const backContent = $('ideas-content-back');
    if (backContent) backContent.addEventListener('click', showContentSetup);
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
      if ($('ideas-content-modal') && $('ideas-content-modal').classList.contains('open')) closeContentModal();
      else if ($('ideas-schedule-modal') && $('ideas-schedule-modal').classList.contains('open')) closeScheduleModal();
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
