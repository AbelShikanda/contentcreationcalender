(function () {
  const dataEl = document.getElementById('dashboard-data');
  if (!dataEl) return;
  const state = JSON.parse(dataEl.textContent || '{}');
  const series = Array.isArray(state.activity) ? state.activity : [];
  const chart = document.getElementById('dash-activity-chart');
  const tooltip = document.getElementById('dash-chart-tooltip');
  const wrap = chart ? chart.closest('.dash-chart-wrap') : null;
  const metricButtons = document.querySelectorAll('[data-chart-metric]');
  const grainButtons = document.querySelectorAll('[data-chart-grain]');
  let metric = 'scheduled';
  let grain = 'day';

  const metrics = {
    scheduled: { label: 'Scheduled content', color: '#8b97ff', fill: 'rgba(139, 151, 255, 0.18)' },
    completed: { label: 'Completed content', color: '#5ed8f7', fill: 'rgba(94, 216, 247, 0.16)' },
    ideas: { label: 'Ideas created', color: '#4ee0ae', fill: 'rgba(78, 224, 174, 0.16)' },
    signals: { label: 'Signals reviewed', color: '#f8c45c', fill: 'rgba(248, 196, 92, 0.16)' },
  };

  function fmtCount(value) {
    return Number(value || 0).toLocaleString();
  }

  function startOfWeek(iso) {
    const d = new Date(iso + 'T12:00:00');
    const offset = (d.getDay() + 6) % 7;
    d.setDate(d.getDate() - offset);
    return d;
  }

  function aggregate() {
    if (grain === 'day') {
      return series.map((item) => ({
        key: item.date,
        label: item.label,
        fullLabel: item.full_label,
        value: Number(item[metric] || 0),
      }));
    }
    const groups = new Map();
    series.forEach((item) => {
      const d = grain === 'week' ? startOfWeek(item.date) : new Date(item.date.slice(0, 7) + '-01T12:00:00');
      const key = grain === 'week'
        ? d.toISOString().slice(0, 10)
        : d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0');
      if (!groups.has(key)) {
        groups.set(key, {
          key,
          label: grain === 'week'
            ? d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
            : d.toLocaleDateString(undefined, { month: 'short' }),
          fullLabel: grain === 'week'
            ? 'Week of ' + d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
            : d.toLocaleDateString(undefined, { month: 'long', year: 'numeric' }),
          value: 0,
        });
      }
      groups.get(key).value += Number(item[metric] || 0);
    });
    return Array.from(groups.values());
  }

  function pathFrom(points) {
    return points.map((point, index) => (
      (index === 0 ? 'M' : 'L') + point.x.toFixed(2) + ' ' + point.y.toFixed(2)
    )).join(' ');
  }

  function renderChart() {
    if (!chart) return;
    const config = metrics[metric] || metrics.scheduled;
    const pointsData = aggregate();
    const width = 900;
    const height = 260;
    const pad = { top: 20, right: 18, bottom: 34, left: 38 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;
    const maxValue = Math.max(1, ...pointsData.map((point) => point.value));
    const niceMax = maxValue <= 4 ? 4 : Math.ceil(maxValue / 4) * 4;
    const stepX = pointsData.length > 1 ? plotW / (pointsData.length - 1) : plotW;
    const points = pointsData.map((point, index) => ({
      ...point,
      x: pad.left + (pointsData.length > 1 ? index * stepX : plotW / 2),
      y: pad.top + plotH - ((point.value / niceMax) * plotH),
    }));
    const linePath = pathFrom(points);
    const areaPath = points.length
      ? linePath + ' L' + (points[points.length - 1].x).toFixed(2) + ' ' + (pad.top + plotH) +
        ' L' + (points[0].x).toFixed(2) + ' ' + (pad.top + plotH) + ' Z'
      : '';
    const gradId = 'dashGrad-' + metric;
    const gridLines = [0, 0.25, 0.5, 0.75, 1].map((fraction) => {
      const value = Math.round(niceMax * (1 - fraction));
      const y = pad.top + fraction * plotH;
      return '<line x1="' + pad.left + '" y1="' + y + '" x2="' + (width - pad.right) + '" y2="' + y + '" class="dash-grid-line"/>' +
        '<text x="' + (pad.left - 10) + '" y="' + (y + 4) + '" class="dash-axis-label" text-anchor="end">' + value + '</text>';
    }).join('');
    const labelEvery = Math.max(1, Math.ceil(points.length / (grain === 'month' ? 12 : 7)));
    const xLabels = points.map((point, index) => {
      if (index % labelEvery !== 0 && index !== points.length - 1) return '';
      return '<text x="' + point.x + '" y="' + (height - 10) + '" class="dash-axis-label" text-anchor="middle">' + point.label + '</text>';
    }).join('');
    const dots = points.map((point, index) => (
      '<circle cx="' + point.x + '" cy="' + point.y + '" r="' + (points.length > 14 ? 2.2 : 3.2) + '" class="dash-chart-dot" data-point-index="' + index + '" style="--dot-color:' + config.color + '"><title>' + point.fullLabel + ': ' + fmtCount(point.value) + '</title></circle>'
    )).join('');

    chart.setAttribute('viewBox', '0 0 ' + width + ' ' + height);
    chart.innerHTML = '' +
      '<defs><linearGradient id="' + gradId + '" x1="0" y1="0" x2="0" y2="1">' +
      '<stop offset="0%" stop-color="' + config.color + '" stop-opacity="0.36"/>' +
      '<stop offset="100%" stop-color="' + config.color + '" stop-opacity="0"/>' +
      '</linearGradient></defs>' +
      gridLines +
      '<path d="' + areaPath + '" fill="url(#' + gradId + ')"/>' +
      '<path d="' + linePath + '" fill="none" stroke="' + config.color + '" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>' +
      dots + xLabels +
      '<line x1="' + pad.left + '" y1="' + (pad.top + plotH) + '" x2="' + (width - pad.right) + '" y2="' + (pad.top + plotH) + '" class="dash-axis-line"/>';

    chart.querySelectorAll('[data-point-index]').forEach((dot) => {
      dot.addEventListener('pointerenter', (event) => showTooltip(event, points[Number(dot.dataset.pointIndex)], config));
      dot.addEventListener('pointermove', (event) => showTooltip(event, points[Number(dot.dataset.pointIndex)], config));
      dot.addEventListener('pointerleave', hideTooltip);
    });
  }

  function showTooltip(event, point, config) {
    if (!tooltip || !wrap || !point) return;
    const rect = wrap.getBoundingClientRect();
    tooltip.hidden = false;
    tooltip.innerHTML = '<span>' + point.fullLabel + '</span><strong>' + fmtCount(point.value) + '</strong><small>' + config.label + '</small>';
    const left = Math.min(rect.width - 150, Math.max(8, event.clientX - rect.left + 12));
    const top = Math.min(rect.height - 72, Math.max(8, event.clientY - rect.top - 18));
    tooltip.style.left = left + 'px';
    tooltip.style.top = top + 'px';
  }

  function hideTooltip() {
    if (tooltip) tooltip.hidden = true;
  }

  metricButtons.forEach((button) => {
    button.addEventListener('click', () => {
      metric = button.dataset.chartMetric || 'scheduled';
      metricButtons.forEach((item) => item.classList.toggle('active', item === button));
      renderChart();
    });
  });
  grainButtons.forEach((button) => {
    button.addEventListener('click', () => {
      grain = button.dataset.chartGrain || 'day';
      grainButtons.forEach((item) => item.classList.toggle('active', item === button));
      renderChart();
    });
  });

  const rangeSelect = document.getElementById('dash-activity-range');
  if (rangeSelect) {
    rangeSelect.addEventListener('change', () => {
      const url = new URL(window.location.href);
      url.searchParams.set('activity_range', rangeSelect.value);
      window.location.href = url.toString();
    });
  }

  document.querySelectorAll('[data-task-open]').forEach((button) => {
    button.addEventListener('click', () => {
      const taskId = button.dataset.taskOpen;
      if (taskId && typeof window.openTaskDrawer === 'function') window.openTaskDrawer(taskId);
    });
  });

  async function postJson(url, body) {
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error || 'Request failed');
    return payload;
  }

  document.querySelectorAll('[data-intel-save]').forEach((button) => {
    button.addEventListener('click', async () => {
      if (button.disabled) return;
      const saved = button.textContent.trim() === 'Saved';
      button.disabled = true;
      try {
        await postJson('/api/matches/' + button.dataset.intelSave + '/action', {
          action: saved ? 'unsave' : 'save',
        });
        button.textContent = saved ? 'Save' : 'Saved';
        if (window.showToast) window.showToast(saved ? 'Signal removed from saved' : 'Signal saved');
      } catch (error) {
        if (window.showToast) window.showToast(error.message, 'error');
      } finally {
        button.disabled = false;
      }
    });
  });

  document.querySelectorAll('[data-intel-convert]').forEach((button) => {
    button.addEventListener('click', async () => {
      if (button.disabled) return;
      const card = button.closest('[data-intel-id]');
      const title = card ? card.dataset.intelTitle : '';
      button.disabled = true;
      button.textContent = 'Creating…';
      try {
        await postJson('/api/matches/' + button.dataset.intelConvert + '/create-idea', {
          title: title || 'Intelligence opportunity',
          priority: 'medium',
        });
        const status = document.createElement('span');
        status.className = 'ws-status level-green';
        status.textContent = 'Idea linked';
        button.replaceWith(status);
        if (window.showToast) window.showToast('Idea created from signal');
      } catch (error) {
        button.disabled = false;
        button.textContent = 'Convert to idea';
        if (window.showToast) window.showToast(error.message, 'error');
      }
    });
  });

  renderChart();
})();
