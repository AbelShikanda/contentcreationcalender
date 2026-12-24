(function () {
  const dataEl = document.getElementById('metrics-data');
  if (!dataEl) return;
  const data = JSON.parse(dataEl.textContent || '{}');
  const series = Array.isArray(data.series) ? data.series : [];
  const chart = document.getElementById('metrics-performance-chart');
  const wrap = document.getElementById('metrics-chart-wrap');
  const tooltip = document.getElementById('metrics-chart-tooltip');
  const unavailable = document.getElementById('metrics-chart-unavailable');
  const legendLabel = document.querySelector('[data-legend-label]');
  const legendNote = document.querySelector('[data-legend-note]');
  const metricButtons = document.querySelectorAll('[data-metric]');
  const grainButtons = document.querySelectorAll('[data-grain]');
  const filterForm = document.getElementById('metrics-filter-form');
  const rangeSelect = document.getElementById('metrics-range');
  const customRange = document.getElementById('metrics-custom-range');
  let metric = 'completed';
  let grain = 'day';

  const metricConfig = {
    completed: { label: 'Completed content', color: '#5ed8f7' },
    reach: { label: 'Reach', color: '#8b97ff' },
    impressions: { label: 'Impressions', color: '#8b97ff' },
    engagement: { label: 'Engagement', color: '#4ee0ae' },
    engagement_rate: { label: 'Engagement rate', color: '#f8c45c' },
  };

  function metricAvailable(key) {
    if (key === 'completed') return true;
    return series.some((item) => item[key] !== null && item[key] !== undefined);
  }

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function fmt(value) {
    return Number(value || 0).toLocaleString();
  }

  function startOfWeek(iso) {
    const d = new Date(iso + 'T12:00:00');
    const offset = (d.getDay() + 6) % 7;
    d.setDate(d.getDate() - offset);
    return d;
  }

  function aggregate(points, valueKey) {
    if (grain === 'day') {
      return points.map((item) => ({
        key: item.date,
        label: item.label,
        fullLabel: item.full_label,
        value: Number(item[valueKey] || 0),
      }));
    }
    const groups = new Map();
    points.forEach((item) => {
      const d = grain === 'week' ? startOfWeek(item.date) : new Date(item.date.slice(0, 7) + '-01T12:00:00');
      const key = grain === 'week' ? d.toISOString().slice(0, 10) : d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0');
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
      groups.get(key).value += Number(item[valueKey] || 0);
    });
    return Array.from(groups.values());
  }

  function renderSparklines() {
    document.querySelectorAll('[data-spark]').forEach((svg) => {
      const key = svg.dataset.spark;
      const points = series.map((item) => Number(item[key] || 0));
      if (!points.length) {
        svg.innerHTML = '';
        return;
      }
      const max = Math.max(1, ...points);
      const step = points.length > 1 ? 78 / (points.length - 1) : 78;
      const line = points.map((value, index) => (
        (index === 0 ? 'M' : 'L') + (2 + index * step).toFixed(1) + ' ' + (21 - (value / max) * 17).toFixed(1)
      )).join(' ');
      svg.innerHTML = '<path d="' + line + '" fill="none" stroke="' + (key === 'scheduled' ? '#8b97ff' : '#5ed8f7') + '" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>';
    });
  }

  function renderChart() {
    if (!chart || !wrap) return;
    const config = metricConfig[metric] || metricConfig.completed;
    if (!metricAvailable(metric)) {
      chart.innerHTML = '';
      if (unavailable) unavailable.hidden = false;
      if (tooltip) tooltip.hidden = true;
      if (legendLabel) legendLabel.textContent = config.label;
      if (legendNote) legendNote.textContent = 'No performance data is available for this metric in the selected period. Add manual check-ins or connect Meta.';
      return;
    }
    if (unavailable) unavailable.hidden = true;
    if (legendLabel) legendLabel.textContent = config.label;
    if (legendNote) {
      legendNote.textContent = metric === 'completed'
        ? 'Completed is a workflow state. It does not verify that a platform publication succeeded.'
        : 'Shown from ' + ((data.external && data.external.source) || 'performance') + ' performance data. Self-reported figures are labeled as such.';
    }
    const pointsData = aggregate(series, metric);
    const width = 920;
    const height = 280;
    const pad = { top: 22, right: 18, bottom: 36, left: 40 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;
    const maxValue = Math.max(1, ...pointsData.map((item) => item.value));
    const niceMax = maxValue <= 4 ? 4 : Math.ceil(maxValue / 4) * 4;
    const stepX = pointsData.length > 1 ? plotW / (pointsData.length - 1) : plotW;
    const points = pointsData.map((item, index) => ({
      ...item,
      x: pad.left + (pointsData.length > 1 ? index * stepX : plotW / 2),
      y: pad.top + plotH - ((item.value / niceMax) * plotH),
    }));
    const linePath = points.map((point, index) => (
      (index === 0 ? 'M' : 'L') + point.x.toFixed(2) + ' ' + point.y.toFixed(2)
    )).join(' ');
    const areaPath = points.length
      ? linePath + ' L' + points[points.length - 1].x.toFixed(2) + ' ' + (pad.top + plotH) +
        ' L' + points[0].x.toFixed(2) + ' ' + (pad.top + plotH) + ' Z'
      : '';
    const grid = [0, 0.25, 0.5, 0.75, 1].map((fraction) => {
      const y = pad.top + fraction * plotH;
      const value = Math.round(niceMax * (1 - fraction));
      return '<line x1="' + pad.left + '" y1="' + y + '" x2="' + (width - pad.right) + '" y2="' + y + '" class="metrics-grid-line"/>' +
        '<text x="' + (pad.left - 10) + '" y="' + (y + 4) + '" class="metrics-axis-label" text-anchor="end">' + value + '</text>';
    }).join('');
    const labelEvery = Math.max(1, Math.ceil(points.length / (grain === 'month' ? 12 : 8)));
    const xLabels = points.map((point, index) => {
      if (index % labelEvery !== 0 && index !== points.length - 1) return '';
      return '<text x="' + point.x + '" y="' + (height - 11) + '" class="metrics-axis-label" text-anchor="middle">' + esc(point.label) + '</text>';
    }).join('');
    const dots = points.map((point, index) => (
      '<circle cx="' + point.x + '" cy="' + point.y + '" r="' + (points.length > 20 ? 2.3 : 3.3) + '" class="metrics-chart-dot" data-index="' + index + '" style="--dot-color:' + config.color + '"/>'
    )).join('');
    chart.setAttribute('viewBox', '0 0 ' + width + ' ' + height);
    chart.innerHTML = '' +
      '<defs><linearGradient id="metricsGrad" x1="0" y1="0" x2="0" y2="1">' +
      '<stop offset="0%" stop-color="' + config.color + '" stop-opacity="0.32"/>' +
      '<stop offset="100%" stop-color="' + config.color + '" stop-opacity="0"/>' +
      '</linearGradient></defs>' +
      grid +
      '<path d="' + areaPath + '" fill="url(#metricsGrad)"/>' +
      '<path d="' + linePath + '" fill="none" stroke="' + config.color + '" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>' +
      dots + xLabels +
      '<line x1="' + pad.left + '" y1="' + (pad.top + plotH) + '" x2="' + (width - pad.right) + '" y2="' + (pad.top + plotH) + '" class="metrics-axis-line"/>';
    chart.querySelectorAll('[data-index]').forEach((dot) => {
      dot.addEventListener('pointerenter', (event) => showTooltip(event, points[Number(dot.dataset.index)], config));
      dot.addEventListener('pointermove', (event) => showTooltip(event, points[Number(dot.dataset.index)], config));
      dot.addEventListener('pointerleave', hideTooltip);
    });
  }

  function showTooltip(event, point, config) {
    if (!tooltip || !wrap || !point) return;
    const rect = wrap.getBoundingClientRect();
    tooltip.hidden = false;
    tooltip.innerHTML = '<span>' + esc(point.fullLabel) + '</span><strong>' + fmt(point.value) + '</strong><small>' + esc(config.label) + '</small>';
    tooltip.style.left = Math.min(rect.width - 150, Math.max(8, event.clientX - rect.left + 12)) + 'px';
    tooltip.style.top = Math.min(rect.height - 72, Math.max(8, event.clientY - rect.top - 18)) + 'px';
  }

  function hideTooltip() {
    if (tooltip) tooltip.hidden = true;
  }

  metricButtons.forEach((button) => {
    button.addEventListener('click', () => {
      metric = button.dataset.metric || 'completed';
      metricButtons.forEach((item) => item.classList.toggle('active', item === button));
      renderChart();
    });
  });
  grainButtons.forEach((button) => {
    button.addEventListener('click', () => {
      grain = button.dataset.grain || 'day';
      grainButtons.forEach((item) => item.classList.toggle('active', item === button));
      renderChart();
    });
  });

  if (rangeSelect) {
    rangeSelect.addEventListener('change', () => {
      const isCustom = rangeSelect.value === 'custom';
      if (customRange) customRange.hidden = !isCustom;
      if (!isCustom && filterForm) filterForm.submit();
    });
  }
  ['metrics-platform', 'metrics-pillar', 'metrics-campaign'].forEach((id) => {
    const select = document.getElementById(id);
    if (select && filterForm) select.addEventListener('change', () => filterForm.submit());
  });

  document.querySelectorAll('[data-open-task]').forEach((button) => {
    button.addEventListener('click', (event) => {
      event.stopPropagation();
      if (typeof window.openTaskDrawer === 'function') window.openTaskDrawer(button.dataset.openTask);
    });
  });

  const sortSelect = document.getElementById('metrics-top-sort');
  const topTable = document.getElementById('metrics-top-table');
  if (sortSelect && topTable) {
    sortSelect.addEventListener('change', () => {
      const tbody = topTable.querySelector('tbody');
      const rows = Array.from(tbody.querySelectorAll('tr[data-date]'));
      rows.sort((a, b) => {
        if (sortSelect.value === 'quality') {
          return Number(b.dataset.quality || 0) - Number(a.dataset.quality || 0);
        }
        if (['reach', 'engagement', 'engagement_rate', 'impressions'].includes(sortSelect.value)) {
          const attr = sortSelect.value === 'engagement_rate' ? 'engagementRate' : sortSelect.value;
          return Number(b.dataset[attr] || 0) - Number(a.dataset[attr] || 0);
        }
        return String(b.dataset.date || '').localeCompare(String(a.dataset.date || ''));
      });
      rows.forEach((row) => tbody.appendChild(row));
    });
  }

  const reportModal = document.getElementById('metrics-report-modal');
  function openReport() {
    if (!reportModal) return;
    const meta = document.getElementById('metrics-report-meta');
    const summary = document.getElementById('metrics-report-summary');
    const platforms = document.getElementById('metrics-report-platforms');
    const pillars = document.getElementById('metrics-report-pillars');
    const insights = document.getElementById('metrics-report-insights');
    if (meta) {
      const filters = (data.filters || []).map((item) => esc(item.label) + ': ' + esc(item.value)).join(' · ');
      meta.innerHTML = '<strong>' + esc(data.periodLabel) + '</strong><span>' + (filters || 'All platforms, pillars and campaigns') + '</span>';
    }
    if (summary) {
      summary.innerHTML = (data.reportSummary || []).map((item) => (
        '<div class="metrics-report-stat ' + (item.value == null ? 'is-unavailable' : '') + '">' +
        '<span>' + esc(item.label) + '</span><strong>' + (item.value == null ? '—' : esc(item.value)) + '</strong>' +
        '<small>' + esc(item.state) + '</small></div>'
      )).join('');
    }
    if (platforms) {
      platforms.innerHTML = '<table><thead><tr><th>Platform</th><th>Scheduled</th><th>Completed</th><th>Completion</th><th>Reach</th><th>Engagement</th></tr></thead><tbody>' +
        (data.platforms || []).map((row) => {
          const ext = row.external || {};
          return '<tr><td>' + esc(row.name) + '</td><td>' + fmt(row.scheduled) + '</td><td>' + fmt(row.completed) + '</td><td>' +
            (row.completion_rate == null ? '—' : esc(row.completion_rate) + '%') + '</td><td>' +
            (ext.reach == null ? 'Unavailable' : fmt(ext.reach)) + '</td><td>' +
            (ext.engagement == null ? 'Unavailable' : fmt(ext.engagement)) + '</td></tr>';
        }).join('') + '</tbody></table>';
    }
    if (pillars) {
      pillars.innerHTML = '<table><thead><tr><th>Pillar</th><th>Ideas</th><th>Scheduled</th><th>Completed</th></tr></thead><tbody>' +
        (data.pillars || []).map((row) => (
          '<tr><td>' + esc(row.name) + '</td><td>' + fmt(row.ideas) + '</td><td>' + fmt(row.scheduled) + '</td><td>' + fmt(row.completed) + '</td></tr>'
        )).join('') + '</tbody></table>';
    }
    if (insights) {
      insights.innerHTML = (data.insights || []).map((item) => (
        '<div class="metrics-report-insight"><strong>' + esc(item.title) + '</strong><span>' + esc(item.supporting) + '</span><small>' + esc(item.explanation) + '</small></div>'
      )).join('');
    }
    reportModal.classList.add('open');
    reportModal.setAttribute('aria-hidden', 'false');
    document.body.classList.add('ws-drawer-open');
  }
  function closeReport() {
    if (!reportModal) return;
    reportModal.classList.remove('open');
    reportModal.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('ws-drawer-open');
  }
  const openButton = document.getElementById('metrics-open-report');
  if (openButton) openButton.addEventListener('click', openReport);
  document.querySelectorAll('[data-report-close]').forEach((button) => button.addEventListener('click', closeReport));
  const printReport = document.getElementById('metrics-print-report');
  if (printReport) printReport.addEventListener('click', () => window.print());
  const printSide = document.getElementById('metrics-print-side');
  if (printSide) printSide.addEventListener('click', () => window.print());
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && reportModal && reportModal.classList.contains('open')) closeReport();
  });

  renderSparklines();
  renderChart();
})();
