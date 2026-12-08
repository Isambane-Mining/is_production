/* Bell Data Health: Bell IoT data (pulled by the Engineering app) and how it compares with the paper records. Read-only. */
(() => {
  const DEFAULT_SITE = 'Klipfontein';
  const SERIES = { iot: { label: 'Bell IoT', colour: '#257de0' }, paper: { label: 'Paper', colour: '#f47230' } };
  const STATUS = {
    good: { colour: '#0aac23', icon: '●', label: 'Healthy' },
    warning: { colour: '#fbb315', icon: '◆', label: 'Watch' },
    serious: { colour: '#f18a59', icon: '▲', label: 'Poor' },
    critical: { colour: '#dc3c3d', icon: '✖', label: 'Critical' },
  };
  const SEVERITY_LABEL = { critical: 'Critical', serious: 'Serious', warning: 'Warning' };

  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const num = (v, d = 0) => (v == null ? '—' : Number(v).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: 0 }));
  const pct = (v) => (v == null ? '—' : `${num(v, 0)}%`);
  const signedPct = (v) => { if (v == null) return '—'; const r = Math.round(v); return r === 0 ? '0%' : `${r > 0 ? '+' : ''}${num(r, 0)}%`; };
  const statusOf = (score) => (score == null ? null : score >= 90 ? 'good' : score >= 75 ? 'warning' : score >= 50 ? 'serious' : 'critical');
  const shortDate = (d) => (d ? frappe.datetime.str_to_user(String(d).slice(0, 10)) : '');

  function badge(score) {
    const s = statusOf(score);
    if (!s) return '<span class="bdh-badge bdh-muted">No data</span>';
    return `<span class="bdh-badge" style="--c:${STATUS[s].colour}"><i aria-hidden="true">${STATUS[s].icon}</i>${num(score, 0)}<span class="bdh-sr"> ${STATUS[s].label}</span></span>`;
  }

  function tile(title, score, lines, hint) {
    const s = statusOf(score);
    return `<section class="bdh-tile" ${s ? `style="--c:${STATUS[s].colour}"` : ''}>
      <h3>${esc(title)}</h3>
      <div class="bdh-hero">${score == null ? '—' : num(score, 0)}<small>/100</small></div>
      <div class="bdh-state">${s ? `<i aria-hidden="true">${STATUS[s].icon}</i> ${STATUS[s].label}` : 'No data yet'}</div>
      <dl>${lines.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join('')}</dl>
      ${hint ? `<p class="bdh-hint">${esc(hint)}</p>` : ''}
    </section>`;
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
    return notes.length ? `<div class="bdh-banner" role="note">${notes.map((n) => `<p>${n}</p>`).join('')}</div>` : '';
  }

  function measureCard(key, title, unit, m, digits = 0) {
    if (!m) return '';
    const unitText = m.unit === 'machine-period' ? `machines compared over ${num(m.days)} machine-days of Bell fuel data` : 'machine-shifts compared';
    const totals = key === 'availability'
      ? `<p class="bdh-totals">${num(m.compared - m.within)} shift(s) where paper and Bell disagree on whether the machine worked</p>`
      : `<div class="bdh-pair">
          <span><i style="background:${SERIES.paper.colour}" aria-hidden="true"></i>Paper <b>${num(m.paper_total, digits)}</b> ${esc(unit)}</span>
          <span><i style="background:${SERIES.iot.colour}" aria-hidden="true"></i>Bell <b>${num(m.iot_total, digits)}</b> ${esc(unit)}</span>
          <span class="bdh-diff">Paper ${signedPct(m.diff_pct)} vs Bell</span>
        </div>`;
    return `<section class="bdh-measure">
      <h4>${esc(title)}</h4>
      <div class="bdh-agree">${pct(m.agree_pct)} <small>within tolerance</small></div>
      ${totals}
      <p class="bdh-n">${num(m.compared)} ${unitText}</p>
    </section>`;
  }

  function machineTable(rows, selected) {
    if (!rows.length) return '';
    const cell = (paper, iot, diff, d = 0) => (paper == null && iot == null ? '—'
      : `${num(paper, d)} / ${num(iot, d)}${diff != null ? `<small class="${Math.abs(diff) > 10 ? 'bdh-off' : ''}">${signedPct(diff)}</small>` : ''}`);
    return `<div class="bdh-table-wrap"><table class="bdh-table">
      <caption class="bdh-sr">Data health per Bell machine</caption>
      <thead><tr><th>Machine</th><th>Bell data health</th><th>Last reading</th><th>Paper health</th>
        <th title="Paper / Bell over compared shifts">Engine h<br><small>paper / Bell</small></th>
        <th>Loads<br><small>paper / Bell</small></th><th>Diesel L<br><small>issued / Bell used</small></th>
        <th>Availability<br><small>mismatches</small></th></tr></thead>
      <tbody>${rows.map((m) => `<tr data-asset="${esc(m.asset)}" class="${selected === m.asset ? 'bdh-selected' : ''}" tabindex="0">
        <th scope="row">${esc(m.machine)}<small>${esc(m.model || '')}</small></th>
        <td>${badge(m.iot.score)}<small>${num(m.iot.readings)}/${num(m.iot.expected_readings)} shift ends pulled · ${pct(m.iot.validity_pct)} valid</small></td>
        <td>${m.iot.last_reading ? `${esc(frappe.datetime.prettyDate(m.iot.last_reading))}` : 'Never'}${m.iot.fresh ? '' : ' <span class="bdh-off">stale</span>'}</td>
        <td>${badge(m.paper.score)}<small>${pct(m.paper.completeness_pct)} captured · ${pct(m.paper.validity_pct)} valid</small></td>
        <td>${cell(m.hours.paper, m.hours.iot, m.hours.diff_pct, 1)}${m.hours.meter_drift != null && Math.abs(m.hours.meter_drift) > 1 ? `<small>meter ${m.hours.meter_drift > 0 ? '+' : ''}${num(m.hours.meter_drift, 1)} h</small>` : ''}</td>
        <td>${m.loads.compared ? cell(m.loads.paper, m.loads.iot, m.loads.diff_pct) : '—'}</td>
        <td>${cell(m.diesel.paper, m.diesel.iot, m.diesel.diff_pct)}</td>
        <td>${m.availability.compared ? `${num(m.availability.mismatches)} <small>of ${num(m.availability.compared)}</small>` : '—'}</td>
      </tr>`).join('')}</tbody></table></div>`;
  }

  function issueList(issues, filter) {
    const shown = issues.filter((i) => (!filter.asset || i.asset === filter.asset) && (!filter.severity || i.severity === filter.severity));
    const limit = filter.limit || 100;
    if (!shown.length) return '<p class="bdh-empty">No issues for this selection.</p>';
    return `<ul class="bdh-issues">${shown.slice(0, limit).map((i) => `<li style="--c:${STATUS[i.severity].colour}">
        <span class="bdh-sev"><i aria-hidden="true">${STATUS[i.severity].icon}</i>${SEVERITY_LABEL[i.severity]}</span>
        <span class="bdh-who">${esc(i.machine)}${i.date ? ` · ${esc(shortDate(i.date))}` : ''}${i.shift ? ` ${esc(i.shift)}` : ''}</span>
        <span class="bdh-what"><b>${esc(i.measure)}</b> ${esc(i.message)}</span></li>`).join('')}</ul>
      ${shown.length > limit ? `<button class="btn btn-xs btn-default bdh-more">Show ${Math.min(100, shown.length - limit)} more of ${shown.length - limit}</button>` : ''}`;
  }

  function render(data, state) {
    if (data.empty) return setupBanner(data);
    const s = data.summary;
    const m = data.measures;
    const counts = data.issue_counts;
    return `${setupBanner(data)}
      <div class="bdh-tiles">
        ${tile('Bell IoT data', s.iot_score, [['Shift ends pulled', pct(s.iot_coverage_pct)], ['Readings valid', pct(s.iot_validity_pct)], ['Machines reporting', `${num(s.iot_fresh_machines)} of ${num(s.machines)}`]], 'Coverage 50% · validity 40% · freshness 10%')}
        ${tile('Paper records', s.paper_score, [['Shifts captured', pct(s.paper_completeness_pct)], ['Entries valid', pct(s.paper_validity_pct)], ['Machine-shifts', num(s.shift_units)]], 'Completeness 50% · validity 50%')}
        ${tile('Paper vs Bell agreement', s.agreement_score, [['Engine hours', pct(m.hours.agree_pct)], ['Loads', pct(m.loads.agree_pct)], ['Diesel', pct(m.diesel.agree_pct)], ['Availability', pct(m.availability.agree_pct)]], 'Average of the measures that could be compared')}
      </div>
      <h2 class="bdh-h2">Paper vs Bell, by measure</h2>
      <div class="bdh-measures">
        ${measureCard('hours', 'Engine hours', 'h', m.hours, 1)}
        ${measureCard('loads', 'Loads', 'loads', m.loads)}
        ${measureCard('diesel', 'Diesel', 'L', m.diesel)}
        ${measureCard('availability', 'Availability', '', m.availability)}
      </div>
      <div class="bdh-charts">
        <section><h3>Engine hours per day</h3><div class="bdh-chart" data-chart="hours"></div></section>
        <section><h3>Loads per day</h3><div class="bdh-chart" data-chart="loads"></div></section>
        <section><h3>Data health per day</h3><div class="bdh-chart" data-chart="health"></div></section>
      </div>
      <h2 class="bdh-h2">Machines <small>select a row to filter the issues</small></h2>
      ${machineTable(data.machines, state.asset)}
      <h2 class="bdh-h2">Issues to fix</h2>
      <div class="bdh-filters" role="group" aria-label="Filter issues by severity">
        <button class="btn btn-xs ${!state.severity ? 'btn-primary' : 'btn-default'}" data-sev="">All ${num(data.issues.length)}</button>
        ${Object.keys(SEVERITY_LABEL).map((k) => `<button class="btn btn-xs ${state.severity === k ? 'btn-primary' : 'btn-default'}" data-sev="${k}"><i aria-hidden="true" style="color:${STATUS[k].colour}">${STATUS[k].icon}</i> ${SEVERITY_LABEL[k]} ${num(counts[k])}</button>`).join('')}
        ${state.asset ? `<button class="btn btn-xs btn-default" data-clear-asset>Machine: ${esc((data.machines.find((x) => x.asset === state.asset) || {}).machine || state.asset)} ✕</button>` : ''}
        <button class="btn btn-xs btn-default bdh-csv">Download CSV</button>
      </div>
      <div class="bdh-issue-box">${issueList(data.issues, state)}</div>`;
  }

  function drawCharts(root, data) {
    if (data.empty || typeof frappe.Chart !== 'function') return;
    const labels = data.daily.map((d) => shortDate(d.date));
    const make = (key, datasets, opts = {}) => {
      const el = root.find(`[data-chart="${key}"]`)[0];
      if (!el || !labels.length) return;
      new frappe.Chart(el, {
        data: { labels, datasets }, type: opts.type || 'bar', height: 220,
        colors: [SERIES.paper.colour, SERIES.iot.colour],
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

  const CSS = `
  .bdh{--bdh-gap:16px;color:var(--text-color);padding-bottom:40px}
  .bdh-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
  .bdh-banner{border:1px solid var(--border-color);border-left:4px solid #fbb315;background:var(--card-bg);border-radius:8px;padding:10px 14px;margin-bottom:var(--bdh-gap)}
  .bdh-banner p{margin:4px 0}
  .bdh-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:var(--bdh-gap)}
  .bdh-tile{background:var(--card-bg);border:1px solid var(--border-color);border-top:4px solid var(--c,var(--border-color));border-radius:8px;padding:14px 16px}
  .bdh-tile h3{font-size:13px;color:var(--text-muted);margin:0 0 6px;font-weight:600;text-transform:uppercase;letter-spacing:.04em}
  .bdh-hero{font-size:40px;font-weight:700;line-height:1}
  .bdh-hero small{font-size:14px;color:var(--text-muted);font-weight:400;margin-left:2px}
  .bdh-state{margin:6px 0 10px;font-weight:600}.bdh-state i{color:var(--c)}
  .bdh-tile dl{display:grid;grid-template-columns:1fr auto;gap:2px 12px;margin:0}
  .bdh-tile dt{font-weight:400;color:var(--text-muted)}.bdh-tile dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}
  .bdh-hint{font-size:11px;color:var(--text-muted);margin:8px 0 0}
  .bdh-h2{font-size:16px;margin:28px 0 10px}.bdh-h2 small{font-size:12px;color:var(--text-muted);font-weight:400;margin-left:8px}
  .bdh-measures{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:var(--bdh-gap)}
  .bdh-measure{background:var(--card-bg);border:1px solid var(--border-color);border-radius:8px;padding:12px 14px}
  .bdh-measure h4{margin:0 0 4px;font-size:14px}
  .bdh-agree{font-size:26px;font-weight:700}.bdh-agree small{font-size:12px;font-weight:400;color:var(--text-muted)}
  .bdh-pair{display:flex;flex-direction:column;gap:2px;margin-top:6px;font-variant-numeric:tabular-nums}
  .bdh-pair i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px}
  .bdh-diff{color:var(--text-muted)}.bdh-n,.bdh-totals{font-size:12px;color:var(--text-muted);margin:6px 0 0}
  .bdh-charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:var(--bdh-gap);margin-top:var(--bdh-gap)}
  .bdh-charts section{background:var(--card-bg);border:1px solid var(--border-color);border-radius:8px;padding:12px 8px 0}
  .bdh-charts h3{font-size:13px;margin:0 8px;font-weight:600}
  .bdh-table-wrap{overflow-x:auto;border:1px solid var(--border-color);border-radius:8px;background:var(--card-bg)}
  .bdh-table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
  .bdh-table th,.bdh-table td{padding:8px 10px;border-bottom:1px solid var(--border-color);vertical-align:top;text-align:left;font-weight:400}
  .bdh-table thead th{font-size:12px;color:var(--text-muted);font-weight:600;white-space:nowrap}
  .bdh-table tbody th{font-weight:600}
  .bdh-table small{display:block;color:var(--text-muted);font-size:11px}
  .bdh-table tbody tr{cursor:pointer}.bdh-table tbody tr:hover,.bdh-table tbody tr.bdh-selected{background:var(--fg-hover-color, rgba(37,125,224,.08))}
  .bdh-off{color:#dc3c3d}
  .bdh-badge{display:inline-flex;align-items:center;gap:4px;font-weight:700}.bdh-badge i{color:var(--c);font-style:normal}
  .bdh-muted{color:var(--text-muted);font-weight:400}
  .bdh-filters{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}.bdh-csv{margin-left:auto}
  .bdh-issues{list-style:none;padding:0;margin:0;border:1px solid var(--border-color);border-radius:8px;background:var(--card-bg)}
  .bdh-issues li{display:grid;grid-template-columns:110px 200px 1fr;gap:10px;padding:7px 12px;border-bottom:1px solid var(--border-color);border-left:3px solid var(--c)}
  .bdh-issues li:last-child{border-bottom:0}
  .bdh-sev{font-weight:600}.bdh-sev i{color:var(--c);margin-right:5px;font-style:normal}
  .bdh-who{color:var(--text-muted)}
  .bdh-more{margin-top:8px}.bdh-empty{color:var(--text-muted)}
  @media (max-width:760px){.bdh-issues li{grid-template-columns:1fr}}
  `;

  frappe.pages['bell-data-health'].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Bell Data Health'), single_column: true });
    if (!document.getElementById('bdh-style')) $('<style id="bdh-style">').text(CSS).appendTo(document.head);
    const root = $('<div class="bdh"></div>').appendTo(page.body);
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
      root.html(`<p class="bdh-empty">${__('Loading…')}</p>`);
      frappe.call({ method: 'is_production.production.page.bell_data_health.bell_data_health.get_report', args })
        .then((r) => { data = r.message; state.asset = null; draw(); })
        .catch(() => root.html(`<p class="bdh-empty">${__('Could not load the report.')}</p>`));
    }
    load();
  };

  // Exposed for tests.
  window.bellDataHealth = { render, issueList, statusOf };
})();
