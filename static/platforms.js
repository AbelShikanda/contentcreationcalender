// Platforms workspace interactions.
(function () {
  'use strict';

  const app = document.getElementById('platforms-app');
  if (!app) return;

  const dataEl = document.getElementById('platforms-data');
  const configEl = document.getElementById('platforms-config');
  const platforms = dataEl ? JSON.parse(dataEl.textContent || '[]') : [];
  const config = configEl ? JSON.parse(configEl.textContent || '{}') : {};
  const platformMap = new Map();
  platforms.forEach(function (p) { platformMap.set(Number(p.id), p); });

  const state = {
    search: '',
    active: '',
    tier: '',
    frequency: '',
    view: 'grid',
    openId: null,
  };

  function $(id) { return document.getElementById(id); }

  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function cards() {
    return Array.prototype.slice.call(app.querySelectorAll('.platform-card'));
  }

  function cardFor(id) {
    return app.querySelector('.platform-card[data-platform-id="' + id + '"]');
  }

  // ---- Filters -----------------------------------------------------------
  function applyFilters() {
    const q = state.search.trim().toLowerCase();
    let visible = 0;

    app.querySelectorAll('.platform-tier-group').forEach(function (group) {
      let groupVisible = 0;
      group.querySelectorAll('.platform-card').forEach(function (card) {
        const name = (card.dataset.name || '').toLowerCase();
        const format = (card.dataset.format || '').toLowerCase();
        const frequency = card.dataset.frequency || '';
        const active = card.dataset.active;
        let match = true;
        if (q && (name.indexOf(q) === -1 && format.indexOf(q) === -1)) match = false;
        if (state.active !== '' && active !== state.active) match = false;
        if (state.tier !== '' && card.dataset.tierNum !== state.tier) match = false;
        if (state.frequency !== '' && frequency !== state.frequency) match = false;
        card.hidden = !match;
        if (match) { groupVisible += 1; visible += 1; }
      });
      group.hidden = groupVisible === 0;
      const countEl = group.querySelector('.platform-tier-count');
      if (countEl) {
        countEl.textContent = groupVisible + ' channel' + (groupVisible === 1 ? '' : 's');
      }
    });

    const resultEl = $('platform-result-count');
    if (resultEl) resultEl.textContent = visible + ' platform' + (visible === 1 ? '' : 's') + ' shown';
    const empty = $('platform-empty-state');
    if (empty) empty.hidden = visible !== 0;
  }

  function bindFilters() {
    const search = $('platform-search');
    if (search) search.addEventListener('input', function (e) { state.search = e.target.value; applyFilters(); });
    [['platform-active-filter', 'active'], ['platform-tier-filter', 'tier'],
     ['platform-frequency-filter', 'frequency']].forEach(function (pair) {
      const el = $(pair[0]);
      if (el) el.addEventListener('change', function () { state[pair[1]] = el.value; applyFilters(); });
    });
    const clear = $('platform-clear-filters');
    if (clear) {
      clear.addEventListener('click', function () {
        state.search = '';
        state.active = '';
        state.tier = '';
        state.frequency = '';
        ['platform-search', 'platform-active-filter', 'platform-tier-filter', 'platform-frequency-filter'].forEach(function (id) {
          const el = $(id);
          if (el) el.value = '';
        });
        applyFilters();
      });
    }
  }

  // ---- View switch + tier collapse --------------------------------------
  function bindViewSwitch() {
    app.querySelectorAll('[data-platform-view]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.view = btn.dataset.platformView;
        app.querySelectorAll('[data-platform-view]').forEach(function (b) {
          const on = b === btn;
          b.classList.toggle('active', on);
          b.setAttribute('aria-pressed', on ? 'true' : 'false');
        });
        const directory = $('platform-directory');
        if (directory) directory.classList.toggle('platform-list-view', state.view === 'list');
      });
    });
  }

  function bindTierGroups() {
    app.querySelectorAll('[data-tier-toggle]').forEach(function (head) {
      head.addEventListener('click', function () {
        const group = head.closest('.platform-tier-group');
        const body = group.querySelector('[data-tier-body]');
        const expanded = head.getAttribute('aria-expanded') === 'true';
        head.setAttribute('aria-expanded', expanded ? 'false' : 'true');
        group.classList.toggle('is-collapsed', expanded);
        if (body) body.hidden = expanded;
      });
    });
  }

  // ---- Metrics -----------------------------------------------------------
  function refreshKpis() {
    let active = 0;
    let tier1 = 0;
    cards().forEach(function (card) {
      if (card.dataset.active === '1') active += 1;
      if (card.dataset.tierNum === '1') tier1 += 1;
    });
    const total = cards().length;
    const set = function (key, value) {
      const el = app.querySelector('[data-platform-kpi="' + key + '"]');
      if (el) el.textContent = value;
    };
    set('total', total);
    set('active', active);
    set('paused', total - active);
    set('tier1', tier1);
    const hero = document.getElementById('platform-hero-active');
    if (hero) {
      hero.textContent = active + ' active channel' + (active === 1 ? '' : 's');
    }
  }

  // ---- Toggle / template -------------------------------------------------
  function updateCardState(id, isActive) {
    const card = cardFor(id);
    if (!card) return;
    card.dataset.active = isActive ? '1' : '0';
    card.classList.toggle('platform-inactive', !isActive);
    const stateEl = card.querySelector('[data-platform-state]');
    if (stateEl) {
      stateEl.textContent = isActive ? 'Active' : 'Paused';
      stateEl.classList.remove('level-green', 'level-muted');
      stateEl.classList.add(isActive ? 'level-green' : 'level-muted');
    }
    const toggle = card.querySelector('[data-platform-toggle]');
    if (toggle) toggle.textContent = isActive ? 'Pause' : 'Activate';
    if (state.openId === Number(id)) {
      updateDrawerState(isActive);
    }
    refreshKpis();
    applyFilters();
  }

  function togglePlatform(id, triggerBtn) {
    if (triggerBtn) { triggerBtn.disabled = true; }
    fetch('/api/platforms/' + id + '/toggle', { method: 'POST' })
      .then(function (r) {
        return r.json().then(function (data) { return { ok: r.ok, data: data }; });
      })
      .then(function (res) {
        if (!res.ok || res.data.error) {
          showToast(res.data.error || 'Could not update platform', 'error');
          return;
        }
        const active = !!res.data.active;
        const platform = platformMap.get(Number(id));
        if (platform) platform.active = active;
        updateCardState(id, active);
        showToast('Platform ' + (active ? 'activated' : 'paused'), 'success');
      })
      .catch(function () { showToast('Could not update platform — server unreachable', 'error'); })
      .finally(function () {
        if (triggerBtn) triggerBtn.disabled = false;
      });
  }

  function updateDrawerState(isActive) {
    const stateEl = $('platform-drawer-state');
    if (stateEl) {
      stateEl.textContent = isActive ? 'Active' : 'Paused';
      stateEl.classList.remove('level-green', 'level-muted');
      stateEl.classList.add(isActive ? 'level-green' : 'level-muted');
    }
    if ($('pd-active')) $('pd-active').textContent = isActive ? 'Active — included in schedules' : 'Paused — excluded from new tasks';
    const toggle = $('pd-toggle');
    if (toggle) toggle.textContent = isActive ? 'Pause channel' : 'Activate channel';
  }

  // ---- Detail drawer -----------------------------------------------------
  function openDrawer(id) {
    const platform = platformMap.get(Number(id));
    const drawer = $('platform-drawer');
    if (!platform || !drawer) return;
    state.openId = Number(id);

    if ($('platform-drawer-title')) $('platform-drawer-title').textContent = platform.name || 'Platform';
    if ($('platform-drawer-sub')) {
      $('platform-drawer-sub').textContent = [platform.format, platform.tier].filter(Boolean).join(' · ');
    }
    if ($('pd-name')) $('pd-name').textContent = platform.name || '—';
    if ($('pd-format')) $('pd-format').textContent = platform.format || '—';
    if ($('pd-tier')) $('pd-tier').textContent = platform.tier || '—';
    if ($('pd-frequency')) $('pd-frequency').textContent = platform.frequency || '—';
    if ($('pd-best-time')) $('pd-best-time').textContent = platform.best_time || '—';
    if ($('pd-scheduled')) $('pd-scheduled').textContent = platform.scheduled_count || 0;
    if ($('pd-completed')) $('pd-completed').textContent = platform.completed_count || 0;
    if ($('pd-pending')) $('pd-pending').textContent = platform.pending_count || 0;
    if ($('pd-next')) $('pd-next').textContent = platform.next_scheduled || '—';
    if ($('pd-last-completed')) $('pd-last-completed').textContent = platform.last_completed || '—';
    if ($('pd-template')) $('pd-template').value = platform.default_content || '';
    if ($('pd-template-state')) $('pd-template-state').textContent = '';
    updateDrawerState(!!platform.active);

    drawer.style.display = 'block';
    drawer.setAttribute('aria-hidden', 'false');
    requestAnimationFrame(function () { drawer.classList.add('open'); });
    document.body.classList.add('platform-drawer-open');
    const closeBtn = $('platform-drawer-close');
    if (closeBtn) setTimeout(function () { closeBtn.focus(); }, 40);
  }

  function closeDrawer() {
    const drawer = $('platform-drawer');
    if (!drawer) return;
    drawer.classList.remove('open');
    drawer.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('platform-drawer-open');
    state.openId = null;
    setTimeout(function () {
      if (!drawer.classList.contains('open')) drawer.style.display = 'none';
    }, 220);
  }

  function saveTemplate() {
    if (!state.openId) return;
    const textarea = $('pd-template');
    const btn = $('pd-save-template');
    const stateEl = $('pd-template-state');
    if (!textarea) return;
    const content = textarea.value;
    if (btn) { btn.disabled = true; btn.textContent = 'Saving…'; }
    if (stateEl) stateEl.textContent = '';
    fetch('/api/platforms/' + state.openId + '/template', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ default_content: content }),
    })
      .then(function (r) {
        return r.json().then(function (data) { return { ok: r.ok, data: data }; });
      })
      .then(function (res) {
        if (!res.ok || res.data.error) {
          if (stateEl) stateEl.textContent = res.data.error || 'Could not save template.';
          showToast(res.data.error || 'Could not save template', 'error');
          return;
        }
        const platform = platformMap.get(state.openId);
        if (platform) {
          platform.default_content = content;
          platform.has_content = !!content;
        }
        updateCardPreview(state.openId, content);
        if (stateEl) stateEl.textContent = 'Saved';
        showToast('Default template saved', 'success');
      })
      .catch(function () {
        if (stateEl) stateEl.textContent = 'Could not save — server unreachable.';
        showToast('Could not save template — server unreachable', 'error');
      })
      .finally(function () {
        if (btn) { btn.disabled = false; btn.textContent = 'Save template'; }
      });
  }

  function updateCardPreview(id, content) {
    const card = cardFor(id);
    if (!card) return;
    const preview = card.querySelector('.platform-template-preview');
    if (!preview) return;
    if (content && content.trim()) {
      preview.innerHTML = '<span class="platform-template-label">Default template</span><p></p>';
      const p = preview.querySelector('p');
      if (p) p.textContent = content;
    } else {
      preview.innerHTML = '<span class="platform-template-empty">No default template set</span>';
    }
  }

  function bindCards() {
    app.addEventListener('click', function (e) {
      const manage = e.target.closest('[data-platform-manage]');
      if (manage) {
        openDrawer(manage.dataset.platformManage);
        return;
      }
      const toggle = e.target.closest('[data-platform-toggle]');
      if (toggle) {
        togglePlatform(toggle.dataset.platformToggle, toggle);
      }
    });
  }

  function bindDrawer() {
    const closeBtn = $('platform-drawer-close');
    if (closeBtn) closeBtn.addEventListener('click', closeDrawer);
    app.querySelectorAll('[data-close-platform-drawer]').forEach(function (el) {
      el.addEventListener('click', closeDrawer);
    });
    if ($('pd-save-template')) $('pd-save-template').addEventListener('click', saveTemplate);
    if ($('pd-toggle')) {
      $('pd-toggle').addEventListener('click', function () {
        if (state.openId) togglePlatform(state.openId, $('pd-toggle'));
      });
    }
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') {
        const drawer = $('platform-drawer');
        if (drawer && drawer.classList.contains('open')) closeDrawer();
      }
    });
  }

  function init() {
    bindFilters();
    bindViewSwitch();
    bindTierGroups();
    bindCards();
    bindDrawer();
    applyFilters();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
