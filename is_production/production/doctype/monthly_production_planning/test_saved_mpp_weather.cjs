const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function grid(hostname = 'juan.isambane.co.za') {
  let html, rpc, popup;
  const slots = new Map();
  const renders = [];
  const wrapper = {
    html(value) { html = value; slots.clear(); },
    find(selector) {
      if (selector !== '.mpp-weather-slot') return { get() {} };
      return { each(fn) {
        for (const m of html.matchAll(/<span class="mpp-weather-slot" data-row="([^"]+)">/g)) {
          fn(0, { dataset: { row: m[1] }, set innerHTML(text) { slots.set(m[0], text); } });
        }
      } };
    },
    on() { return this; }, off() { return this; },
  };
  const frm = {
    doc: {
      name: 'mpp-1', location: 'Klipfontein', shift_system: '2x12Hour',
      monthly_target_bcm: 100000,
      month_prod_days: [{ name: 'day-1', shift_start_date: '2026-12-17', shift_day_hours: 9, shift_night_hours: 9 }],
    },
    get_field() { return { $wrapper: wrapper }; },
    is_new() { return false; },
    set_value() { assert.fail('The weather overlay must not save or change form fields'); },
  };
  const context = {
    console: { log() {}, warn() {}, error() {} },
    window: { location: { hostname } },
    frappe: {
      ui: { form: { on() {} } },
      msgprint: args => { popup = args; },
      utils: { escape_html: v => String(v).replaceAll('&', '&amp;').replaceAll('<', '&lt;') },
      call: async options => { renders.push(options); return { message: await rpc() }; },
    },
    __: (value, args = []) => value.replace(/\{(\d+)\}/g, (_, idx) => args[idx]),
  };
  vm.runInNewContext(fs.readFileSync(`${__dirname}/monthly_production_planning.js`, 'utf8'), context);
  context.getMPPDaysMetaColumns = () => [
    { fieldname: 'shift_start_date', label: 'Date' },
    { fieldname: 'shift_day_hours', label: 'Day', editable: true, inputType: 'number', step: '0.01' },
    { fieldname: 'shift_night_hours', label: 'Night' },
  ];
  context.renderMonthProdDaysHTML(frm);
  return { frm, context, calls: renders,
    get popup() { return popup; },
    open() { context.showSavedMPPWeather(frm, "day-1"); },
    get html() { return [...slots].reduce((out, [tag, text]) => out.replace(tag + '</span>', tag + text + '</span>'), html); },
    respond(fn) { rpc = fn; }
  };
}

const response = (day, night) => ({
  enabled: true, site: 'Klipfontein', shift_system: '2x12Hour', saved_at: '2026-12-17 05:00',
  rows: { '2026-12-17': { shift_day_hours: day, shift_night_hours: night } },
});
const over = (state, rest = {}) => ({ state, start: '2026-12-17 06:00', end: '2026-12-17 18:00', planned_hours: 9, ...rest });

test('existing editable/read-only cells show date-labelled, escaped, non-persisted weather', async () => {
  const g = grid();
  const original = JSON.stringify(g.frm.doc);
  g.respond(() => response(over('hourly', { rain: 6, calendar: [{ date: '2026-12-17', chance: 62 }] }), over('hourly', { rain: 0 })));
  await g.context.refreshSavedMPPWeather(g.frm);
  assert.equal(g.calls[0].type, 'GET');
  assert.deepEqual(JSON.parse(JSON.stringify(g.calls[0].args)), { plan_name: 'mpp-1' });
  assert.match(g.html, /mpp-edit/);
  assert.match(g.html, /mpp-readonly/);
  assert.equal((g.html.match(/class="mpp-weather-trigger"/g) || []).length, 1);
  assert.doesNotMatch(g.html, /6 mm|0 mm|<details/);
  g.open();
  assert.match(g.popup.title, /Rain forecast/);
  assert.match(g.popup.message, /Day/);
  assert.match(g.popup.message, /6 mm/);
  assert.doesNotMatch(g.popup.message, /Night/);
  assert.match(g.popup.message, /Peak hourly rain chance: 62%/);
  assert.match(g.popup.message, /2026-12-17 06:00/);
  assert.equal(JSON.stringify(g.frm.doc), original);
});

test('dry, unavailable and stale forecasts have no marker; an unsaved shift change clears it', async () => {
  const g = grid();
  for (const item of [over('unavailable'), over('stale'), over('hourly', { rain: 0 })]) {
    g.respond(() => response(item));
    await g.context.refreshSavedMPPWeather(g.frm);
    assert.doesNotMatch(g.html, /class="mpp-weather-trigger"/);
  }
  g.respond(() => response(undefined, over('hourly', { rain: 2 })));
  await g.context.refreshSavedMPPWeather(g.frm);
  assert.match(g.html, /class="mpp-weather-trigger"/);
  g.frm.doc.month_prod_days[0].shift_night_hours = 0;
  g.context.renderMonthProdDaysHTML(g.frm);
  assert.doesNotMatch(g.html, /class="mpp-weather-trigger"/);
});

test('daily-only forecast stays on calendar dates and its text is escaped', async () => {
  const g = grid();
  g.respond(() => response(over('daily', { calendar: [{ date: '2026-12-17<script>', rain: 4, chance: 52 }] })));
  await g.context.refreshSavedMPPWeather(g.frm);
  g.open();
  assert.match(g.popup.message, /Calendar-day forecast/);
  assert.match(g.popup.message, /2026-12-17&lt;script>/);
  assert.match(g.popup.message, /4 mm/);
  assert.doesNotMatch(g.popup.message, /<script>/);
});

test('no request outside LAB, for new forms, or old response after a site switch', async () => {
  const live = grid('live.example.test');
  await live.context.refreshSavedMPPWeather(live.frm);
  assert.equal(live.calls.length, 0);
  const g = grid();
  g.frm.is_new = () => true;
  await g.context.refreshSavedMPPWeather(g.frm);
  assert.equal(g.calls.length, 0);
  g.frm.is_new = () => false;
  let finish;
  g.respond(() => new Promise(resolve => { finish = resolve; }));
  const request = g.context.refreshSavedMPPWeather(g.frm);
  g.frm.doc.location = 'Koppie';
  finish(response(over('hourly', { rain: 99 })));
  await request;
  assert.doesNotMatch(g.html || '', /99 mm/);
});

test('a hidden 3x8 morning column still has a forecast in the date cell', async () => {
  const g = grid();
  g.frm.doc.shift_system = '3x8Hour';
  g.frm.doc.month_prod_days[0].shift_morning_hours = 8;
  g.respond(() => ({
    ...response(), shift_system: '3x8Hour',
    rows: { '2026-12-17': { shift_morning_hours: over('hourly', { rain: 2, planned_hours: 8 }) } },
  }));
  await g.context.refreshSavedMPPWeather(g.frm);
  assert.match(g.html, /class="mpp-weather-trigger"/);
  g.open();
  assert.match(g.popup.message, /Morning/);
  assert.match(g.popup.message, /2 mm/);
  assert.doesNotMatch(g.html, /data-fieldname="shift_morning_hours"/);
});

test('Frappe can compile MPP when the doctype file and its hook both supply the script', () => {
  const script = fs.readFileSync(`${__dirname}/monthly_production_planning.js`, 'utf8');
  assert.doesNotThrow(() => new Function(script + '\n;\n' + script));
});
