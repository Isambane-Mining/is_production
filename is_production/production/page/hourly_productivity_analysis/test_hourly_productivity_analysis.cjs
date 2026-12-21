const test = require('node:test');
const assert = require('node:assert/strict');
const {renderAnalysis, renderHourDetails, renderMobileAnalysis, renderProductivityTabs,renderMachineMatrix,renderExcavatorAvailabilityMatrix} = require('./hourly_productivity_analysis.js');

function fixture() {
  const cells = Array.from({length: 24}, (_, i) => ({label: `${(i+6)%24}:00`, category: 'red',
    actual_bcm: 0, target_bcm: 220, average_productive_hours: 1,
    has_record: false, record_status: 'missing', excavator_available: 1}));
  return {site: '<Koppie>', warnings: ['Missing <records>'], hours: cells.map(x=>x.label),
    rows: [{date: '2026-09-30', day: 'Wed', month: 'September 2026', month_key: '2026-09', plan_name: 'SEP', mpp_day_hours: 12, mpp_night_hours: 12, excavator_fleet: {production: 1, spare: 0, total: 1}, cells},
      {date: '2026-10-01', day: 'Thu', month: 'October 2026', month_key: '2026-10', plan_name: 'OCT', mpp_day_hours: 12, mpp_night_hours: 12, excavator_fleet: {production: 1, spare: 0, total: 1}, cells}],
    pie: {total_hours: 48, categories: Object.fromEntries(['green','amber','red','grey'].map(key=>
      [key,{hours:key==='red'?48:0,percent:key==='red'?100:0}]))}};
}

