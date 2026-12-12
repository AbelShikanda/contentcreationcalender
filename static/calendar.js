// Content Calendar workspace interactions.
(function () {
  'use strict';

  const app = document.getElementById('calendar-app');
  const agendaApp = document.getElementById('agenda-app');
  if (!app && agendaApp) {
    bindStandaloneTaskClicks();
    initAgendaApp(agendaApp);
    return;
  }
  if (!app) {
    bindStandaloneTaskClicks();
    return;
  }

  const FILTER_KEY = 'cc.calendarFilters.v2';

  const daysEl = document.getElementById('calendar-days-data');
  const platformsEl = document.getElementById('calendar-platforms-data');
  const configEl = document.getElementById('calendar-config');

  const daysData = daysEl ? JSON.parse(daysEl.textContent || '[]') : [];
  const platformsData = platformsEl ? JSON.parse(platformsEl.textContent || '[]') : [];
  const config = configEl ? JSON.parse(configEl.textContent || '{}') : {};
  const todayIso = config.today || new Date().toISOString().slice(0, 10);

  const dayMap = new Map();
  daysData.forEach(function (day) {
    dayMap.set(day.date, day);
  });
  const platformMap = new Map();
  platformsData.forEach(function (p) {
    platformMap.set(Number(p.id), p);
  });

  const state = {
    search: '',
    platform: '',
    tier: '',
    status: '',
    readiness: '',
    hideEmpty: window.matchMedia ? window.matchMedia('(max-width: 760px)').matches : false,
    density: 'comfortable',
    dayDate: null,
    daySearch: '',
    daySort: 'time',
  };

  let dragSourceDate = null;

  function $(id) { return document.getElementById(id); }

  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function pctTier(pct) {
    if (pct >= 100) return 'tier-green';
    if (pct >= 70) return 'tier-cyan';
    if (pct >= 30) return 'tier-amber';
    if (pct > 0) return 'tier-rose';
    return 'tier-muted';
  }

  function taskMatches(task) {
    const q = state.search.trim().toLowerCase();
    if (q) {
      const haystack = [task.name, task.title, task.format, task.tier, task.best_time]
        .join(' ').toLowerCase();
      if (haystack.indexOf(q) === -1) return false;
    }
    if (state.platform && String(task.platform_id) !== String(state.platform)) return false;
    if (state.tier && (task.tier || '') !== state.tier) return false;
    if (state.status && task.status !== state.status) return false;
    if (state.readiness === 'drafted' && !task.has_content) return false;
    if (state.readiness === 'template' && task.has_content) return false;
    return true;
  }

  function taskFromChip(chip) {
    return {
      id: Number(chip.dataset.taskId),
      platform_id: Number(chip.dataset.platformId),
      name: chip.dataset.platform || '',
      tier: chip.dataset.tier || '',
      status: chip.dataset.status || 'pending',
      has_content: chip.dataset.hasContent === '1',
      best_time: chip.dataset.time || '',
      format: chip.dataset.format || '',
      title: chip.dataset.taskTitle || '',
      task_date: chip.dataset.taskDate || '',
    };
  }

  function dayLabel(iso) {
    const day = dayMap.get(iso);
    if (day) return day.label;
    const d = new Date(iso + 'T00:00:00');
    return d.toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  }

  // ---- Toolbar / filters -------------------------------------------------
  function saveFilters() {
    try {
      sessionStorage.setItem(FILTER_KEY, JSON.stringify({
        search: state.search,
        platform: state.platform,
        tier: state.tier,
        status: state.status,
        readiness: state.readiness,
        hideEmpty: state.hideEmpty,
        density: state.density,
      }));
    } catch (err) { /* ignore */ }
  }

  function restoreFilters() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(FILTER_KEY) || 'null');
      if (saved) {
        state.search = saved.search || '';
        state.platform = saved.platform || '';
        state.tier = saved.tier || '';
        state.status = saved.status || '';
        state.readiness = saved.readiness || '';
        state.hideEmpty = saved.hideEmpty === undefined
          ? (window.matchMedia ? window.matchMedia('(max-width: 760px)').matches : false)
          : !!saved.hideEmpty;
        state.density = saved.density === 'compact' ? 'compact' : 'comfortable';
      }
    } catch (err) { /* ignore */ }
  }

  function syncToolbar() {
    if ($('cal-search')) $('cal-search').value = state.search;
    if ($('cal-platform-filter')) $('cal-platform-filter').value = state.platform;
    if ($('cal-tier-filter')) $('cal-tier-filter').value = state.tier;
    if ($('cal-status-filter')) $('cal-status-filter').value = state.status;
    if ($('cal-readiness-filter')) $('cal-readiness-filter').value = state.readiness;
    if ($('cal-hide-empty')) $('cal-hide-empty').checked = state.hideEmpty;
    if ($('cal-density')) $('cal-density').value = state.density;
    app.querySelector('.cal-grid').classList.toggle('density-compact', state.density === 'compact');
    app.querySelector('.cal-mobile-list').classList.toggle('density-compact', state.density === 'compact');
  }

  function applyFilters() {
    const query = state.search.trim().toLowerCase();
    let resultCount = 0;

    app.querySelectorAll('.cal-day[data-date]').forEach(function (cell) {
      const chips = Array.prototype.slice.call(cell.querySelectorAll('.cal-task'));
      let matching = 0;
      chips.forEach(function (chip) {
        const task = taskFromChip(chip);
        const match = taskMatches(task);
        chip.dataset.match = match ? '1' : '0';
        if (match) matching += 1;
      });
      let shown = 0;
      chips.forEach(function (chip) {
        if (chip.dataset.match === '1' && shown < 3) {
          chip.hidden = false;
          shown += 1;
        } else {
          chip.hidden = true;
        }
      });
      const more = cell.querySelector('.cal-more');
      if (more) {
        const extra = Math.max(0, matching - 3);
        more.hidden = extra === 0;
        more.textContent = '+' + extra + ' more';
      }
      const hide = state.hideEmpty && matching === 0 && !cell.classList.contains('is-today');
      // Never remove a month-grid cell from layout: CSS Grid would reflow the
      // remaining cells and dates would land under the wrong weekday.
      cell.hidden = false;
      cell.classList.toggle('is-filtered-out', hide);
      resultCount += matching;
    });

    app.querySelectorAll('.cal-mobile-day').forEach(function (btn) {
      const day = dayMap.get(btn.dataset.date);
      if (!day) return;
      const matching = day.tasks.filter(function (t) {
        const copy = {
          name: t.name, title: t.title, format: t.format, tier: t.tier,
          best_time: t.best_time, platform_id: t.platform_id, status: t.status,
          has_content: t.has_content,
        };
        const haystack = [copy.name, copy.title, copy.format, copy.tier, copy.best_time].join(' ').toLowerCase();
        if (query && haystack.indexOf(query) === -1) return false;
        if (state.platform && String(copy.platform_id) !== String(state.platform)) return false;
        if (state.tier && (copy.tier || '') !== state.tier) return false;
        if (state.status && copy.status !== state.status) return false;
        if (state.readiness === 'drafted' && !copy.has_content) return false;
        if (state.readiness === 'template' && copy.has_content) return false;
        return true;
      }).length;
      const hide = state.hideEmpty && matching === 0 && !btn.classList.contains('today');
      btn.hidden = hide;
      const summary = btn.querySelector('.mmd-summary');
      if (summary) {
        summary.textContent = matching + ' task' + (matching === 1 ? '' : 's');
      }
    });

    const countEl = $('cal-result-count');
    if (countEl) {
      countEl.textContent = resultCount + ' task' + (resultCount === 1 ? '' : 's') + ' shown';
    }
  }

  function bindToolbar() {
    if ($('cal-search')) {
      $('cal-search').addEventListener('input', function (e) {
        state.search = e.target.value;
        saveFilters();
        applyFilters();
      });
    }
    [['cal-platform-filter', 'platform'], ['cal-tier-filter', 'tier'],
     ['cal-status-filter', 'status'], ['cal-readiness-filter', 'readiness'],
     ['cal-density', 'density']].forEach(function (pair) {
      const el = $(pair[0]);
      if (el) {
        el.addEventListener('change', function () {
          state[pair[1]] = el.value;
          saveFilters();
          syncToolbar();
          applyFilters();
        });
      }
    });
    if ($('cal-hide-empty')) {
      $('cal-hide-empty').addEventListener('change', function (e) {
        state.hideEmpty = e.target.checked;
        saveFilters();
        applyFilters();
      });
    }
    if ($('cal-clear-filters')) {
      $('cal-clear-filters').addEventListener('click', function () {
        state.search = '';
        state.platform = '';
        state.tier = '';
        state.status = '';
        state.readiness = '';
        state.hideEmpty = false;
        saveFilters();
        syncToolbar();
        applyFilters();
      });
    }
  }

  // ---- Progress ----------------------------------------------------------
  function setRing(ring, pct) {
    if (!ring) return;
    ring.style.setProperty('--pct', pct);
    ring.classList.remove('tier-green', 'tier-cyan', 'tier-amber', 'tier-rose', 'tier-muted');
    ring.classList.add(pctTier(pct));
    const label = ring.querySelector('span');
    if (label) label.textContent = pct + '%';
    ring.setAttribute('aria-label', pct + ' percent complete');
  }

  function updateDayCell(cell) {
    const chips = cell.querySelectorAll('.cal-task');
    const total = chips.length;
    let done = 0;
    chips.forEach(function (chip) {
      if (chip.dataset.status === 'done') done += 1;
    });
    const pct = total ? Math.round((done / total) * 100) : 0;
    cell.dataset.total = total;
    cell.dataset.done = done;
    cell.classList.toggle('is-empty', total === 0);
    setRing(cell.querySelector('.cal-ring'), pct);
    const meta = cell.querySelector('[data-day-count]');
    if (meta) meta.textContent = done + '/' + total + ' completed';
    return { total: total, done: done };
  }

  function refreshMonthStats() {
    let total = 0;
    let done = 0;
    let pending = 0;
    let drafted = 0;

    app.querySelectorAll('.cal-day[data-date]').forEach(function (cell) {
      const stats = updateDayCell(cell);
      total += stats.total;
      done += stats.done;
      cell.querySelectorAll('.cal-task').forEach(function (chip) {
        if (chip.dataset.status === 'pending') pending += 1;
        if (chip.dataset.hasContent === '1') drafted += 1;
      });
    });

    const pct = total ? Math.round((done / total) * 100) : 0;
    const setText = function (sel, value) {
      const el = app.querySelector(sel);
      if (el) el.textContent = value;
    };
    setText('[data-kpi="total"]', total);
    setText('[data-kpi="done"]', done);
    setText('[data-kpi="pending"]', pending);
    setText('[data-kpi="drafted"]', drafted);
    setText('[data-month-pct]', pct + '%');
    setText('[data-month-done]', done);
    setText('[data-month-pending]', pending);
    setText('[data-month-total]', total);

    const bar = app.querySelector('[data-month-bar]');
    const track = bar ? bar.parentElement : null;
    if (bar) bar.style.width = pct + '%';
    if (track) {
      track.classList.remove('tier-green', 'tier-cyan', 'tier-amber', 'tier-rose', 'tier-muted');
      track.classList.add(pctTier(pct));
      track.setAttribute('aria-valuenow', pct);
    }
  }

  function statusClass(status, iso) {
    if (status === 'done') return 'status-done';
    if (status === 'skip') return 'status-skip';
    if (iso && iso < todayIso) return 'status-overdue';
    if (iso && iso === todayIso) return 'status-today';
    return 'status-future';
  }

  function updateChipStatus(chip, status) {
    chip.dataset.status = status;
    chip.classList.remove('status-done', 'status-skip', 'status-overdue', 'status-today', 'status-future');
    chip.classList.add(statusClass(status, chip.dataset.taskDate));
  }

  function syncDayData(date) {
    const day = dayMap.get(date);
    const cell = app.querySelector('.cal-day[data-date="' + date + '"]');
    if (!day || !cell) return;
    const chips = cell.querySelectorAll('.cal-task');
    day.tasks = Array.prototype.map.call(chips, taskFromChip);
    const done = day.tasks.filter(function (t) { return t.status === 'done'; }).length;
    day.total = day.tasks.length;
    day.done = done;
    day.pending = day.tasks.filter(function (t) { return t.status === 'pending'; }).length;
    day.pct = day.total ? Math.round((done / day.total) * 100) : 0;
  }

  // ---- Day drawer --------------------------------------------------------
  function openDayDrawer(iso) {
    const drawer = $('day-drawer');
    if (!drawer) return;
    if (!dayMap.has(iso)) return;
    state.dayDate = iso;
    state.daySearch = '';
    state.daySort = 'time';
    if ($('day-drawer-search')) $('day-drawer-search').value = '';
    if ($('day-drawer-sort')) $('day-drawer-sort').value = 'time';
    drawer.style.display = 'block';
    drawer.setAttribute('aria-hidden', 'false');
    requestAnimationFrame(function () { drawer.classList.add('open'); });
    document.body.classList.add('day-drawer-open');
    renderDayDrawer();
    const closeBtn = $('day-drawer-close');
    if (closeBtn) setTimeout(function () { closeBtn.focus(); }, 40);
  }

  function closeDayDrawer() {
    const drawer = $('day-drawer');
    if (!drawer) return;
    drawer.classList.remove('open');
    drawer.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('day-drawer-open');
    setTimeout(function () {
      if (!drawer.classList.contains('open')) drawer.style.display = 'none';
    }, 220);
  }

  function renderDayDrawer() {
    if (!state.dayDate) return;
    const day = dayMap.get(state.dayDate);
    if (!day) return;

    const title = $('day-drawer-title');
    if (title) title.textContent = dayLabel(state.dayDate);
    const sub = $('day-drawer-sub');
    if (sub) sub.textContent = day.is_today ? 'Today · ' + day.total + ' scheduled tasks' : day.weekday + ' · ' + day.total + ' scheduled tasks';

    const pct = day.pct || 0;
    setRing($('day-drawer-ring'), pct);
    if ($('day-drawer-pct')) $('day-drawer-pct').textContent = pct + '% complete';
    if ($('day-drawer-counts')) $('day-drawer-counts').textContent = day.done + ' of ' + day.total + ' tasks completed · ' + day.pending + ' pending';
    if ($('day-drawer-bar')) $('day-drawer-bar').style.width = pct + '%';
    const track = $('day-drawer-track');
    if (track) {
      track.classList.remove('tier-green', 'tier-cyan', 'tier-amber', 'tier-rose', 'tier-muted');
      track.classList.add(pctTier(pct));
      track.setAttribute('aria-valuenow', pct);
    }

    const list = $('day-drawer-tasks');
    const empty = $('day-drawer-empty');
    if (!list) return;
    list.innerHTML = '';

    const q = state.daySearch.trim().toLowerCase();
    let tasks = day.tasks.slice();
    if (q) {
      tasks = tasks.filter(function (t) {
        return [t.name, t.title, t.format, t.tier, t.best_time].join(' ').toLowerCase().indexOf(q) !== -1;
      });
    }
    tasks.sort(function (a, b) {
      if (state.daySort === 'platform') return (a.name || '').localeCompare(b.name || '');
      if (state.daySort === 'status') return (a.status || '').localeCompare(b.status || '');
      const timeA = /^\d{2}:\d{2}$/.test(a.best_time || '') ? a.best_time : '99:99';
      const timeB = /^\d{2}:\d{2}$/.test(b.best_time || '') ? b.best_time : '99:99';
      if (timeA !== timeB) return timeA < timeB ? -1 : 1;
      return (a.name || '').localeCompare(b.name || '');
    });

    if (!tasks.length) {
      if (empty) empty.hidden = false;
    } else if (empty) {
      empty.hidden = true;
    }

    tasks.forEach(function (task) {
      list.appendChild(buildDayTaskRow(task, day));
    });

    renderDayAddOptions(day);
  }

  function buildDayTaskRow(task, day) {
    const li = document.createElement('li');
    li.className = 'day-task-row';
    li.dataset.taskId = task.id;

    const isPast = day.is_past;
    li.innerHTML =
      '<button type="button" class="day-task-main" ' + (isPast ? 'aria-disabled="true"' : '') + '>' +
        '<span class="cal-task-mark" aria-hidden="true">' + escapeHtml((task.name || '?')[0]).toUpperCase() + '</span>' +
        '<span class="day-task-body">' +
          '<span class="day-task-title">' + escapeHtml(task.name) +
            (task.tier ? ' <span class="day-task-tier">' + escapeHtml(task.tier) + '</span>' : '') +
          '</span>' +
          '<span class="day-task-meta">' +
            (task.format ? escapeHtml(task.format) : 'No format') +
            ' · ' + escapeHtml(task.best_time || 'No time') +
          '</span>' +
        '</span>' +
        '<span class="cal-task-ready ' + (task.has_content ? 'is-drafted' : 'is-template') + '" title="' + (task.has_content ? 'Content drafted' : 'Default template only') + '" aria-label="' + (task.has_content ? 'Content drafted' : 'Default template only') + '"></span>' +
        '<span class="day-task-status ' + statusClass(task.status, day.date) + '">' + escapeHtml(task.status) + '</span>' +
      '</button>' +
      '<div class="day-task-controls">' +
        '<select class="ws-select day-task-status-select" aria-label="Change status for ' + escapeHtml(task.name) + '"' + (isPast ? ' disabled' : '') + '>' +
          '<option value="pending"' + (task.status === 'pending' ? ' selected' : '') + '>Pending</option>' +
          '<option value="done"' + (task.status === 'done' ? ' selected' : '') + '>Done</option>' +
          '<option value="skip"' + (task.status === 'skip' ? ' selected' : '') + '>Skipped</option>' +
        '</select>' +
        (isPast ? '' : '<button type="button" class="ws-btn ws-btn-ghost day-task-move-toggle">Reschedule</button>') +
      '</div>' +
      (isPast ? '' :
        '<div class="day-task-move" hidden>' +
          '<input type="date" class="ws-field-input day-task-move-date" min="' + todayIso + '" value="' + escapeHtml(task.task_date || day.date) + '" aria-label="Move ' + escapeHtml(task.name) + ' to a new date">' +
          '<button type="button" class="ws-btn ws-btn-primary day-task-move-confirm">Move</button>' +
        '</div>');

    const main = li.querySelector('.day-task-main');
    main.addEventListener('click', function () {
      if (isPast) {
        showInfoModal('Past tasks are read only. Open the task to review it.');
      }
      openTaskDrawer(task.id);
    });

    const statusSelect = li.querySelector('.day-task-status-select');
    if (!isPast) {
      statusSelect.addEventListener('change', function () {
        updateTaskStatus(task.id, statusSelect.value);
      });
    }

    const toggle = li.querySelector('.day-task-move-toggle');
    const moveBox = li.querySelector('.day-task-move');
    if (toggle && moveBox) {
      toggle.addEventListener('click', function () {
        moveBox.hidden = !moveBox.hidden;
        if (!moveBox.hidden) {
          const input = moveBox.querySelector('.day-task-move-date');
          if (input) input.focus();
        }
      });
      const confirm = moveBox.querySelector('.day-task-move-confirm');
      confirm.addEventListener('click', function () {
        const input = moveBox.querySelector('.day-task-move-date');
        const target = input ? input.value : '';
        if (!target) { showSaveError('Choose a new date first.'); return; }
        if (target < todayIso) { showSaveError('Past dates cannot receive tasks.'); return; }
        moveTask(task.id, day.date, target, confirm);
      });
    }

    return li;
  }

  function renderDayAddOptions(day) {
    const select = $('day-drawer-platform');
    const hint = $('day-drawer-add-hint');
    if (!select) return;
    const used = new Set((day.tasks || []).map(function (t) { return String(t.platform_id); }));
    Array.prototype.forEach.call(select.options, function (opt) {
      if (!opt.value) return;
      const isUsed = used.has(String(opt.value));
      opt.disabled = isUsed;
      if (isUsed && opt.selected) select.value = '';
    });
    if (hint) {
      hint.textContent = day.is_past
        ? 'Past dates are read only — choose a future day to add content.'
        : 'Tasks are created with the platform default template.';
    }
    select.disabled = !!day.is_past;
    const addBtn = $('day-drawer-add-btn');
    if (addBtn) addBtn.disabled = !!day.is_past;
  }

  function updateTaskStatus(taskId, status) {
    fetch('/api/task/' + taskId, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status: status }),
    })
      .then(function (r) {
        return r.json().then(function (data) { return { ok: r.ok, data: data }; });
      })
      .then(function (res) {
        if (!res.ok) {
          showSaveError(res.data.error || 'Could not update task status.');
          return;
        }
        const chip = app.querySelector('.cal-task[data-task-id="' + taskId + '"]');
        if (chip) {
          updateChipStatus(chip, status);
          const iso = chip.dataset.taskDate;
          syncDayData(iso);
        }
        refreshMonthStats();
        applyFilters();
        renderDayDrawer();
        showToast('Task marked ' + status, 'success');
      })
      .catch(function () { showSaveError('Could not update task — server unreachable.'); });
  }

  function moveTask(taskId, sourceDate, targetDate, triggerBtn) {
    if (targetDate < todayIso) {
      showSaveError('Past dates cannot receive tasks.');
      return;
    }
    if (targetDate === sourceDate) return;
    if (triggerBtn) {
      triggerBtn.disabled = true;
      triggerBtn.textContent = 'Moving…';
    }
    fetch('/api/task/' + taskId, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task_date: targetDate }),
    })
      .then(function (r) {
        return r.json().then(function (data) { return { ok: r.ok, status: r.status, data: data }; });
      })
      .then(function (res) {
        if (!res.ok) {
          if (res.status === 409) {
            showSaveError(res.data.error || 'That platform is already scheduled on the destination date.');
          } else {
            showSaveError(res.data.error || 'Could not move task.');
          }
          return;
        }
        relocateChip(taskId, sourceDate, targetDate);
        showToast('Task moved to ' + targetDate, 'success');
      })
      .catch(function () { showSaveError('Could not move task — server unreachable.'); })
      .finally(function () {
        if (triggerBtn) {
          triggerBtn.disabled = false;
          triggerBtn.textContent = 'Move';
        }
      });
  }

  function relocateChip(taskId, sourceDate, targetDate) {
    const chip = app.querySelector('.cal-task[data-task-id="' + taskId + '"]');
    const targetCell = app.querySelector('.cal-day[data-date="' + targetDate + '"]');
    if (!chip) return;
    const sourceDay = dayMap.get(sourceDate);
    const targetDay = dayMap.get(targetDate);
    const chipData = taskFromChip(chip);
    chipData.task_date = targetDate;

    if (sourceDay) sourceDay.tasks = sourceDay.tasks.filter(function (t) { return Number(t.id) !== Number(taskId); });
    if (targetDay) {
      targetDay.tasks.push({
        id: chipData.id, platform_id: chipData.platform_id, name: chipData.name,
        title: chipData.title, format: chipData.format, best_time: chipData.best_time,
        tier: chipData.tier, status: chipData.status, has_content: chipData.has_content,
      });
    }

    if (targetCell) {
      chip.dataset.taskDate = targetDate;
      chip.classList.remove('status-overdue', 'status-today', 'status-future');
      chip.classList.add(statusClass(chip.dataset.status, targetDate));
      const tasksWrap = targetCell.querySelector('.cal-tasks');
      const more = targetCell.querySelector('.cal-more');
      if (tasksWrap) tasksWrap.insertBefore(chip, more || null);
    } else {
      chip.remove();
    }
    syncDayData(sourceDate);
    syncDayData(targetDate);
    refreshMonthStats();
    applyFilters();
    if (state.dayDate) renderDayDrawer();
  }

  // ---- Drag and drop ----------------------------------------------------
  function bindDragAndDrop() {
    app.addEventListener('dragstart', function (e) {
      const chip = e.target.closest('.cal-task');
      if (!chip) return;
      dragSourceDate = chip.dataset.taskDate;
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('text/plain', chip.dataset.taskId);
      chip.classList.add('dragging');
    });
    app.addEventListener('dragend', function (e) {
      const chip = e.target.closest('.cal-task');
      if (chip) chip.classList.remove('dragging');
      app.querySelectorAll('.cal-day.drag-over').forEach(function (c) { c.classList.remove('drag-over'); });
      dragSourceDate = null;
    });
    app.querySelectorAll('.cal-day[data-date]').forEach(function (cell) {
      cell.addEventListener('dragover', function (e) {
        if (cell.classList.contains('is-past')) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = 'move';
        cell.classList.add('drag-over');
      });
      cell.addEventListener('dragleave', function (e) {
        if (!cell.contains(e.relatedTarget)) cell.classList.remove('drag-over');
      });
      cell.addEventListener('drop', function (e) {
        e.preventDefault();
        cell.classList.remove('drag-over');
        const targetDate = cell.dataset.date;
        if (cell.classList.contains('is-past')) {
          showSaveError('Past dates cannot receive tasks.');
          return;
        }
        const id = e.dataTransfer.getData('text/plain');
        if (!id) return;
        if (dragSourceDate && dragSourceDate === targetDate) return;
        moveTask(Number(id), dragSourceDate, targetDate);
      });
    });
  }

  // ---- Hero actions -----------------------------------------------------
  function bindHeroActions() {
    const addBtn = $('cal-add-content');
    if (addBtn) {
      addBtn.addEventListener('click', function () {
        if (!dayMap.has(todayIso)) {
          if (config.orgId) {
            location.href = '/org/' + config.orgId + '/monthly-calendar';
          }
          return;
        }
        openDayDrawer(todayIso);
        const select = $('day-drawer-platform');
        if (select) setTimeout(function () { select.focus(); }, 220);
      });
    }
    const genBtn = $('cal-generate-week');
    if (genBtn) {
      genBtn.addEventListener('click', function () {
        genBtn.disabled = true;
        const original = genBtn.innerHTML;
        genBtn.textContent = 'Generating…';
        fetch('/api/generate-week', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ start: todayIso }),
        })
          .then(function (r) {
            return r.json().then(function (data) { return { ok: r.ok, data: data }; });
          })
          .then(function (res) {
            if (!res.ok) {
              showSaveError(res.data.error || 'Could not generate the week.');
              return;
            }
            showToast('Week generated · ' + res.data.tasks + ' tasks', 'success');
            setTimeout(function () { location.reload(); }, 500);
          })
          .catch(function () { showSaveError('Could not generate week — server unreachable.'); })
          .finally(function () {
            genBtn.disabled = false;
            genBtn.innerHTML = original;
          });
      });
    }
  }

  function bindDayDrawer() {
    const closeBtn = $('day-drawer-close');
    if (closeBtn) closeBtn.addEventListener('click', closeDayDrawer);
    app.querySelectorAll('[data-close-day-drawer]').forEach(function (el) {
      el.addEventListener('click', closeDayDrawer);
    });
    if ($('day-drawer-search')) {
      $('day-drawer-search').addEventListener('input', function (e) {
        state.daySearch = e.target.value;
        renderDayDrawer();
      });
    }
    if ($('day-drawer-sort')) {
      $('day-drawer-sort').addEventListener('change', function (e) {
        state.daySort = e.target.value;
        renderDayDrawer();
      });
    }
    if ($('day-drawer-add-btn')) {
      $('day-drawer-add-btn').addEventListener('click', addContentToDay);
    }
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') {
        const drawer = $('day-drawer');
        if (drawer && drawer.classList.contains('open')) closeDayDrawer();
      }
    });
  }

  function addContentToDay() {
    const day = dayMap.get(state.dayDate);
    if (!day) return;
    if (day.is_past) { showSaveError('Past dates are read only.'); return; }
    const select = $('day-drawer-platform');
    const platformId = select ? select.value : '';
    if (!platformId) { showSaveError('Choose a platform to add content.'); return; }
    const btn = $('day-drawer-add-btn');
    if (btn) { btn.disabled = true; btn.textContent = 'Adding…'; }
    fetch('/api/tasks', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task_date: day.date, platform_id: parseInt(platformId, 10) }),
    })
      .then(function (r) {
        return r.json().then(function (data) { return { ok: r.ok, status: r.status, data: data }; });
      })
      .then(function (res) {
        if (!res.ok) {
          if (res.status === 409) {
            showSaveError('That platform already has a task on this day.');
          } else {
            showSaveError(res.data.error || 'Could not add content.');
          }
          return;
        }
        showToast('Content added to ' + day.date, 'success');
        setTimeout(function () { location.reload(); }, 450);
      })
      .catch(function () { showSaveError('Could not add content — server unreachable.'); })
      .finally(function () {
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg> Add content';
        }
      });
  }

  function bindDayOpeners() {
    app.querySelectorAll('[data-day-open]').forEach(function (btn) {
      btn.addEventListener('click', function (e) {
        e.preventDefault();
        openDayDrawer(btn.dataset.dayOpen);
      });
    });
    app.querySelectorAll('.cal-task').forEach(function (chip) {
      chip.addEventListener('click', function (e) {
        e.preventDefault();
        openTaskDrawer(Number(chip.dataset.taskId));
      });
    });
  }

  function bindStandaloneTaskClicks() {
    document.querySelectorAll(
      '.week-task[data-task-id], .day-timeline-card[data-task-id], .agenda-task-row[data-task-id]'
    ).forEach(function (el) {
      el.addEventListener('click', function () {
        const id = Number(el.dataset.taskId);
        if (id) openTaskDrawer(id);
      });
    });
  }

  function initAgendaApp(root) {
    const state = { search: '', platform: '', status: '', readiness: '' };

    function apply() {
      const q = state.search.trim().toLowerCase();
      let count = 0;
      root.querySelectorAll('.agenda-group').forEach(function (group) {
        let visible = 0;
        group.querySelectorAll('.agenda-task-row').forEach(function (row) {
          const titleEl = row.querySelector('.agenda-row-title');
          const metaEl = row.querySelector('.agenda-row-meta');
          const text = [
            titleEl ? titleEl.textContent : '',
            metaEl ? metaEl.textContent : '',
            row.dataset.platform || '',
            row.dataset.tier || '',
          ].join(' ').toLowerCase();
          let match = true;
          if (q && text.indexOf(q) === -1) match = false;
          if (state.platform && row.dataset.platformId !== state.platform) match = false;
          if (state.status && row.dataset.status !== state.status) match = false;
          if (state.readiness === 'drafted' && row.dataset.hasContent !== '1') match = false;
          if (state.readiness === 'template' && row.dataset.hasContent === '1') match = false;
          row.hidden = !match;
          if (match) { visible += 1; count += 1; }
        });
        group.hidden = visible === 0;
      });
      const countEl = document.getElementById('agenda-result-count');
      if (countEl) countEl.textContent = count + ' task' + (count === 1 ? '' : 's') + ' shown';
      const allEmpty = document.getElementById('agenda-empty-all');
      if (allEmpty) {
        const anyGroup = Array.prototype.some.call(
          root.querySelectorAll('.agenda-group'),
          function (group) { return !group.hidden; }
        );
        allEmpty.hidden = anyGroup;
      }
    }

    const search = document.getElementById('agenda-search');
    if (search) search.addEventListener('input', function (e) { state.search = e.target.value; apply(); });
    [['agenda-platform-filter', 'platform'], ['agenda-status-filter', 'status'],
     ['agenda-readiness-filter', 'readiness']].forEach(function (pair) {
      const el = document.getElementById(pair[0]);
      if (el) el.addEventListener('change', function () { state[pair[1]] = el.value; apply(); });
    });
    const clear = document.getElementById('agenda-clear-filters');
    if (clear) {
      clear.addEventListener('click', function () {
        state.search = '';
        state.platform = '';
        state.status = '';
        state.readiness = '';
        if (search) search.value = '';
        ['agenda-platform-filter', 'agenda-status-filter', 'agenda-readiness-filter'].forEach(function (id) {
          const el = document.getElementById(id);
          if (el) el.value = '';
        });
        apply();
      });
    }
    apply();
  }

  function init() {
    restoreFilters();
    syncToolbar();
    bindToolbar();
    bindDayOpeners();
    bindDragAndDrop();
    bindHeroActions();
    bindDayDrawer();
    refreshMonthStats();
    applyFilters();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
