(() => {
  const method = 'is_production.production.page.weather_planning_report.weather_planning_report.get_report';
  const tabs = ['Forecast', 'History', 'Seasonality'];
  const dateText = (date, opts = {day:'numeric', month:'short'}) =>
    new Date(date + 'T12:00:00Z').toLocaleDateString('en-ZA', {...opts,timeZone:'UTC'});
  const fmt = n => n == null ? '—' : Number(n).toLocaleString('en-ZA', {maximumFractionDigits:2});
  const sum = (rows, key) => rows.some(row => row[key] == null) ? null : rows.reduce((total, row) => total + row[key], 0);
  const metric = (label, value, detail = '', cls = '') =>
    `<div><small>${label}</small><strong class="${cls}">${value}</strong><small>${detail}</small></div>`;
  const row = (cells, cls = '') => `<tr class="${cls}">${cells.map(c => `<td>${c}</td>`).join('')}</tr>`;
  const table = (headers, rows) => `<div class="wp-scroll" tabindex="0"><table><thead><tr>${headers.map(h =>
    `<th scope="col">${h}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div>`;
  const rainfallLegend = '<div class="wp-legend"><span><i class="wp-actual"></i>Rainfall (mm)</span></div>';
  function chart(labels, values, secondary) {
    if (!labels.length) return '';
    const m = Math.max(0,...values.filter(v=>v!=null),...(secondary || []).map(x => x.value).filter(v=>v!=null));
    const step = Math.max(1, Math.ceil(m/4));
    const scale = 170/(4*step), width = Math.max(800, labels.length*32+52);
    const dx = (width-56)/labels.length;
    const marks = Array.from({length:5}, (_,i) => {
      const y = 190-i*42.5;
      return `<line x1="40" x2="${width-10}" y1="${y}" y2="${y}" stroke="#e5e9ef"/><text x="34" y="${y+4}" text-anchor="end" fill="#64748b">${i*step}</text>`;
    }).join('');
    const bar = (x,v,w,kind) => v == null ? `<text x="${x+w/2}" y="185" fill="#64748b" text-anchor="middle">?</text>` : `<rect x="${x}" y="${190-v*scale}" width="${w}" height="${v*scale}" rx="2" class="wp-${kind}"/>`;
    const bars = labels.map((l,i) => {
      const x = 45+i*dx, w = dx*(secondary?.length ? .32 : .60);
      const content = secondary ? bar(x,values[i],w,'average') + bar(x+w+3,secondary[i].value,w,secondary[i].kind) : bar(x,values[i],w,'actual');
      return content + ((i % Math.ceil(labels.length/24) === 0) ?
        `<text x="${x+dx*.32}" y="210" text-anchor="middle" fill="#64748b">${l}</text>` : '');
    }).join('');
    return `<div class="wp-scroll"><svg role="img" aria-label="Rainfall chart in millimetres" viewBox="0 0 ${width} 225" style="min-width:${Math.min(width, labels.length * 25+120)}px">${marks}${bars}</svg></div>`;
  }
  const panel = (body) => `<div class="wp-metrics">${body}</div>`;
  const risk = v => `<span class="${v ? 'wp-risk' : ''}">${fmt(v)}</span>`;
  function forecast(data, days, expanded) {
    const a = data.forecast;
    const radio = n => `<button type="button" data-days="${n}" aria-pressed="${n===days}">${n} days</button>`;
    const h = sum(a,'work'), plan = sum(a,'plan'), lost = sum(a,'lost'), rain = sum(a,'rain'), bcm = sum(a,'bcm');
    const attribution = {
      open_meteo:'<a href="https://open-meteo.com/">Open-Meteo</a>',
      visual_crossing:'<a href="https://www.visualcrossing.com/">Visual Crossing Weather</a>',
    }[data.forecast_source];
    const live = Boolean(attribution);
    const controls = `<nav aria-label="Forecast horizon">${radio(7)}${radio(14)}</nav>`;
    const quality = data.forecast_coverage;
    const savedNote = data.forecast_saved_at ? `<p><small>Saved ${data.forecast_saved_at} (ERP time).</small></p>` : '';
    const warning = quality ? `<p role="status">${quality.stale?'Saved forecast is stale (over 8 hours old), or its saved time is unavailable. ':''}${quality.missing?`${quality.missing} of ${quality.expected} requested forecast dates are missing or incomplete. No gap was filled.`:''}</p>` : '';
    if (!a.length) return controls + savedNote + warning + '<p role="status">' + (data.forecast_source === 'not_configured'
      ? 'Weather coordinates are not enabled for this site.' : data.forecast_source === 'waiting_for_schedule'
      ? 'Waiting for the first saved forecast. Check the LAB scheduler if it does not appear.'
      : data.forecast_coverage ? 'No applicable complete saved forecast is available. No provider request was made.'
      : 'The weather provider is currently unavailable. No forecast is shown.') + '</p>';
    return controls + savedNote + warning
      + (live ? panel(metric('Forecast precipitation',fmt(rain)+' mm','','wp-blue'))
          + `<p><small>Weather data provided by ${attribution}. Rain chance is the maximum hourly precipitation probability. Production estimates are not connected. ${a.length} dates available.${data.forecast_source==='visual_crossing'?' The outlook starts today.':''}</small></p>`
          : panel(metric('Expected rainfall',fmt(rain)+' mm','','wp-blue')+metric('Expected lost hours',fmt(lost)+' h','','wp-risk')
        +metric('Forecast working hours',fmt(h)+' h','Original plan: '+fmt(plan)+' h')+metric('Forecast production',fmt(bcm),'BCM')))
      + '<h3>Expected daily rainfall (mm)</h3>'+rainfallLegend+chart(a.map(x=>dateText(x.date)),a.map(x=>x.rain))
      + '<h3>Daily production outlook</h3><small>Select a date to expand hourly rainfall.</small>'
      + table(['Date (SAST)','Rain chance','Rain mm','Plan h','Lost h','Work h','BCM'], a.map((x,i) => {
        const open = expanded===i;
        const b = `<button type="button" class="wp-expand" data-expand="${i}" aria-expanded="${open}">${open?'▾':'▸'} ${dateText(x.date)}</button>`;
        return row([b,x.chance == null ? '—' : fmt(x.chance)+'%',`<span class="wp-blue">${fmt(x.rain)}</span>`,fmt(x.plan),risk(x.lost),fmt(x.work),fmt(x.bcm)])
          +(open?`<tr class="wp-hour"><td colspan="7"><h3>Hourly rainfall: ${dateText(x.date)} (SAST)</h3><small>${live?'Model forecast. Bars are labelled by the start of each one-hour interval.':'Illustrative hourly distribution.'} Hours are calendar hours: 00–05 is the prior night shift; 18–23 begins the next night shift.</small>${chart(x.hourly.map((_,j)=>String(j).padStart(2,'0')),x.hourly)}<small>Day shift 06:00–18:00 · Night shift 18:00–06:00</small></td></tr>`:'');
      }).join('')+row(['Total','—',fmt(rain),fmt(plan),risk(lost),fmt(h),fmt(bcm)],'wp-total'))
      + (live ? '' : `<p class="wp-controls"><label>Demo planned BCM/hour <input name="rate" type="number" min="0" max="1000000" step="any" value="${data.rate}"></label></p>`);
  }
  function history(data) {
    const rows = data.history;
    const day = d => dateText(d, {day:'numeric',month:'short',year:'numeric'});
    const real = data.history_source === 'visual_crossing';
    const dates = `<p data-date-range-error class="wp-error" role="alert"></p>
      <small role="status">Showing ${day(data.start)} to ${day(data.end)} (SAST)</small>`;
    const c = data.history_coverage || {present:rows.filter(x=>x.rain!=null).length,expected:rows.length,missing:0,total:sum(rows,'rain'),rain_days:rows.filter(x=>x.rain>0).length};
    const coverage = real ? `<p><small>Provider-reported rainfall from
      <a href="https://www.visualcrossing.com/">Visual Crossing Weather</a>.
      ${c.present} of ${c.expected} requested days have readings; ${c.missing} have no saved reading. A dry day is 0 mm; ? marks days with no reading. These are not mine-gauge readings.
      Provider data may be revised. Production losses are not connected.</small></p>` : '';

    return dates+coverage
      + panel(metric(real?'Rainfall on stored days':'Rainfall',fmt(real?c.total:sum(rows,'rain'))+' mm','','wp-blue')+metric('Rain days',real?c.rain_days:rows.filter(x=>x.rain>0).length)
        +(real?'':metric('Lost hours',fmt(sum(rows,'lost'))+' h','','wp-risk')))
      + (real?'<h3>Stored daily rainfall estimates (mm) · Provider-reported</h3>':'<h3>Recorded daily rainfall (mm)</h3>')
        +rainfallLegend+chart(rows.map(x=>dateText(x.date)),rows.map(x=>x.rain))
      + (real?'<h3>Stored rainfall by date</h3>'+table(['Date','Rain mm'],rows.map(x=>row([dateText(x.date),x.rain==null?'No reading yet':x.rain===0?'0 (no rain)':fmt(x.rain)])).join(''))
         :'<h3>Weather and production history</h3>'+table(['Date','Rain mm','Lost hours','Est. BCM lost'],rows.map(x=>row([dateText(x.date),fmt(x.rain),risk(x.lost),fmt(x.bcm)])).join('')));
  }

  function season(data) {
    const {years,rows} = data.seasonality;
    const mtd = rows.find(x=>x.kind==='MTD');
    const label = d=>dateText(d,{month:'short',year:'2-digit'});
    const real = data.seasonality.source === 'visual_crossing';
    const coverage = real ? `<p><small><a href="https://www.visualcrossing.com/">Visual Crossing</a> provider-reported rainfall. ${data.seasonality.present} saved days available${data.seasonality.first_date?` (${data.seasonality.first_date} to ${data.seasonality.last_date})`:''}. Each comparison requires all days in all five completed calendar years. Missing comparisons stay blank; ? marks unavailable chart values.</small></p>` : '';
    const shortArchive = real && rows.some(x=>x.baseline==null);
    return '<h3>Seasonal rainfall outlook</h3>'
      + `<small>${years[0]}–${years[4]} average versus ${data.today.slice(0,4)} actual and upcoming months</small>` + coverage
      + (shortArchive ? '<p role="status">Archive too short or incomplete for five-year comparisons. No seasonal estimate is available for incomplete months. Backfill requires a separately approved quota budget.</p>' : '')
      + '<p class="wp-legend"><span><i class="wp-average"></i>5-year average</span><span><i class="wp-actual"></i>Current year rainfall</span><span><i class="wp-estimate"></i>Seasonal estimate</span></p>'
      + chart(rows.map(x=>label(x.date)+(x.kind==='MTD'?'*':'')),rows.map(x=>x.baseline),
        rows.map(x=>({value:x.actual??x.estimate,kind:x.actual==null?'estimate':'actual'})))
      + (mtd ? `<small>* Month to date: ${fmt(mtd.actual)} mm versus ${fmt(mtd.baseline)} mm over the same first ${mtd.days} ${real?'completed ':''}calendar days in each previous year (or the whole month in shorter years).${real?' Today is excluded.':''}</small>` : '')
      + '<h3>Monthly rainfall and coverage</h3>'
      + table(['Month','Current year mm','5-year average mm','Estimate mm',...(real?['Current days','Historical days']:[])],rows.map(x=>row([
          dateText(x.date,{month:'long',year:'numeric'}),fmt(x.actual),fmt(x.baseline),fmt(x.estimate),
          ...(real?[x.kind==='Estimate'?'—':`${x.actual_present}/${x.actual_expected}`,`${x.baseline_present}/${x.baseline_expected}`]:[])
        ])).join(''))
      + '<p><small>Seasonal estimates are historical averages, not confirmed weather forecasts. Incomplete current-month totals are blank.</small></p>';

  }
  frappe.pages['weather-planning-report'].on_page_load = wrapper => {
    const page = frappe.ui.make_app_page({parent:wrapper,title:__('Weather Planning Report'),single_column:true});
    const root = $('<section class="wp-report"></section>').appendTo(page.main);
    const body = $('<div></div>').appendTo(root);
    const field = page.add_field({fieldtype:'Link',options:'Location',fieldname:'site',label:__('Site'),reqd:1,change:()=>refresh()});
    const from = page.add_field({fieldtype:'Date',fieldname:'start_date',label:__('Start Date')});
    const to = page.add_field({fieldtype:'Date',fieldname:'end_date',label:__('End Date')});
    const apply = page.add_field({fieldtype:'Button',fieldname:'apply_dates',label:__('Apply Dates'),
      click:()=>applyHistoryRange(from.get_value(),to.get_value())});
    if (frappe.user.has_role('System Manager')) {
      page.set_secondary_action(__('Weather Planning Settings'), () => frappe.set_route('Form','Weather Planning Settings'));
    }
    for (const control of [from,to,apply]) control.$wrapper.toggle(false);
    const state = {days:7, expanded:-1, tab:'Forecast', rate:850};
    let data = null, request = 0;
    function render(focus) {
      if (!data) return;
      const showDates = state.tab === 'History';
      for (const control of [from,to,apply]) control.$wrapper.toggle(showDates);
      if (showDates) {from.set_value(data.start); to.set_value(data.end);}
      const buttons = tabs.map(t=>`<button data-tab="${t}" type="button" aria-pressed="${state.tab===t}">${t}</button>`).join('');
      const note = state.tab === 'Forecast' && data.forecast_source && data.forecast_source !== 'demo'
        ? 'Saved forecast archive · Production hours and BCM are not estimated.'
        : state.tab === 'History' && data.history_source === 'visual_crossing'
          ? 'Historical weather archive · No production records are modified.'
          : data.seasonality.source === 'visual_crossing' ? 'Saved rainfall seasonality · No simulated comparisons.' : 'Demonstration data · All figures in this view are simulated and are not approved MPP targets.';
      body.html(`<nav aria-label="Report view">${buttons}</nav><p class="wp-note">${note}</p>`
        +(state.tab==='Forecast'?forecast(data,state.days,state.expanded):state.tab==='History'?history(data):season(data)));
      if (focus) body.find(focus).trigger('focus');
    }
    async function refresh() {
      const token = ++request;
      const site = field.get_value();
      if (!site) {data=null; for (const control of [from,to,apply]) control.$wrapper.toggle(false); root.removeAttr('aria-busy'); body.text(__('Select a site to view the Weather Planning Report.')); return;}
      if (!data || data.site!==site) {data=null; state.expanded=-1; body.text(__('Loading…'));}
      root.attr('aria-busy','true');
      try {
        const {message} = await frappe.call({method,args:{site,days:state.days,rate:state.rate,start:state.start,end:state.end}});
        if (token!==request) return;
        if (!message || message.site !== site || !Array.isArray(message.forecast)) throw new Error('Invalid weather response');
        data = message; render();
      } catch {
        if (token===request) {
          if (data?.site && data.site !== site) data=null;
          if (!data) body.empty();
          body.find('.wp-error').remove();
          $('<p class="wp-error" role="alert"></p>').text(__('Unable to load data. Check site access, dates and the planned BCM/hour.')).prependTo(body);
        }
      } finally {
        if (token===request) root.removeAttr('aria-busy');
      }
    }
    body.on('click','[data-tab]',e=>{state.tab=e.currentTarget.dataset.tab;render(`[data-tab="${state.tab}"]`);});
    body.on('click','[data-days]',e=>{state.days=Number(e.currentTarget.dataset.days);state.expanded=-1;refresh();});
    body.on('click','[data-expand]',e=>{const i=Number(e.currentTarget.dataset.expand);state.expanded=state.expanded===i?-1:i;render(`[data-expand="${i}"]`);});
    function applyHistoryRange(start, end) {
      if (!data) return;
      const error = body.find('[data-date-range-error]');
      if (!start || !end) {error.text(__('Choose both dates.')); return;}
      if (start > end) {error.text(__('The From date must be on or before the To date.')); return;}
      if (end > data.today) {error.text(__('History dates cannot be in the future.')); return;}
      if ((Date.parse(end) - Date.parse(start)) / 86400000 >= 366) {
        error.text(__('Choose a range of up to 366 days.')); return;
      }
      error.text('');
      state.start = start; state.end = end;
      return refresh();
    }
    body.on('change','[name=rate]',e=>{state.rate=Number(e.currentTarget.value);refresh();});
    const defaultSite = frappe.defaults.get_user_default('Location');
    body.text(__('Select a site to view the Weather Planning Report.'));
    if (defaultSite) field.set_value(defaultSite);
  };
})();
if (!document.getElementById('wp-styles')) {
  const style=document.createElement('style');
  style.id='wp-styles';
  style.textContent=`
.wp-report{max-width:1000px;margin:24px auto;padding:24px;border:1px solid #e1e5eb;border-radius:14px;background:#fff;color:#243247;font:14px system-ui}
.wp-report h3{font-size:15px;margin:24px 0 12px}.wp-report small{color:#64748b}
.wp-report nav{display:flex;background:#f1f3f6;padding:4px;border-radius:8px;margin:16px 0;gap:4px}
.wp-report button,.wp-report input[type=date],.wp-report input[type=number]{font:inherit;padding:8px 12px;border:1px solid #dce1e8;border-radius:7px;background:white;color:inherit}
.wp-report nav button{flex:1;border:0;background:transparent}.wp-report nav button[aria-pressed=true]{background:#fff;box-shadow:0 1px 4px #0002;font-weight:600}
.wp-report .wp-metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:18px;padding:16px 0;border-bottom:1px solid #e8edf2}
.wp-report .wp-metrics strong{display:block;font-size:26px;margin:5px 0}.wp-report .wp-blue{color:#3478c6}.wp-report .wp-risk,.wp-report .wp-error{color:#b42318}
.wp-report .wp-scroll{overflow:auto}.wp-report table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}.wp-report td,.wp-report th{text-align:right;padding:11px 8px;border-bottom:1px solid #e8edf2;white-space:nowrap}
.wp-report td:first-child,.wp-report th:first-child{text-align:left}.wp-report th{font-size:12px;color:#64748b}.wp-report .wp-total{font-weight:bold;background:#f5f7fa}
.wp-report .wp-expand{border:0;background:transparent;padding:2px;color:#1e5f9f}.wp-report .wp-hour{background:#f6f9fd}.wp-report .wp-hour td{white-space:normal}
.wp-report svg{width:100%;height:auto;display:block;font-size:11px}.wp-report svg rect.wp-actual,.wp-report .wp-legend .wp-actual{fill:#3478c6;background:#3478c6}.wp-report svg rect.wp-average,.wp-report .wp-legend .wp-average{fill:#b0b8c4;background:#b0b8c4}
.wp-report svg rect.wp-estimate{fill:none;stroke:#3478c6;stroke-dasharray:3 2}.wp-report .wp-legend .wp-estimate{border:1px dashed #3478c6}
.wp-report .wp-legend{display:flex;gap:18px;flex-wrap:wrap;font-size:12px;color:#64748b}.wp-report .wp-legend i{display:inline-block;width:12px;height:12px;margin-right:5px;vertical-align:middle}
.wp-report .wp-controls{display:flex;gap:12px;align-items:end;flex-wrap:wrap}.wp-report .wp-site{display:block}.wp-report .wp-controls input[type=number]{width:120px}.wp-report .wp-note{font-size:12px;color:#475569}
.wp-report [data-date-range-error]{margin:6px 0}.wp-report [data-date-range-error]:empty{margin:0}
@media(max-width:600px){.wp-report{margin:0;padding:14px;border-radius:0}.wp-report td,.wp-report th{padding:8px 5px}}`;
  document.head.append(style);
}
