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
    const UI = buildUI({
        call,
        show_alert: alert => alerts.push(alert),
        utils: {escape_html: value => String(value).replaceAll('<', '&lt;').replaceAll('>', '&gt;')},
        datetime: {str_to_user: value => value},
    }, {onLine: online}, translate, {error() {}});
    const ui = new UI();
    const input = {disabled: false};
    const truckWarning = {}, excavatorWarning = {}, header = {style: {}};
    const badge = {};
    const truck = {name: 'row', asset_name_truck: 'ADT1', asset_name_shoval: 'EX1', loads: 0};
    const card = {dataset: {rowName: 'row'}, style: {},
        querySelector: sel => ({'.truck-loads': input, '.truck-pbm-icon': {}, '.truck-breakdown-warning': truckWarning})[sel]};
    const excavatorIcon = {};
    const excavator = {dataset: {excavatorName: 'EX1'}, style: {}, querySelector: sel => ({
        '.excavator-pbm-icon': excavatorIcon, '.excavator-header': header,
        '.excavator-breakdown-warning': excavatorWarning,
    })[sel]};
    const wrap = {
        querySelector: () => badge,
        querySelectorAll: sel => ({'.truck-block': [card], '.excavator-block[data-excavator-name]': [excavator]})[sel] || [],
    };
    ui.frm = {is_new: () => true, fields_dict: {dnd_html_excavator_ui: {$wrapper: [wrap]}},
        doc: {name: 'local', location: 'Kriel Rehabilitation', prod_date: '2026-12-18', hour_slot: '09:00-10:00',
            month_prod_planning: 'MPP', truck_loads: [truck]}};
    return {ui, input, badge, excavator, excavatorIcon, alerts, card, header, truckWarning, excavatorWarning};
}

test('full-hour downtime on the assigned excavator locks card Loads', async () => {
    const f = fixture(async () => ({message: {EX1: {seconds: 3600, blocked: true}}}));
    await f.ui.refreshTruckDowntime();
    assert.equal(f.input.disabled, true);
    assert.equal(f.header.style.filter, 'grayscale(1)');
    assert.match(f.excavatorWarning.textContent, /Move allocated ADTs/);
    assert.equal(f.card.draggable, true);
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
    Loader.prototype.hideEquipmentDowntimeCards = () => {};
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

test('manual refresh shows partial downtime without greying the excavator or losing loads', async () => {
    const f = fixture(async () => ({message: {
        EX1: {seconds: 2400, blocked: false},
        ADT1: {seconds: 3540, blocked: false},
    }}));
    Object.assign(f.ui.frm.doc.truck_loads[0], {loads: 4, geo_mat_layer_truck: 'Midburden'});
    const before = structuredClone(f.ui.frm.doc);
    await f.ui.refreshTruckDowntime({manual: true});
    assert.equal(f.input.disabled, false);
    assert.equal(f.header.style.filter, '');
    assert.equal(f.excavatorIcon.hidden, false);
    assert.match(f.ui.equipmentDowntimeCard(f.ui.getEquipmentDowntime('EX1')), /40 min down/);
    assert.deepEqual(f.ui.frm.doc, before);
});

test('downtime icon hover and focus show only the readable summary for that machine', async () => {
    const f = fixture(async () => ({message: {
        EX1: {seconds: 2400, blocked: false, details: [{
            type: 'Breakdown', classification: '<Cooling>', start: '2026-12-21 10:20:00',
            end: '2026-12-21 11:03:00', resolution_summary: 'Internal note',
        }]},
        ADT1: {seconds: 3600, blocked: true, details: [{
            type: 'Breakdown', classification: 'Hydraulic', start: '2026-12-21 09:30:00', end: null,
        }]},
    }}));
    await f.ui.refreshTruckDowntime();
    const wrapper = f.ui.frm.fields_dict.dnd_html_excavator_ui.$wrapper;
    let options;
    wrapper.popover = settings => { options = settings; };
    wrapper.on = () => {};
    f.ui.setupEquipmentDowntimeCards();
    assert.equal(options.trigger, 'hover focus');
    assert.equal(options.container, 'body');
    const popup = asset => options.content.call({dataset: {downtimeAsset: asset}});
    const summary = popup('EX1');
    assert.match(summary, /40 min down/);
    assert.match(summary, /&lt;Cooling&gt;/);
    assert.match(summary, /10:20:00/);
    assert.match(summary, /11:03:00/);
    assert.doesNotMatch(summary, /<Cooling>|Internal note|Hydraulic/);
    assert.match(popup('ADT1'), /Hydraulic/);
    assert.match(popup('ADT1'), /Still open/);
    assert.equal(popup('unavailable'), '');
});

test('partial open breakdown warns both machines but leaves Loads editable', async () => {
    let open = true, had = true;
    const f = fixture(async () => ({message: {
        ADT1: {seconds: 3300, blocked: false, current_breakdown: open, had_breakdown: had},
        EX1: {seconds: 3300, blocked: false, current_breakdown: open, had_breakdown: had},
    }}));
    await f.ui.refreshTruckDowntime();
    assert.equal(f.input.disabled, false);
    assert.equal(f.card.style.filter, '');
    assert.match(f.truckWarning.textContent, /Currently on breakdown/);
    assert.match(f.excavatorWarning.textContent, /Currently on breakdown/);
    open = false;
    await f.ui.refreshTruckDowntime();
    assert.match(f.excavatorWarning.textContent, /Breakdown during this hour/);
    assert.equal(f.input.disabled, false);
    had = false;
    await f.ui.refreshTruckDowntime();
    assert.equal(f.truckWarning.hidden, true);
    assert.equal(f.excavatorWarning.hidden, true);
});
