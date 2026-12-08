// Run: node --test tests/diesel_receipt/
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const SCAN = {
    fields: {
        location: {value: 'Klipfontein', read_as: 'K/E', status: 'ok'},
        asset_name: {value: 'IS0126', read_as: 'ISU126', status: 'ok'},
        diesel_receipt_tank: {value: 'Klipfontein-KLP Main Tank', read_as: null, status: 'ok'},
        date_time_diesel_receipt: {value: '2026-11-26 16:39:00', read_as: '26/11/2026 16H39', status: 'ok'},
        bowser_plant_hours_km: {value: 6193, read_as: '6193', status: 'ok'},
        open_reading_ltrs: {value: 29699417, read_as: '-29699417', status: 'ok'},
        close_reading_ltrs: {value: 29708844, read_as: '29708844', status: 'ok'},
        employee_name: {value: '2742', read_as: '2742', status: 'ok'},
        diesel_receipt: {value: '06567', read_as: 'I 06567', status: 'ok'},
    },
    warnings: [],
    notes: ["Site 'K/E' taken from bowser IS0126's location: Klipfontein."],
};

function fixture(doc = {}) {
    const events = {}, calls = [], dialogs = [], set = [], alerts = [], queries = {};
    const frm = {
        doctype: 'Diesel Receipt',
        doc: {name: 'new-diesel-receipt-1', docstatus: 0, diesel_: '/private/files/06567.pdf', ...doc},
        set_query: (field, fn) => { queries[field] = fn; },
        add_custom_button: () => {},
        set_value: async (field, value) => {
            set.push(field);
            frm.doc[field] = value;
            if (events['Diesel Receipt'][field]) events['Diesel Receipt'][field](frm);
        },
        trigger: name => events['Diesel Receipt'][name](frm),
        is_new: () => true,
    };
    const context = {
        __: (s, args) => (args ? s.replace(/\{(\d+)\}/g, (_, i) => args[i]) : s),
        frappe: {
            ui: {
                form: {on: (doctype, handlers) => { events[doctype] = handlers; }},
                Dialog: function(opts) { this.opts = opts; this.show = () => dialogs.push(this); this.hide = () => {}; },
            },
            call: opts => { calls.push(opts); return Promise.resolve({message: SCAN}); },
            meta: {get_label: (dt, f) => f, get_docfield: (dt, f) => ({fieldname: f, fieldtype: 'Data'})},
            // Like Frappe v16 on the live site: HTML for links, a bare number for numeric fields.
            format: (value, df) => (typeof value === 'number' ? value : `<a href="#">${value}</a>`),
            utils: {escape_html: s => String(s).replace(/</g, '&lt;')},
            show_alert: msg => alerts.push(msg),
            msgprint: () => {},
        },
    };
    const source = fs.readFileSync(path.join(__dirname,
        '../../is_production/production/doctype/diesel_receipt/diesel_receipt.js'), 'utf8');
    vm.runInNewContext(source, context);
    return {events: events['Diesel Receipt'], frm, calls, dialogs, set, alerts, queries};
}

const flush = () => new Promise(resolve => setImmediate(resolve));

test('attaching a scan reads it and opens the review dialog', async () => {
    const f = fixture();
    f.events.diesel_(f.frm);
    await flush();
    assert.equal(f.calls.length, 1);
    assert.match(f.calls[0].method, /diesel_receipt\.scan_receipt$/);
    assert.deepEqual({...f.calls[0].args}, {file_url: '/private/files/06567.pdf', docname: 'new-diesel-receipt-1'});
    assert.equal(f.dialogs.length, 1);
    const html = f.dialogs[0].opts.fields[0].options;
    assert.match(html, /ISU126/);
    assert.match(html, /IS0126/);
    assert.match(html, /29699417/);       // number formatted without crashing
    assert.doesNotMatch(html, /<a href/); // link HTML stripped
});

test('removing the attachment or a submitted receipt does not scan', () => {
    const removed = fixture({diesel_: ''});
    removed.events.diesel_(removed.frm);
    const submitted = fixture({docstatus: 1});
    submitted.events.diesel_(submitted.frm);
    assert.equal(removed.calls.length + submitted.calls.length, 0);
});

test('Fill in Form sets Site before the bowser and computes litres dispensed', async () => {
    const f = fixture();
    f.events.diesel_(f.frm);
    await flush();
    await f.dialogs[0].opts.primary_action({overwrite: 0});
    assert.ok(f.set.indexOf('location') < f.set.indexOf('asset_name'));
    assert.equal(f.frm.doc.litres_dispensed, 9427);
    assert.equal(f.frm.doc.diesel_receipt, '06567');
    assert.equal(f.alerts.length, 1);
});

test('values the user already typed are kept unless they tick Replace', async () => {
    const keep = fixture({bowser_plant_hours_km: 6200});
    keep.events.diesel_(keep.frm);
    await flush();
    assert.equal(keep.dialogs[0].opts.fields[1].hidden, false);
    await keep.dialogs[0].opts.primary_action({overwrite: 0});
    assert.equal(keep.frm.doc.bowser_plant_hours_km, 6200);

    const replace = fixture({bowser_plant_hours_km: 6200});
    replace.events.diesel_(replace.frm);
    await flush();
    await replace.dialogs[0].opts.primary_action({overwrite: 1});
    assert.equal(replace.frm.doc.bowser_plant_hours_km, 6193);
});

test('bowser filter follows the current Site, including on existing receipts', () => {
    const f = fixture({location: 'Klipfontein'});
    f.events.setup(f.frm);
    assert.deepEqual({...f.queries.asset_name().filters}, {asset_category: 'Diesel Bowsers', location: 'Klipfontein'});
    f.frm.doc.location = 'Gwab';
    assert.equal(f.queries.asset_name().filters.location, 'Gwab');
});
