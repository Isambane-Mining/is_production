// Run: node --test tests/diesel_receipt/test_form.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const CROP = 'data:image/jpeg;base64,/9j/4AAQSkZJRg==';

const SCAN = {
    fields: {
        diesel_receipt: {value: '06567', read_as: '106567', status: 'ok'},
        location: {value: 'Klipfontein', read_as: null, status: 'ok'},
        asset_name: {value: 'IS0126', read_as: null, status: 'ok'},
        diesel_receipt_tank: {value: 'Klipfontein-KLP Main Tank', read_as: null, status: 'ok'},
        employee_name: {value: '2742', read_as: null, status: 'check'},
        date_time_diesel_receipt: {value: '2026-11-25 00:00:00', read_as: null, status: 'check'},
        bowser_plant_hours_km: {value: null, read_as: null, status: 'type'},
        open_reading_ltrs: {value: null, read_as: null, status: 'type'},
        close_reading_ltrs: {value: null, read_as: null, status: 'type'},
    },
    warnings: [],
    notes: ['Date estimated from receipts 06560 (20/11/2026) and 06575 (30/11/2026).'],
    crops: {
        receipt_number: CROP, date: CROP, time: CROP, fleet_no: CROP, hours_km: CROP,
        opening: CROP, closing: CROP, total_litres: CROP, received_by: CROP, issued_by: CROP,
    },
};

function fixture(doc = {}, scan = SCAN) {
    const events = {}, calls = [], dialogs = [], set = [], alerts = [], queries = {}, descriptions = {}, intro = {text: null};
    const shown = [];  // what was put up or closed, in order
    const frm = {
        doctype: 'Diesel Receipt',
        doc: {name: 'new-diesel-receipt-1', docstatus: 0, diesel_: '/private/files/06567.pdf', ...doc},
        set_query: (field, fn) => { queries[field] = fn; },
        set_df_property: (field, prop, value) => { if (prop === 'description') descriptions[field] = value; },
        set_intro: (text) => { intro.text = text; },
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
                Dialog: function(opts) {
                    // Like Frappe: defaults are set (and onchange fired) while the dialog is built.
                    this.opts = opts;
                    this.values = Object.fromEntries(opts.fields.filter(f => f.default !== undefined).map(f => [f.fieldname, f.default]));
                    opts.fields.forEach(f => f.onchange && f.onchange());
                    this.get_value = name => this.values[name];
                    this.show = () => { dialogs.push(this); shown.push('dialog'); };
                    this.hide = () => {};
                },
            },
            call: opts => { calls.push(opts); return Promise.resolve({message: JSON.parse(JSON.stringify(scan))}); },
            meta: {get_label: (dt, f) => f, get_docfield: (dt, f) => ({fieldname: f, fieldtype: 'Data'})},
            // Like Frappe v16 on the live site: HTML for links, a bare number for numeric fields.
            format: (value) => (typeof value === 'number' ? value : `<a href="#">${value}</a>`),
            utils: {escape_html: s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;')},
            show_alert: msg => alerts.push(msg),
            msgprint: () => {},
            hide_msgprint: () => shown.push('messages closed'),
        },
    };
    const source = fs.readFileSync(path.join(__dirname,
        '../../is_production/production/doctype/diesel_receipt/diesel_receipt.js'), 'utf8');
    vm.runInNewContext(source, context);
    return {events: events['Diesel Receipt'], frm, calls, dialogs, set, alerts, queries, descriptions, intro, shown};
}

const flush = () => new Promise(resolve => setImmediate(resolve));

async function attach(f) {
    f.events.diesel_(f.frm);
    await flush();
}

