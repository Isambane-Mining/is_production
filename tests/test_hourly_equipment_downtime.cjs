const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const file = fs.readFileSync(path.join(__dirname, '../is_production/public/js/hourly_production_ui.js'), 'utf8');
const start = file.indexOf('    truckDowntimeKey()');
const end = file.indexOf('    createTruckCard(', start);
assert.ok(start >= 0 && end > start);
const buildUI = new Function('frappe', 'navigator', '__', 'console',
    'return class { ' + file.slice(start, end) + ' }');
const translate = (value, args) => args ? value.replace('{0}', args[0]) : value;

function fixture(call, online = true) {
    const alerts = [];
    const UI = buildUI({call, show_alert: alert => alerts.push(alert)}, {onLine: online}, translate, {error() {}});
    const ui = new UI();
    const input = {disabled: false};
    const badge = {};
    const truck = {name: 'row', asset_name_truck: 'ADT1', asset_name_shoval: 'EX1', loads: 0};
    const card = {dataset: {rowName: 'row'}, style: {},
        querySelector: sel => ({'.truck-loads': input, '.truck-pbm-icon': {}})[sel]};
    const excavator = {dataset: {excavatorName: 'EX1'}, style: {}, querySelector: () => ({})};
    const wrap = {
        querySelector: () => badge,
        querySelectorAll: sel => ({'.truck-block': [card], '.excavator-block[data-excavator-name]': [excavator]})[sel] || [],
    };
    ui.frm = {is_new: () => true, fields_dict: {dnd_html_excavator_ui: {$wrapper: [wrap]}},
        doc: {name: 'local', location: 'Kriel Rehabilitation', prod_date: '2026-12-18', hour_slot: '09:00-10:00',
            month_prod_planning: 'MPP', truck_loads: [truck]}};
    return {ui, input, badge, excavator, alerts};
}

test('assigned excavator breakdown locks card Loads', async () => {
    const f = fixture(async () => ({message: {EX1: {seconds: 900, blocked: true}}}));
    await f.ui.refreshTruckDowntime();
    assert.equal(f.input.disabled, true);
    assert.equal(f.excavator.style.filter, 'grayscale(1)');
});
test('wait for status and keep Loads locked after lookup failure', async () => {
    let reject;
    const f = fixture(() => new Promise((_, fail) => { reject = fail; }));
    const refresh = f.ui.refreshTruckDowntime();
    assert.equal(f.input.disabled, true);
    reject(new Error('offline'));
    await refresh;
    assert.equal(f.input.disabled, true);
    assert.match(f.badge.textContent, /couldn.t check/i);
});
test('successful check permits Loads after both machines clear', async () => {
    const f = fixture(async () => ({message: {ADT1: {seconds: 600, blocked: false}}}));
    await f.ui.refreshTruckDowntime();
    assert.equal(f.input.disabled, false);
    assert.equal(f.badge.hidden, true);
});
test('older failure cannot lock a newer hour with a successful check', async () => {
    let fail;
    const f = fixture(({args}) => args.hour_slot === '09:00-10:00'
        ? new Promise((_, reject) => { fail = reject; }) : Promise.resolve({message: {}}));
    const first = f.ui.refreshTruckDowntime();
    f.ui.frm.doc.hour_slot = '10:00-11:00';
    await f.ui.refreshTruckDowntime();
    fail(new Error('old'));
    await first;
    assert.equal(f.input.disabled, false);
    assert.equal(f.badge.hidden, true);
});
test('offline and malformed status do not allow Loads', async () => {
    for (const online of [false, true]) {
        const f = fixture(async () => ({}), online);
        await f.ui.refreshTruckDowntime();
        assert.equal(f.input.disabled, true);
        assert.match(f.badge.textContent, /couldn.t check/i);
    }
});

test('new hour rechecks late allocations and the refresh button preserves edits', async () => {
    const calls = [];
    let click, finishFirst;
    const first = new Promise(resolve => { finishFirst = resolve; });
    const f = fixture(({args}) => {
        calls.push(args);
        if (calls.length === 1) return first;
        return {message: calls.length === 2 ? {ADT1: {blocked: true, seconds: 3600}} : {}};
    });
    const wrapper = f.ui.frm.fields_dict.dnd_html_excavator_ui.$wrapper;
    wrapper.empty = wrapper.append = () => {};
    const button = {};
    wrapper[0].querySelector = sel => sel === '.refresh-equipment-status' ? button : f.badge;
    const container = html => ({
        find(selector) {
            assert.ok(html.includes(selector.slice(1)));
            return {on(event, handler) { assert.equal(event, 'click'); click = handler; }};
        },
    });
    const load = file.slice(file.indexOf('    async loadUI()'), file.indexOf('    // Static method'));
    const Loader = new Function('$', '__', 'console', 'return class {' + load + '}')(
        container, translate, {log() {}, error(error) { throw error; }}
    );
    f.ui.loadUI = Loader.prototype.loadUI;
    f.ui.getAssetsByCategory = async () => [];
    f.ui.getHourlyExcludedAssets = async () => new Set();
    f.ui.loadExcavatorUI = f.ui.loadDozersUI = () => {};
    const loading = f.ui.loadUI();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(calls[0].production_name, null);
    assert.equal(button.disabled, true);
    await f.ui.loadUI();
    finishFirst({message: {}});
    await loading;
    assert.equal(calls.length, 2);
    assert.equal(f.input.disabled, true);
    assert.equal(button.disabled, false);
    Object.assign(f.ui.frm.doc.truck_loads[0], {loads: 4, geo_mat_layer_truck: 'Midburden'});
    const before = structuredClone(f.ui.frm.doc);
    await click();
    assert.equal(calls.length, 3);
    assert.equal(f.input.disabled, false);
    assert.deepEqual(f.ui.frm.doc, before);
    assert.equal(f.alerts.length, 1);
});