test('matrix renders grouped shifts, 24 hours per row, and month dividers', () => {
  const html = renderAnalysis(fixture());
  assert.ok(html.includes('DAY SHIFT'));
  assert.ok(html.includes('NIGHT SHIFT'));
  assert.equal((html.match(/class="hpa-cell /g) || []).length, 52);
  assert.equal((html.match(/class="hpa-month-divider"/g) || []).length, 2);
  assert.ok(html.includes('hpa-sticky-date'));
});

test('legend uses hour counts and percentages and escapes sources', () => {
  const html = renderAnalysis(fixture());
  assert.ok(html.includes('48 hours'));
  assert.ok(html.includes('100%'));
  assert.ok(html.includes('aria-expanded="false"'));

  assert.ok(html.includes('role="img"'));
});



test('Day and Night averages use completed recorded hours and include genuine zero BCM', () => {
  const data = fixture();
  const row = data.rows[0];

  row.cells.forEach((cell, index) => {
    cell.actual_bcm = index + 1;
    cell.completed = true;
    cell.has_record = true;
  });

  row.cells[1].completed = false;
  row.cells[2].has_record = false;
  row.cells[3].actual_bcm = 0;

  const html = renderAnalysis(data);

  // Day: (1 + 0 + 5 + ... + 12) / 10 = 6.9
  // Night: (13 + ... + 24) / 12 = 18.5
  assert.match(html, /hpa-day-average[^>]*>6[,.]9</);
  assert.match(html, /hpa-night-average[^>]*>18[,.]5</);
});

test('Hourly productivity legend appears above the matrix with two shift average columns', () => {
  const html = renderAnalysis(fixture());

  assert.ok(
    html.indexOf('aria-label="Proportion of hourly performance categories"') <
    html.indexOf('<table class="hpa-table')
  );

  assert.match(html, /Day Avg/);
  assert.match(html, /Night Avg/);
  assert.equal((html.match(/colspan="13"/g) || []).length, 2);
  assert.match(html, /hpa-analysis-scroll/);
});

test('hover card shows readable production metrics and only saved shift load times', () => {
  const row = fixture().rows[0];
  row.load_times = {Day:[{excavator:'<EX1>',first_load_time:'06:15',last_load_time:'17:45'},
    {excavator:'EX2',first_load_time:null,last_load_time:null},
    {excavator:'EX3',first_load_time:null,last_load_time:'17:30'}],
    Night:[{excavator:'NIGHT',first_load_time:'18:20',last_load_time:'05:50'}]};
  const cell = {...row.cells[0], start:'2026-09-30 06:00:00',end:'2026-09-30 07:00:00',
    actual_bcm:110,target_bcm:220,achievement:50,non_working_minutes:30};
  const html = renderHourDetails(row,cell,0);
  for (const label of ['2026-09-30','06:00–07:00','Actual Production','Production Target',
    'Target Achieved','50%','Excavators Available','Recording Status','No production record',
    'Fatigue / Non-working','30 minutes','&lt;EX1&gt;','06:15','17:45','17:30']) assert.ok(html.includes(label),label);
  assert.ok(!html.includes('EX2'));
  assert.ok(!html.includes('NIGHT'));
  assert.ok(!html.includes('—'));
  const night = renderHourDetails(row,cell,12);
  assert.ok(night.includes('NIGHT'));
  assert.ok(!night.includes('&lt;EX1&gt;'));
});

test('hover card keeps unknown achievement and availability distinct from zero', () => {
  const row = fixture().rows[0];
  const html = renderHourDetails(row,{...row.cells[0],achievement:null,excavator_available:null,
    non_working_minutes:0,record_status:'in_progress_missing'},0);
  assert.ok(html.includes('Not available'));
  assert.ok(html.includes('Hour in progress — no record yet'));
  assert.ok(!html.includes('Fatigue / Non-working'));
  assert.ok(!html.includes('Shift Load Times'));
});

test('hour cells expose accessible card controls and no native long tooltip', () => {
  const html = renderAnalysis(fixture());
  const cells = html.match(/<td class="hpa-cell [^>]+data-hpa-hour="[^"]+"[^>]*>/g);
  assert.ok(cells.every(cell=>cell.includes('tabindex="0"') && cell.includes('aria-haspopup="dialog"')));
  assert.ok(cells.every(cell=>!cell.includes(' title=')));
  assert.ok(html.includes('hpa-pie'));
  assert.ok(html.includes('hpa-legend'));
  assert.ok(!html.includes('Pie percentage ='));
  assert.ok(!html.includes('Missing and future cells remain in the denominator'));
});

test('partial-hour gradient preserves actual BCM and fatigue legend', () => {
  const data = fixture();
  Object.assign(data.rows[0].cells[0], {actual_bcm:123, non_working_minutes:30, segments:[
    {start_percent:0,end_percent:50,category:'grey'},
    {start_percent:50,end_percent:100,category:'red'}]});
  data.pie.categories.grey = {hours:.5,percent:1.04};
  const html = renderAnalysis(data);
  assert.ok(html.includes('linear-gradient(to right,#f5f5f5 0% 50%,#d63c4b 50% 100%)'));
  assert.ok(html.includes('>123'));
  assert.ok(html.includes('Fatigue / Non-working'));
  assert.ok(html.includes(Number(.5).toLocaleString(undefined,{maximumFractionDigits:2})+' hours'));
});

test('missing planning is rendered in report without a matrix or pie', () => {
  const html = renderAnalysis({rows:[],planning_error:{title:'Monthly Production Planning Not Found',
    issues:[{message:'No accessible production plan for <Koppie> for September 2026.'},
      {message:'No accessible production plan for October 2026.'}]}});
  assert.ok(html.includes('Monthly Production Planning Not Found'));
  assert.ok(html.includes('&lt;Koppie&gt;'));
  assert.ok(html.includes('October 2026'));
  assert.ok(!html.includes('hpa-pie'));
  assert.ok(!html.includes('<table'));
});

test('phone view shows both shifts, 24 buttons, a small four-category key and date selection', () => {
  const data=fixture();
  const before=JSON.stringify(data);
  const html=renderAnalysis(data);
  const mobile=html.match(/<section class="hpa-mobile"[\s\S]*?<\/section>/)?.[0] || '';
  assert.equal((mobile.match(/class="hpa-mobile-cell /g)||[]).length,24);
  assert.equal((mobile.match(/class="hpa-key-item"/g)||[]).length,4);
  assert.ok(mobile.includes('Day shift · 06:00–18:00'));
  assert.ok(mobile.includes('Night shift · 18:00–06:00 next day'));
  assert.ok(mobile.includes('class="hpa-mobile-date"'));
  assert.ok(mobile.includes('2026-09-30'));
  assert.ok(mobile.includes('2026-10-01'));
  assert.equal(JSON.stringify(data),before);
});

test('mobile date changes use existing hour details and the actual next calendar date', () => {
  const data=fixture();
  data.rows[1].cells=data.rows[1].cells.map(cell=>({...cell}));
  Object.assign(data.rows[1].cells[18],{start:'2026-10-02 00:00:00',end:'2026-10-02 01:00:00',
    actual_bcm:123,target_bcm:220,achievement:55.909,excavator_available:null});
  const html=renderMobileAnalysis(data,'test-card',1,18);
  assert.ok(html.includes('value="1" selected'));
  assert.ok(html.includes('2026-10-02 · 00:00–01:00'));
  assert.ok(html.includes('123 BCM'));
  assert.ok(html.includes('Not available'));
  assert.ok(html.includes('No production record'));
});

test('approved palette is shared by the matrix, pie and phone key without changing category counts', () => {
  const data=fixture();
  Object.assign(data.rows[0].cells[0],{category:'amber',segments:[]});
  Object.assign(data.rows[0].cells[1],{category:'red',segments:[]});
  const before=JSON.stringify(data.pie);
  const html=renderAnalysis(data);
  assert.ok(html.includes('#ff9f1c'));
  assert.ok(!html.includes('#ffe066'));
  assert.ok(!html.includes('Zero production'));
  assert.ok(html.includes('Green · 220 and above per production excavator'));
  assert.ok(html.includes('Orange · 200–219 per production excavator'));
  assert.ok(html.includes('Red · Below 200 per production excavator'));
  assert.ok(html.includes('#d63c4b'));
  assert.ok(!html.includes('#ffc000'));
  assert.equal(JSON.stringify(data.pie),before);
});

test('mobile preview escapes dates and empty data returns no selectable hours', () => {
  const data=fixture();
  data.rows[0].date='<img src=x onerror=alert(1)>';
  const html=renderMobileAnalysis(data);
  assert.ok(html.includes('&lt;img'));
  assert.ok(!html.includes('<img'));
  assert.ok(!renderMobileAnalysis({...data,rows:[]}).includes('hpa-mobile-cell'));
});


test('Excavator Avail renders all 24 hours and production plus spare fleet', () => {
  const hours = Array.from({length:24}, (_, i) => `${i}:00-${i+1}:00`);
  const categories = ['green', 'orange', 'red', 'unknown'];

  const cells = hours.map((label, i) => ({
    label,
    completed: true,
    has_record: i !== 3,
    available: i < 3 ? 3 - i : null,
    category: categories[i] || 'green',
    segments: i === 0 ? [
      {start_minute: 0, end_minute: 15, category: 'green'},
      {start_minute: 15, end_minute: 45, category: 'orange'},
      {start_minute: 45, end_minute: 60, category: 'green'}
    ] : [
      {start_minute: 0, end_minute: 60, category: categories[i] || 'green'}
    ]
  }));

  const html = renderExcavatorAvailabilityMatrix({
    site: 'Koppie',
    hours,
    rows: [{
      date: '2026-11-16',
      day: 'Mon',
      month: 'November 2026',
      month_key: '2026-11',
      fleet_total: 3,
      cells
    }]
  });

  assert.ok(html.includes('Production + Spare'));
  assert.doesNotMatch(html, /<th[^>]*>(Month|Total Fleet)<\/th>/);
  assert.match(html, /colspan="26"><span>November 2026/);
  assert.ok(html.includes('3 / 3'));
  assert.ok(html.includes('2 / 3'));
  assert.ok(html.includes('1 / 3'));
  assert.ok(html.includes('hm-green'));
  assert.ok(html.includes('hm-orange'));
  assert.ok(html.includes('hm-red'));
  assert.ok(html.includes('hm-neutral'));
  assert.ok(html.includes('linear-gradient(90deg'));
  assert.ok(html.includes('data-he-row="0"'));
  assert.ok(html.includes('data-he-hour="0"'));
  assert.ok(html.includes('aria-haspopup="dialog"'));
  assert.ok(html.includes('he-excavator-cell'));

  assert.equal((html.match(/class="hpa-cell hm-cell hm-hour-cell/g) || []).length, 24);
});

test('combined page presents Current, Historical and Machines in order with separate labelled panels', () => {
  const html=renderProductivityTabs();
  assert.ok(html.indexOf('Current Productivity Analysis') < html.indexOf('Hourly Productivity Analysis'));
  assert.ok(html.indexOf('Hourly Productivity Analysis') < html.indexOf('ADT Avail'));
  assert.match(html, /hpt-machines-panel/);
  assert.equal((html.match(/role="tab"/g)||[]).length,5);
  assert.equal((html.match(/role="tabpanel"/g)||[]).length,4);
  assert.ok(html.includes('aria-selected="true"'));
  assert.ok(html.includes('class="hpt-summary-panel"'));
  assert.ok(html.includes('class="hpt-analysis-panel"'));
});

test('machine matrix displays source ADT availability and distinct utilisation without performance categories', () => {
  const data=fixture();
  data.rows[0].production_fleet_total = 3;
  Object.assign(data.rows[0].cells[0],{
    completed:true, has_record:true,
    available:2.5, utilised:2, availability_verified:true,
    production_available:2.5,
    all_utilised:2
  });
  const before=JSON.stringify(data);
  const html=renderMachineMatrix(data);
  assert.ok(html.includes('class="hm-avail">2.5</span>'));
  assert.ok(html.includes('class="hm-used">2</span>'));
  assert.ok(!html.includes('hpa-green'));
  assert.ok(!html.includes('style="background:'));
  assert.equal(JSON.stringify(data),before);
});

test('machine matrix preserves unknown counts and suppresses pending and missing records', () => {
  const data=fixture();
  Object.assign(data.rows[0].cells[0],{completed:false,has_record:true,available:999,utilised:998});
  Object.assign(data.rows[0].cells[1],{completed:true,has_record:false,available:997,utilised:996});
  Object.assign(data.rows[0].cells[2],{completed:true,has_record:true,available:null,utilised:null});
  const html=renderMachineMatrix(data);
  assert.ok(!html.includes('999'));
  assert.ok(!html.includes('997'));
  assert.ok(html.includes('Non-production hours / fatigue / unavailable or unverified'));
  assert.ok(html.includes('—'));
});


test('shift averages expose accessible popup controls', () => {
  const data = fixture();
  const html = renderAnalysis(data);

  const averageCells = [
    ...html.matchAll(/<td class="hpa-cell hpa-shift-average[^"]*"[^>]*>.*?<\/td>/g)
  ].map(match => match[0]);

  assert.equal(averageCells.length, data.rows.length * 2);

  for (const cell of averageCells) {
    assert.match(cell, /data-hpa-row=/);
    assert.match(cell, /data-hpa-average-shift="(?:day|night)"/);
    assert.match(cell, /tabindex="0"/);
    assert.match(cell, /aria-haspopup="dialog"/);
    assert.doesNotMatch(cell, /data-hpa-hour=/);
  }

  const source = require('node:fs').readFileSync(
    require.resolve('./hourly_productivity_analysis.js'), 'utf8'
  );

  assert.equal(
    (source.match(/\.hpa-analysis-matrix \.hpa-cell:not\(\.hpa-shift-average\)/g) || []).length,
    5
  );
});


test('both shift-average tables use the same width as hourly columns', () => {
  const fs = require('node:fs');
  const path = require('node:path');

  const css = fs.readFileSync(
    path.resolve(__dirname, '../../../../is_production/public/css/dashboards.css'),
    'utf8'
  );

  const marker = '/* Consistent 64px shift-average columns */';
  const section = css.slice(css.indexOf(marker));

  for (const selector of [
    '.hm-availability-matrix .hpa-hour',
    '.hm-availability-matrix .hpa-cell',
    '.hpa-analysis-matrix .hpa-hour',
    '.hpa-analysis-matrix .hpa-cell'
  ]) {
    assert.ok(section.includes(selector), selector);
  }

  assert.match(section, /width: 64px !important/);
  assert.match(section, /min-width: 64px !important/);
  assert.match(section, /max-width: 64px !important/);
});


test('Hourly shift-average popup shows magnified BCM average and shift total', () => {
  const data = fixture();
  const row = data.rows[0];

  row.cells.forEach((cell,index) => {
    cell.actual_bcm = index + 1;
    cell.completed = true;
    cell.has_record = true;
  });

  const {renderShiftAverageDetails} = require('./hourly_productivity_analysis.js');

  const day = renderShiftAverageDetails(row,'day');
  assert.match(day,/Average BCM \/ productive hour/);
  assert.match(day,/6[,.]5/);
  assert.match(day,/78 BCM/);

  const night = renderShiftAverageDetails(row,'night');
  assert.match(night,/18[,.]5/);
  assert.match(night,/222 BCM/);

  const html = renderAnalysis(data);
  assert.match(html,/data-hpa-average-shift="day"/);
  assert.match(html,/data-hpa-average-shift="night"/);
});

test('ADT availability renders independent green and orange half-hour backgrounds', () => {
  const data = fixture();
  const cell = data.rows[0].cells[0];

  Object.assign(cell, {
    completed: true,
    has_record: true,
    available: 2,
    production_availability_segments: [
      {start_minute: 0, end_minute: 30, category: 'green'},
      {start_minute: 30, end_minute: 60, category: 'orange'}
    ]
  });

  const availability = renderMachineMatrix(data, null, 'availability');

  assert.ok(availability.includes(
    'linear-gradient(90deg,#22C55E 0% 50%,#F59E0B 50% 100%)'
  ));
  assert.ok(availability.includes('ADT Availability'));
  assert.ok(availability.includes('Production requirement met'));
  assert.ok(availability.includes('More than one ADT below requirement'));

  const utilisation = renderMachineMatrix(data, null, 'utilisation');
  assert.ok(!utilisation.includes('linear-gradient(90deg,#22C55E'));
});

test('shift averages use weighted productive hours and exclude fatigue time', () => {
  const data = fixture();
  const row = data.rows[0];

  row.cells.forEach(cell => {
    cell.completed = true;
    cell.has_record = true;
    cell.actual_bcm = 0;
    cell.average_productive_hours = 0;
  });

  // First hour: 50 BCM over 15 weighted productive minutes.
  Object.assign(row.cells[0], {
    actual_bcm: 50,
    average_productive_hours: 0.25
  });

  // Normal hour: 15 minutes fatigue leaves 45 productive minutes.
  Object.assign(row.cells[1], {
    actual_bcm: 150,
    average_productive_hours: 0.75
  });

  // Last hour: 45 weighted minutes, less 15 minutes fatigue.
  Object.assign(row.cells[11], {
    actual_bcm: 100,
    average_productive_hours: 0.5
  });

  const html = renderAnalysis(data);
  assert.match(html, /hpa-day-average[^>]*>200</);

  const {renderShiftAverageDetails} = require('./hourly_productivity_analysis.js');
  const details = renderShiftAverageDetails(row, 'day');

  assert.match(details, /Average BCM \/ productive hour/);
  assert.match(details, /200/);
  assert.match(details, /300 BCM/);
  assert.match(details, /1[,.]5 productive hours/);
});

test('ADT Util colour classification includes utilised spare machines', () => {
  const data = fixture();
  const row = data.rows[0];
  row.production_fleet_total = 8;
  row.fleet_total = 12;

  const cell = row.cells[0];
  Object.assign(cell, {
    completed: true,
    has_record: true,
    available: 8,
    utilised: 7,
    production_available: 8,
    production_utilised: 7,
    availability_verified: true,
    non_working_minutes: 0,
    all_available: 12,
    all_utilised: 10
  });

  const firstCell = html => html.match(
    /<td class="hpa-cell hm-cell hm-hour-cell[^"]*"/
  )?.[0] || '';

  let html = renderMachineMatrix(data);
  assert.match(firstCell(html), /hm-green/);

  cell.all_utilised = 7;
  html = renderMachineMatrix(data);
  assert.match(firstCell(html), /hm-red/);

  cell.all_utilised = 6;
  html = renderMachineMatrix(data);
  assert.match(firstCell(html), /hm-red/);
});



test('ADT Util displays scoped counts and uses the site cap for its percentages', () => {
  const data = fixture();
  const row = data.rows[0];

  row.production_fleet_total = 8;
  row.fleet_total = 10;
  row.mpp_day_hours = 9;
  row.mpp_night_hours = 0;
  data.machine_scope = 'all';

  for (const cell of row.cells) {
    Object.assign(cell, {
      completed: false,
      has_record: false,
      non_working_minutes: 0
    });
  }

  const examples = [
    {available: 8, utilised: 9},
    {available: 6, utilised: 6},
    {available: 6, utilised: 5}
  ];

  examples.forEach((example, index) => {
    Object.assign(row.cells[index], {
      completed: true,
      has_record: true,
      available: 10,
      utilised: example.utilised,
      availability_verified: true,
      production_available: example.available,
      production_utilised: example.utilised,
      all_available: 10,
      all_utilised: example.utilised
    });
  });

  const html = renderMachineMatrix(data);
  const cells = [
    ...html.matchAll(/<td class="hpa-cell hm-cell hm-hour-cell[^"]*"[^>]*>([\s\S]*?)<\/td>/g)
  ].slice(0, 3);

  assert.equal(cells.length, 3);

  assert.match(cells[0][0], /hm-green/);
  assert.doesNotMatch(cells[0][0], /hm-green-anomaly/);
  assert.match(cells[0][1], /hm-used">9<\/span>/);
  assert.match(cells[0][1], /hm-avail">10<\/span>/);

  assert.match(cells[1][0], /hm-red/);
  assert.match(cells[1][1], /hm-used">6<\/span>/);
  assert.match(cells[1][1], /hm-avail">10<\/span>/);

  assert.match(cells[2][0], /hm-red/);
  assert.match(cells[2][1], /hm-used">5<\/span>/);
  assert.match(cells[2][1], /hm-avail">10<\/span>/);

  assert.match(html, /112[,.]5%/);
  assert.match(html, /75[,.]0%/);
  assert.match(html, /62[,.]5%/);
  assert.match(html, /83[,.]3%/);
});

test('Spare ADT numbers use whole-site colours and keep neutral hours', () => {
  const data = machineMatrixFixtureForSpare();
  const html = renderMachineMatrix(data);
  const cells = [...html.matchAll(/<td class="[^"]*hm-hour-cell[^"]*"[^>]*>.*?<\/td>/gs)].map(m => m[0]);
  assert.match(cells[0], /hm-green(?:\s|")/);
  assert.match(cells[0], /hm-used">1<.*hm-avail">2</s);
  assert.match(cells[1], /hm-red(?:\s|")/);
  assert.match(cells[2], /hm-neutral/);
  assert.match(html, /Spare counts.*site production target/i);
});

function machineMatrixFixtureForSpare() {
  const cells = Array.from({length:24}, (_, i) => ({
    start:'2026-12-18 06:00:00', end:'2026-12-18 07:00:00', label:'06–07',
    completed:true, has_record:i!==2, availability_verified:true,
    available:2, utilised:1, all_available:10, all_utilised:i===0?8:3
  }));
  return {site:'Kriel',machine_scope:'spare',hours:cells.map(c=>c.label),
    rows:[{date:'2026-12-18',month:'December 2026',month_key:'2026-12',day:'Fri',
      production_fleet_total:8,fleet_total:2,cells}]};
}

const {createSharedProductivityFilters} = require('./hourly_productivity_analysis.js');
const control = value => ({get_value:() => value});
test('site and dates travel between tabs without copying local options', () => {
  const shared = createSharedProductivityFilters();
  const values = {site:control('Kriel'),from_date:control('2026-12-01'),to_date:control('2026-12-17'),shift:control('Night')};
  shared.record(values, 'site');
  shared.record(values, 'from_date');
  assert.deepEqual(shared.valuesFor({site:control(null),date:control(null),shift:control('Day')}),{site:'Kriel',date:'2026-12-17'});
  shared.record({date:control('2026-12-18')},'date');
  assert.deepEqual(shared.valuesFor(values),{site:'Kriel',from_date:'2026-12-01',to_date:'2026-12-18'});
  shared.record({site:control('Koppie')},'site');
  shared.record({...values,to_date:control('2026-11-01')},'to_date');
  assert.deepEqual(shared.valuesFor(values),{site:'Koppie',from_date:'2026-12-01',to_date:'2026-12-18'});
  shared.record({date:control('2026-11-30')},'date');
  assert.deepEqual(shared.valuesFor(values),{site:'Koppie',from_date:'2026-11-30',to_date:'2026-11-30'});
});


test('bottom ADT Util averages use the same 85 percent threshold as shift averages', () => {
  const data = machineMatrixFixtureForSpare();
  data.machine_scope = 'all';
  data.rows[0].mpp_day_hours = 12;
  data.rows[0].mpp_night_hours = 12;
  for (const [i,cell] of data.rows[0].cells.entries()) {
    cell.all_utilised = i === 0 ? 8 : 6;
    cell.target_bcm = 100;
  }
  const bottom = renderMachineMatrix(data).split('hm-filtered-average-row')[1];
  assert.match(bottom, /hm-average-meets-target">100\.0%/);
  assert.match(bottom, /hm-average-below-target">75\.0%/);
});

test('only positive calendar-day rain creates a date button; hour details remain production-only', () => {
  const data = fixture();
  data.rows[0].rainfall_mm = 0.1;
  data.rows[1].rainfall_mm = 0;
  for (const [html, markerCount] of [[renderAnalysis(data),2], [renderMobileAnalysis(data),1],
    [renderMachineMatrix(data,null,'availability'),1], [renderMachineMatrix(data,null,'utilisation'),1],
    [renderExcavatorAvailabilityMatrix(data),1]]) {
    assert.equal((html.match(/<button[^>]*class="hpa-rain-mark"/g) || []).length, markerCount);
    assert.match(html, /aria-label="View rainfall for 2026-09-30"/);
    assert.match(html, /data-hpa-rain-mm="0.1"/);
    assert.doesNotMatch(html, /View rainfall for 2026-10-01/);
  }
  data.rows[1].rainfall_mm = null;
  assert.doesNotMatch(renderMobileAnalysis(data, 'hour', 1), /hpa-rain-mark/);

  const row = data.rows[0];
  const hour = {...row.cells[18],rainfall_date:'2026-10-01',rainfall_mm:0};
  const {renderMachineDetails,renderExcavatorAvailabilityDetails} = require('./hourly_productivity_analysis.js');
  for (const render of [renderHourDetails, (r,c,i)=>renderMachineDetails(r,c,i,'availability'),
    renderMachineDetails,renderExcavatorAvailabilityDetails]) {
    assert.doesNotMatch(render(row,hour,18),/Rainfall|No rainfall data/i);
  }
});

test('the historical hourly matrix keeps month separators, not a Month column', () => {
  const html = renderAnalysis(fixture());
  assert.doesNotMatch(html, /hpa-sticky-month|>Month<\/th>/);
  assert.match(html, /colspan="28"><span>September 2026/);
  assert.match(html, /colspan="2" class="hpa-filtered-average-label"/);
});

test('ADT Util omits the Month column and keeps a two-column average label', () => {
  const data = {site: 'Koppie', hours: [], rows: [{date:'2026-12-18', day:'Fri', month:'December 2026', month_key:'2026-12', cells:[]}]};
  const html = renderMachineMatrix(data, 'utilisation');
  assert.doesNotMatch(html, /<th[^>]*>Month<\/th>/);
  assert.match(html, /colspan="29"><span>December 2026/);
  assert.match(html, /colspan="2" class="hm-filtered-average-label"/);
});