test('attaching a scan reads it, shows crops under fields and opens the dialog', async () => {
    const f = fixture();
    await attach(f);
    assert.equal(f.calls.length, 1);
    assert.match(f.calls[0].method, /diesel_receipt\.scan_receipt$/);
    assert.deepEqual({...f.calls[0].args}, {file_url: '/private/files/06567.pdf', docname: 'new-diesel-receipt-1'});
    for (const field of ['open_reading_ltrs', 'close_reading_ltrs', 'bowser_plant_hours_km', 'litres_dispensed', 'asset_name']) {
        assert.match(f.descriptions[field], /<img class="diesel-scan-crop img-fluid" src="data:image\/jpeg;base64,/, field);
    }
    assert.equal((f.descriptions.date_time_diesel_receipt.match(/<img/g) || []).length, 2); // date and time
    assert.equal(f.dialogs.length, 1);
    assert.deepEqual(f.shown, ['messages closed', 'dialog']);  // an open message would cover it
});

test('the dialog lists only suggestions, not the fields to type', async () => {
    const f = fixture();
    await attach(f);
    const html = f.dialogs[0].opts.fields[0].options;
    assert.match(html, /Klipfontein/);
    assert.match(html, /IS0126/);
    assert.doesNotMatch(html, /open_reading_ltrs/);
    assert.doesNotMatch(html, /<a href/); // link HTML from frappe.format stripped
    assert.match(html, /Date estimated from receipts 06560/);
});

test('Fill in Form sets Site before the bowser and leaves readings for the clerk', async () => {
    const f = fixture();
    await attach(f);
    await f.dialogs[0].opts.primary_action({overwrite: 0});
    assert.ok(f.set.indexOf('location') < f.set.indexOf('asset_name'));
    assert.equal(f.frm.doc.diesel_receipt, '06567');
    assert.equal(f.frm.doc.open_reading_ltrs, undefined);
    assert.ok(!f.set.includes('open_reading_ltrs'));
});

test('values the clerk already typed are kept unless they tick Replace', async () => {
    const keep = fixture({employee_name: '2741'});
    await attach(keep);
    assert.equal(keep.dialogs[0].opts.fields[1].hidden, false);
    await keep.dialogs[0].opts.primary_action({overwrite: 0});
    assert.equal(keep.frm.doc.employee_name, '2741');

    const replace = fixture({employee_name: '2741'});
    await attach(replace);
    await replace.dialogs[0].opts.primary_action({overwrite: 1});
    assert.equal(replace.frm.doc.employee_name, '2742');
});

test('removing the attachment clears the crops; submitted receipts are not scanned', async () => {
    const f = fixture();
    await attach(f);
    f.frm.doc.diesel_ = '';
    f.events.diesel_(f.frm);
    assert.equal(f.descriptions.open_reading_ltrs, '');
    assert.equal(f.calls.length, 1);

    const submitted = fixture({docstatus: 1});
    await attach(submitted);
    assert.equal(submitted.calls.length, 0);
});

test('only genuine JPEG crops are put on the page', async () => {
    const bad = JSON.parse(JSON.stringify(SCAN));
    bad.crops.opening = 'javascript:alert(1)';
    bad.crops.closing = 'data:image/jpeg;base64,AAAA" onerror="alert(1)';
    const f = fixture({}, bad);
    await attach(f);
    assert.equal(f.descriptions.open_reading_ltrs, '');
    assert.equal(f.descriptions.close_reading_ltrs, '');
    assert.match(f.descriptions.bowser_plant_hours_km, /<img/);
});

test('bowser filter follows the current Site', () => {
    const f = fixture({location: 'Klipfontein'});
    f.events.setup(f.frm);
    assert.deepEqual({...f.queries.asset_name().filters}, {asset_category: 'Diesel Bowsers', location: 'Klipfontein'});
    f.frm.doc.location = 'Gwab';
    assert.equal(f.queries.asset_name().filters.location, 'Gwab');
});

test('no CSS in the form script: styles live in public/css/dashboards.css', () => {
    const source = fs.readFileSync(path.join(__dirname,
        '../../is_production/production/doctype/diesel_receipt/diesel_receipt.js'), 'utf8');
    assert.doesNotMatch(source, /style\s*=|\.css\(|\.style\./);
    const css = fs.readFileSync(path.join(__dirname, '../../is_production/public/css/dashboards.css'), 'utf8');
    for (const cls of ['.diesel-scan-crop', '.diesel-scan-list']) assert.ok(css.includes(cls), cls);
});

test('new receipts ask for the scan first, until one is attached', async () => {
    const f = fixture({diesel_: ''});
    f.events.refresh(f.frm);
    assert.equal(f.intro.text, 'Attach scan first, please.');

    f.frm.doc.diesel_ = '/private/files/06567.pdf';
    await attach(f);
    assert.equal(f.intro.text, '');

    f.frm.doc.diesel_ = '';
    f.events.diesel_(f.frm);
    assert.equal(f.intro.text, 'Attach scan first, please.');

    const submitted = fixture({diesel_: '', docstatus: 1});
    submitted.events.refresh(submitted.frm);
    assert.equal(submitted.intro.text, '');
});

const CROP_A = 'data:image/jpeg;base64,AAAA';
const CROP_B = 'data:image/jpeg;base64,BBBB';

test('a sheet with several rows shows the suggested row and lets the clerk pick another', async () => {
    const scan = JSON.parse(JSON.stringify(SCAN));
    scan.crops = {receipt_number: CROP, date: CROP};
    scan.rows = [{opening: CROP_A, total_litres: CROP_A}, {opening: CROP_B, total_litres: CROP_B}];
    scan.row_images = [CROP_A, CROP_B];
    scan.row = 1;
    const f = fixture({}, scan);
    await attach(f);  // building the dialog fires onchange early: must not throw
    assert.match(f.descriptions.open_reading_ltrs, /BBBB/);
    assert.match(f.descriptions.diesel_receipt, /<img/);  // whole-document crops stay

    const dialog = f.dialogs[0];
    const row = dialog.opts.fields.find(x => x.fieldname === 'row');
    assert.equal(row.default, '2');
    assert.equal(row.options, '1\n2');
    assert.match(dialog.opts.fields.find(x => x.fieldname === 'rows_preview').options, /Row 1[\s\S]*AAAA[\s\S]*Row 2[\s\S]*BBBB/);

    assert.equal(dialog.opts.size, 'extra-large');

    dialog.values.row = '1';
    row.onchange();
    assert.match(f.descriptions.open_reading_ltrs, /AAAA/);
    assert.match(f.descriptions.litres_dispensed, /AAAA/);
});

test('a single-row sheet has no row picker and a normal-sized dialog', async () => {
    const f = fixture();
    await attach(f);
    assert.ok(!f.dialogs[0].opts.fields.some(x => x.fieldname === 'row'));
    assert.equal(f.dialogs[0].opts.size, undefined);
});

test('row strips are rendered at the height the stylesheet shows them', () => {
    const css = fs.readFileSync(path.join(__dirname, '../../is_production/public/css/dashboards.css'), 'utf8');
    const py = fs.readFileSync(path.join(__dirname,
        '../../is_production/production/controllers/diesel_sheet_scan.py'), 'utf8');
    const shown = css.match(/\.diesel-scan-row \{[^}]*height: (\d+)px/)[1];
    const rendered = py.match(/ROW_IMAGE_HEIGHT = (\d+)/)[1];
    assert.equal(shown, rendered);
});

test('readings printed on a delivery ticket are filled in', async () => {
    const scan = JSON.parse(JSON.stringify(SCAN));
    scan.fields.open_reading_ltrs = {value: 3324011, read_as: '3324011', status: 'ok'};
    scan.fields.close_reading_ltrs = {value: 3335025, read_as: '3335025', status: 'ok'};
    scan.fields.date_time_diesel_receipt = {value: '2026-12-03 18:55:00', read_as: '03/12/26 18:55', status: 'ok'};
    const f = fixture({}, scan);
    await attach(f);
    await f.dialogs[0].opts.primary_action({overwrite: 0});
    assert.equal(f.frm.doc.open_reading_ltrs, 3324011);
    assert.equal(f.frm.doc.close_reading_ltrs, 3335025);
    assert.equal(f.frm.doc.litres_dispensed, 11014);
    assert.ok(!f.set.includes('bowser_plant_hours_km'));  // still typed: not on a ticket
});
