/* Bell Data Health: Bell IoT data (pulled by the Engineering app) and how it compares with the paper records. Read-only.
   Styles: shared .isd-dashboard classes plus the "Bell Data Health" section of public/css/dashboards.css. */
(() => {
  const DEFAULT_SITE = 'Klipfontein';
  const SERIES = { iot: { label: 'Bell IoT', cssVar: '--bdh-iot' }, paper: { label: 'Paper', cssVar: '--bdh-paper' } };
  const STATUS = {
    good: { icon: '●', label: 'Healthy', kpi: 'isd-dashboard-good' },
    warning: { icon: '◆', label: 'Watch', kpi: 'bdh-kpi-watch' },
    serious: { icon: '▲', label: 'Poor', kpi: 'bdh-kpi-watch' },
    critical: { icon: '✖', label: 'Critical', kpi: 'isd-dashboard-bad' },
  };
  const SEVERITY_LABEL = { critical: 'Critical', serious: 'Serious', warning: 'Warning' };

  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const num = (v, d = 0) => (v == null ? '—' : Number(v).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: 0 }));
  const pct = (v) => (v == null ? '—' : `${num(v, 0)}%`);
  const signedPct = (v) => { if (v == null) return '—'; const r = Math.round(v); return r === 0 ? '0%' : `${r > 0 ? '+' : ''}${num(r, 0)}%`; };
  const statusOf = (score) => (score == null ? null : score >= 90 ? 'good' : score >= 75 ? 'warning' : score >= 50 ? 'serious' : 'critical');
  const shortDate = (d) => (d ? frappe.datetime.str_to_user(String(d).slice(0, 10)) : '');
  const icon = (status) => `<i class="bdh-icon bdh-status-${status}" aria-hidden="true">${STATUS[status].icon}</i>`;
  // Chart colours are defined once, as CSS variables in dashboards.css.
  const seriesColour = (key) => getComputedStyle(document.documentElement).getPropertyValue(SERIES[key].cssVar).trim();
  const inner = (html, extra = '') => `<span class="isd-dashboard-cell-inner ${extra}">${html}</span>`;

  function badge(score) {
    const s = statusOf(score);
    if (!s) return '<span class="bdh-muted">No data</span>';
    return `<span class="bdh-badge">${icon(s)}${num(score, 0)}<span class="bdh-sr"> ${STATUS[s].label}</span></span>`;
  }

  function tile(title, score, lines, hint) {
    const s = statusOf(score);
    return `<div class="isd-dashboard-kpi bdh-kpi ${s ? STATUS[s].kpi : ''}">
      <div class="isd-dashboard-kpi-label">${esc(title)}</div>
      <div class="isd-dashboard-kpi-value bdh-kpi-value">${score == null ? '—' : num(score, 0)}<small>/100</small></div>
      <div class="isd-dashboard-kpi-sub-label bdh-kpi-state">${s ? `${STATUS[s].icon} ${STATUS[s].label}` : 'No data yet'}</div>
      ${lines.map(([k, v]) => `<div class="isd-dashboard-kpi-sub-label bdh-kpi-line"><span>${esc(k)}</span><span>${v}</span></div>`).join('')}
      ${hint ? `<div class="isd-dashboard-kpi-sub-label bdh-kpi-hint">${esc(hint)}</div>` : ''}
    </div>`;
  }

  function setupBanner(data) {
    const s = data.setup || {};
    const settings = '<a href="/app/api-bell-settings">API Bell Settings</a>';
    const notes = [];
    if (!s.bell_installed) notes.push('The Engineering app\'s Bell integration (API Bell Settings) was not found on this site.');
    else {
      if (!s.enabled) notes.push(`The Bell integration is switched off in ${settings}.`);
      if (!s.schedule_enabled) notes.push(`Scheduled Bell hour-meter pulls are switched off in ${settings}.`);
      if (!s.site_schedule_rows) notes.push(`${esc(data.location)} has no Bell operating-hours schedule in ${settings}, so standard shift times are used and Bell pulls may not line up with them.`);
      if (!s.fuel_enabled) notes.push(`Bell fuel consumption pulls are off, so diesel can't be compared. Turn them on in ${settings}.`);
      if (s.last_sync_status && !['Success', 'Never Run', 'Queued'].includes(s.last_sync_status)) notes.push(`Last Bell pull: ${esc(s.last_sync_status)}${s.last_sync_message ? ` (${esc(s.last_sync_message)})` : ''}.`);
      if ((s.unmapped_machines || []).length) notes.push(`${s.unmapped_machines.length} Bell machine(s) are not linked to an Asset (${esc(s.unmapped_machines.slice(0, 6).join(', '))}${s.unmapped_machines.length > 6 ? '…' : ''}). Map them in ${settings}.`);
    }
    if (data.empty && s.bell_installed) notes.push(`No mapped Bell machines found at ${esc(data.location)} for these dates.`);
    if (!data.empty && data.summary && !data.summary.shift_level_ok) notes.push('Most shifts have no Bell reading close to their start and end, so they can\'t be compared shift by shift. Hours and loads agreement only uses the shifts that can; diesel is compared over the whole period.');
    return notes.length ? `<div class="isd-dashboard-status bdh-banner" role="note">${notes.map((n) => `<p>${n}</p>`).join('')}</div>` : '';
  }

  function card(title, subtitle, body, extra = '') {
    return `<section class="isd-dashboard-card ${extra}">
      <div class="isd-dashboard-card-header">
        <div class="isd-dashboard-card-title">${esc(title)}</div>
        ${subtitle ? `<div class="isd-dashboard-card-subtitle">${subtitle}</div>` : ''}
      </div>${body}</section>`;
  }

  function measureCard(key, title, unit, m, digits = 0) {
    if (!m) return '';
    const unitText = m.unit === 'machine-period' ? `machines compared over ${num(m.days)} machine-days of Bell fuel data` : 'machine-shifts compared';
    const totals = key === 'availability'
      ? `<p class="bdh-note">${num(m.compared - m.within)} shift(s) where paper and Bell disagree on whether the machine worked</p>`
      : `<div class="bdh-pair">
          <span><i class="bdh-swatch bdh-swatch-paper" aria-hidden="true"></i>Paper <b>${num(m.paper_total, digits)}</b> ${esc(unit)}</span>
          <span><i class="bdh-swatch bdh-swatch-iot" aria-hidden="true"></i>Bell <b>${num(m.iot_total, digits)}</b> ${esc(unit)}</span>
          <span class="bdh-note">Paper ${signedPct(m.diff_pct)} vs Bell</span>
        </div>`;
    return card(title, `${num(m.compared)} ${unitText}`, `<div class="bdh-card-body">
      <div class="bdh-agree">${pct(m.agree_pct)} <small>within tolerance</small></div>${totals}</div>`);
  }

  function machineTable(rows, selected, tol) {
    if (!rows.length) return '';
    const cell = (paper, iot, diff, limit, d = 0, note = '') => {
      if (paper == null && iot == null) return inner('—');
      const off = diff != null && Math.abs(diff) > limit;
      return inner(`${num(paper, d)} / ${num(iot, d)}${diff != null ? `<small>${signedPct(diff)}</small>` : ''}${note ? `<small>${note}</small>` : ''}`,
        diff == null ? '' : off ? 'isd-dashboard-var-bad' : 'isd-dashboard-var-good');
    };
    return `<div class="isd-dashboard-table-wrap"><table class="isd-dashboard-table bdh-table">
      <caption class="bdh-sr">Data health per Bell machine</caption>
      <thead><tr>${['Machine', 'Bell data health', 'Last reading', 'Paper health',
        'Engine h<small>paper / Bell</small>', 'Loads<small>paper / Bell</small>', 'Diesel L<small>issued / Bell used</small>',
        'Availability<small>mismatches</small>'].map((h, i) => `<th class="${i === 3 ? 'isd-dashboard-sep' : ''}">${inner(h)}</th>`).join('')}</tr></thead>
      <tbody>${rows.map((m) => `<tr data-asset="${esc(m.asset)}" class="${selected === m.asset ? 'bdh-selected' : ''}" tabindex="0">
        <th scope="row">${inner(`${esc(m.machine)}<small>${esc(m.model || '')}</small>`)}</th>
        <td>${inner(`${badge(m.iot.score)}<small>${num(m.iot.readings)}/${num(m.iot.expected_readings)} shift ends pulled · ${pct(m.iot.validity_pct)} valid</small>`)}</td>
        <td>${inner(`${m.iot.last_reading ? esc(frappe.datetime.prettyDate(m.iot.last_reading)) : 'Never'}${m.iot.fresh ? '' : ' <span class="bdh-off">stale</span>'}`)}</td>
        <td class="isd-dashboard-sep">${inner(`${badge(m.paper.score)}<small>${pct(m.paper.completeness_pct)} captured · ${pct(m.paper.validity_pct)} valid</small>`)}</td>
        <td>${cell(m.hours.paper, m.hours.iot, m.hours.diff_pct, tol.hours_tol_pct, 1,
          m.hours.meter_drift != null && Math.abs(m.hours.meter_drift) > tol.meter_drift_tol ? `meter ${m.hours.meter_drift > 0 ? '+' : ''}${num(m.hours.meter_drift, 1)} h` : '')}</td>
        <td>${m.loads.compared ? cell(m.loads.paper, m.loads.iot, m.loads.diff_pct, tol.loads_tol_pct) : inner('—')}</td>
        <td>${cell(m.diesel.paper, m.diesel.iot, m.diesel.diff_pct, tol.diesel_tol_pct)}</td>
        <td>${m.availability.compared ? inner(`${num(m.availability.mismatches)} <small>of ${num(m.availability.compared)}</small>`, m.availability.mismatches ? 'isd-dashboard-var-bad' : 'isd-dashboard-var-good') : inner('—')}</td>
      </tr>`).join('')}</tbody></table></div>`;
  }

  function issueList(issues, filter) {
    const shown = issues.filter((i) => (!filter.asset || i.asset === filter.asset) && (!filter.severity || i.severity === filter.severity));
    const limit = filter.limit || 100;
    if (!shown.length) return '<p class="bdh-muted">No issues for this selection.</p>';
    return `<ul class="bdh-issues">${shown.slice(0, limit).map((i) => `<li class="bdh-issue bdh-issue-${i.severity}">
        <span class="bdh-sev">${icon(i.severity)}${SEVERITY_LABEL[i.severity]}</span>
        <span class="bdh-who">${esc(i.machine)}${i.date ? ` · ${esc(shortDate(i.date))}` : ''}${i.shift ? ` ${esc(i.shift)}` : ''}</span>
        <span class="bdh-what"><b>${esc(i.measure)}</b> ${esc(i.message)}</span></li>`).join('')}</ul>
      ${shown.length > limit ? `<button class="btn btn-xs btn-default bdh-more">Show ${Math.min(100, shown.length - limit)} more of ${shown.length - limit}</button>` : ''}`;
  }

  function render(data, state) {
    if (data.empty) return setupBanner(data);
    const s = data.summary;
    const m = data.measures;
    const counts = data.issue_counts;
    const chart = (title, key) => card(title, '', `<div class="isd-dashboard-chart bdh-chart" data-chart="${key}"></div>`);
    return `${setupBanner(data)}
      <div class="isd-dashboard-kpi-row bdh-kpi-row">
        ${tile('Bell IoT data', s.iot_score, [['Shift ends pulled', pct(s.iot_coverage_pct)], ['Readings valid', pct(s.iot_validity_pct)], ['Machines reporting', `${num(s.iot_fresh_machines)} of ${num(s.machines)}`]], 'Coverage 50% · validity 40% · freshness 10%')}
        ${tile('Paper records', s.paper_score, [['Shifts captured', pct(s.paper_completeness_pct)], ['Entries valid', pct(s.paper_validity_pct)], ['Machine-shifts', num(s.shift_units)]], 'Completeness 50% · validity 50%')}
        ${tile('Paper vs Bell agreement', s.agreement_score, [['Engine hours', pct(m.hours.agree_pct)], ['Loads', pct(m.loads.agree_pct)], ['Diesel', pct(m.diesel.agree_pct)], ['Availability', pct(m.availability.agree_pct)]], 'Average of the measures that could be compared')}
      </div>
      <h2 class="bdh-h2">Paper vs Bell, by measure</h2>
      <div class="bdh-grid bdh-grid-measures">
        ${measureCard('hours', 'Engine hours', 'h', m.hours, 1)}
        ${measureCard('loads', 'Loads', 'loads', m.loads)}
        ${measureCard('diesel', 'Diesel', 'L', m.diesel)}
        ${measureCard('availability', 'Availability', '', m.availability)}
      </div>
      <div class="bdh-grid bdh-grid-charts">
        ${chart('Engine hours per day', 'hours')}${chart('Loads per day', 'loads')}${chart('Data health per day', 'health')}
      </div>
      <h2 class="bdh-h2">Machines <small>select a row to filter the issues</small></h2>
      ${machineTable(data.machines, state.asset, data.config || {})}
      <h2 class="bdh-h2">Issues to fix</h2>
      <div class="bdh-filters" role="group" aria-label="Filter issues by severity">
        <button class="btn btn-xs ${!state.severity ? 'btn-primary' : 'btn-default'}" data-sev="">All ${num(data.issues.length)}</button>
        ${Object.keys(SEVERITY_LABEL).map((k) => `<button class="btn btn-xs ${state.severity === k ? 'btn-primary' : 'btn-default'}" data-sev="${k}">${icon(k)} ${SEVERITY_LABEL[k]} ${num(counts[k])}</button>`).join('')}
        ${state.asset ? `<button class="btn btn-xs btn-default" data-clear-asset>Machine: ${esc((data.machines.find((x) => x.asset === state.asset) || {}).machine || state.asset)} ✕</button>` : ''}
        <button class="btn btn-xs btn-default bdh-csv">Download CSV</button>
      </div>
      <div class="bdh-issue-box">${issueList(data.issues, state)}</div>`;
  }

  function drawCharts(root, data) {
    if (data.empty || typeof frappe.Chart !== 'function') return;
    const labels = data.daily.map((d) => shortDate(d.date));
    const colors = [seriesColour('paper'), seriesColour('iot')].filter(Boolean);
    const make = (key, datasets, opts = {}) => {
      const el = root.find(`[data-chart="${key}"]`)[0];
      if (!el || !labels.length) return;
      new frappe.Chart(el, {
        data: { labels, datasets }, type: opts.type || 'bar', height: 220,
        ...(colors.length === 2 ? { colors } : {}),
        barOptions: { spaceRatio: 0.4 }, lineOptions: { dotSize: 4, regionFill: 0 },
        axisOptions: { xIsSeries: true, shortenYAxisNumbers: true },
        tooltipOptions: { formatTooltipY: (v) => (v == null ? '—' : `${num(v, opts.digits ?? 0)}${opts.suffix || ''}`) },
      });
    };
    const series = (field) => data.daily.map((d) => d[field] ?? 0);
    make('hours', [{ name: SERIES.paper.label, values: series('paper_hours') }, { name: SERIES.iot.label, values: series('iot_hours') }], { digits: 1, suffix: ' h' });
    make('loads', [{ name: SERIES.paper.label, values: series('paper_loads') }, { name: SERIES.iot.label, values: series('iot_loads') }], { suffix: ' loads' });
    make('health', [
      { name: 'Paper shifts captured %', values: data.daily.map((d) => d.paper_completeness_pct ?? 0) },
      { name: 'Bell shifts covered %', values: data.daily.map((d) => d.iot_coverage_pct ?? 0) },
    ], { type: 'line', suffix: '%' });
  }

  function issuesCsv(data) {
    const cols = ['severity', 'machine', 'date', 'shift', 'measure', 'message'];
    const q = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const body = [cols.join(','), ...data.issues.map((i) => cols.map((c) => q(i[c])).join(','))].join('\n');
    const blob = new Blob([body], { type: 'text/csv' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `bell-data-health-issues-${data.location}-${data.from_date}-${data.to_date}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  frappe.pages['bell-data-health'].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Bell Data Health'), single_column: true });
    const root = $('<div class="isd-dashboard bdh"></div>').appendTo(page.body);
    const state = { asset: null, severity: null, limit: 100 };
    let data = null;

    const site = page.add_field({ fieldname: 'location', label: __('Site'), fieldtype: 'Link', options: 'Location', default: DEFAULT_SITE, change: () => load() });
    const from = page.add_field({ fieldname: 'from_date', label: __('From'), fieldtype: 'Date', default: frappe.datetime.add_days(frappe.datetime.get_today(), -7), change: () => load() });
    const to = page.add_field({ fieldname: 'to_date', label: __('To'), fieldtype: 'Date', default: frappe.datetime.add_days(frappe.datetime.get_today(), -1), change: () => load() });
    page.set_primary_action(__('Refresh'), () => load(), 'refresh');
    page.add_menu_item(__('Machine IoT API'), () => frappe.set_route('machine-iot-api'));
    page.add_menu_item(__('API Bell Settings'), () => frappe.set_route('Form', 'API Bell Settings'));
    page.add_menu_item(__('Data Health Rules'), () => frappe.set_route('Form', 'Bell Data Health Settings'));

    const draw = () => {
      root.html(render(data, state));
      drawCharts(root, data);
    };
    const redrawIssues = () => {
      root.find('.bdh-issue-box').html(issueList(data.issues, state));
      root.find('.bdh-table tbody tr').each(function () { $(this).toggleClass('bdh-selected', this.dataset.asset === state.asset); });
    };

    root.on('click keydown', '.bdh-table tbody tr', function (e) {
      if (e.type === 'keydown' && e.key !== 'Enter') return;
      state.asset = state.asset === this.dataset.asset ? null : this.dataset.asset;
      state.limit = 100;
      draw();
      root.find('.bdh-issue-box')[0]?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    root.on('click', '[data-sev]', function () { state.severity = this.dataset.sev || null; state.limit = 100; draw(); });
    root.on('click', '[data-clear-asset]', () => { state.asset = null; draw(); });
    root.on('click', '.bdh-more', () => { state.limit += 100; redrawIssues(); });
    root.on('click', '.bdh-csv', () => issuesCsv(data));

    function load() {
      const args = { location: site.get_value(), from_date: from.get_value(), to_date: to.get_value() };
      if (!args.location || !args.from_date || !args.to_date) return;
      root.html(`<p class="bdh-muted">${__('Loading…')}</p>`);
      frappe.call({ method: 'is_production.production.page.bell_data_health.bell_data_health.get_report', args })
        .then((r) => { data = r.message; state.asset = null; draw(); })
        .catch(() => root.html(`<p class="bdh-muted">${__('Could not load the report.')}</p>`));
    }
    load();
  };

  // Exposed for tests.
  window.bellDataHealth = { render, issueList, statusOf };
})();
