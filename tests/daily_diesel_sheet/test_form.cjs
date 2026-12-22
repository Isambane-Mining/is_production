// Run: node --test tests/daily_diesel_sheet/test_form.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const SOURCE = path.join(__dirname, '../../is_production/production/doctype/daily_diesel_sheet/daily_diesel_sheet.js');
const CROP = 'data:image/jpeg;base64,/9j/4AAQSkZJRg==';
const ROW = {fleet_no: CROP, hours_km: CROP, opening: CROP, closing: CROP, total_litres: CROP, time: CROP, received_by: CROP, issued_by: CROP};

const SCAN = {
    fields: {
        location: {value: 'Gwab', read_as: null, status: 'ok', note: null},
        daily_diesel_sheet_ref: {value: '04668', read_as: '104668', status: 'ok', note: null},
        asset_name: {value: 'IS0127', read_as: null, status: 'ok', note: null},
        employee_name: {value: '9101', read_as: null, status: 'check', note: null},
        shift: {value: null, read_as: null, status: 'type', note: null},
        daily_sheet_date: {value: '2026-12-05', read_as: null, status: 'check', note: null},
    },
    opening: {value: 1234567.8, read_as: null, status: 'check', note: "Where IS0127's last sheet (04667, 05-12-2026, Night) closed."},
    warnings: [],
    notes: ['Date estimated from sheet 04667, dated 05/12/2026.'],
    crops: {receipt_number: CROP, date: CROP, site: CROP, shift: CROP, top_right: CROP},
    rows: [ROW, ROW, ROW],
    row_images: [CROP, CROP, CROP],
};

// Just enough DOM for the table's heading row as Frappe v16 draws it: .col cells with
// data-fieldname and their widths inline.
class El {
    constructor(cls, attrs = {}, inner = '', children = []) {
        this.cls = cls; this.attrs = attrs; this.innerHTML = inner; this.children = children;
        this.classList = {contains: c => this.cls.split(/\s+/).includes(c)};
    }
    getAttribute(name) { return name in this.attrs ? this.attrs[name] : null; }
    cloneNode() { return new El(this.cls, {...this.attrs}, this.innerHTML, this.children.map(c => c.cloneNode())); }
    querySelectorAll(sel) { return sel === '.col' ? this.children.filter(c => c.classList.contains('col')) : []; }
    get outerHTML() {
        const attrs = Object.entries(this.attrs).map(([k, v]) => ` ${k}="${v}"`).join('');
        const inner = this.children.length ? this.children.map(c => c.outerHTML).join('') : this.innerHTML;
        return `<div class="${this.cls}"${attrs}>${inner}</div>`;
    }
}

function heading_row() {
    const col = (name, width) => new El('col grid-static-col', {'data-fieldname': name, style: `flex: 1 0 ${width}px; width: ${width}px;`}, name);
    return new El('data-row row m-0', {}, '', [
        new El('row-check sortable-handle col', {}, '<input type="checkbox" class="grid-row-check">'),
        new El('row-index sortable-handle grid-static-col col', {}, '<span>No.</span>'),
        col('asset_name', 212), col('hours_km', 212), col('open_reading', 171), col('close_reading', 171),
        new El('col grid-static-col pointer', {}, '<a>settings</a>'),
    ]);
}

function fixture(doc = {}, scan = SCAN, {drawn = true} = {}) {
    const handlers = {}, calls = [], dialogs = [], set = [], alerts = [], descriptions = {}, intro = {text: null};
    const row_descriptions = {}, buttons = [], options = {}, refreshed = [], model_set = [];
    const messages = [], shown = [];  // messages on screen; what was put up or taken down, in order
    const locals = {'Daily Diesel Entries': {}};
    let next = 1;
    const trigger = (doctype, name, ...args) => (handlers[doctype] || []).forEach(h => h[name] && h[name](...args));

    const heading = heading_row();
    const grid = {
        wrapper: drawn ? [{querySelector: sel => (sel === '.grid-heading-row .data-row' ? heading : null)}] : [],
        grid_rows: [],
        grid_rows_by_docname: {},
        get_field: () => ({}),
    };
    const frm = {
        doctype: 'Daily Diesel Sheet',
        doc: {name: 'new-daily-diesel-sheet-1', docstatus: 0, daily_diesel_sheet_attachment: '/private/files/04668.pdf', daily_diesel_entries: [], ...doc},
        fields_dict: {daily_diesel_entries: {grid}},
        set_query: () => {},
        set_df_property: (field, prop, value) => {
            if (prop === 'description') descriptions[field] = value;
            if (prop === 'options') options[field] = value;
        },
        set_intro: (text) => { intro.text = text; },
        add_custom_button: (label) => { if (!buttons.includes(label)) buttons.push(label); },
        remove_custom_button: (label) => { if (buttons.includes(label)) buttons.splice(buttons.indexOf(label), 1); },
        refresh_field: (field) => refreshed.push(field === 'daily_diesel_entries' ? `${field}:${frm.doc[field].length}` : field),
        set_value: async (field, value) => {
            set.push(field);
            frm.doc[field] = value;
            trigger('Daily Diesel Sheet', field, frm);
        },
        clear_table: (field) => { frm.doc[field] = []; },
        is_new: () => frm.doc.name.startsWith('new-'),
        add_child: (field, values = {}) => {
            const row = {doctype: 'Daily Diesel Entries', name: `row-${next++}`, idx: frm.doc[field].length + 1, ...values};
            frm.doc[field].push(row);
            locals['Daily Diesel Entries'][row.name] = row;
            return row;
        },
    };
    for (const row of frm.doc.daily_diesel_entries) locals['Daily Diesel Entries'][row.name] = row;

    // Open a row's editor, as clicking its pencil does: builds its fields, then fires form_render.
    const open_row = (row) => {
        const fields = {};
        for (const f of ['asset_name', 'hours_km', 'open_reading', 'close_reading', 'litres_issued', 'time_issued', 'employee_name']) {
            fields[f] = {set_description: html => { (row_descriptions[row.name] ||= {})[f] = html; }};
        }
        grid.grid_rows_by_docname[row.name] = {grid_form: {fields_dict: fields}};
        trigger('Daily Diesel Entries', 'form_render', frm, row.doctype, row.name);
        return row_descriptions[row.name];
    };

    const context = {
        __: (s, args) => (args ? s.replace(/\{(\d+)\}/g, (_, i) => args[i]) : s),
        locals,
        frappe: {
            ui: {
                form: {on: (doctype, h) => { (handlers[doctype] ||= []).push(h); }},
                Dialog: function(opts) {
                    this.opts = opts;
                    this.show = () => { dialogs.push(this); shown.push('dialog'); };
                    this.hide = () => {};
                },
            },
            call: opts => { calls.push(opts); return Promise.resolve({message: JSON.parse(JSON.stringify(scan))}); },
            model: {
                // Like Frappe: the row leaves locals and the parent gets a new, renumbered list.
                clear_doc: (cdt, cdn) => {
                    delete locals[cdt][cdn];
                    frm.doc.daily_diesel_entries = frm.doc.daily_diesel_entries.filter(r => r.name !== cdn);
                    frm.doc.daily_diesel_entries.forEach((r, i) => { r.idx = i + 1; });
                },
                set_value: async (cdt, cdn, field, value) => {
                    model_set.push(field);
                    locals[cdt][cdn][field] = value;
                    trigger(cdt, field, frm, cdt, cdn);
                },
            },
            meta: {get_label: (dt, f) => f, get_docfield: (dt, f) => ({fieldname: f, fieldtype: 'Data'})},
            // Like Frappe v16 on the live site: HTML for links, a bare number for numeric fields.
            format: (value) => (typeof value === 'number' ? value : `<a href="#">${value}</a>`),
            utils: {escape_html: s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;')},
            user: {has_role: () => false},
            show_alert: msg => alerts.push(msg),
            msgprint: (text) => { messages.push(text); shown.push('message'); },
            hide_msgprint: () => { messages.length = 0; shown.push('message closed'); },
        },
    };
    // The existing calculate_and_lock_open_reading() locks each row's opening in the grid.
    grid.grid_rows = new Proxy([], {get: (t, k) => (k in t ? t[k] : {toggle_editable: () => {}})});
    vm.runInNewContext(fs.readFileSync(SOURCE, 'utf8'), context);
    const run = (name) => trigger('Daily Diesel Sheet', name, frm);
    // Type a row in, as the clerk does in the grid: each value fires that field's handlers.
    const type_row = (row, values) => {
        for (const [field, value] of Object.entries(values)) {
            row[field] = value;
            trigger('Daily Diesel Entries', field, frm, row.doctype, row.name);
        }
    };
    const f = {handlers, frm, calls, dialogs, set, alerts, descriptions, intro, buttons, open_row, run, row_descriptions, options, type_row, refreshed, model_set, messages, shown};
    // The form loads (refresh) before the clerk does anything.
    run('refresh');
    f.load_refreshed = refreshed.slice();
    buttons.length = 0;
    refreshed.length = 0;
    return f;
}

const flush = () => new Promise(resolve => setImmediate(resolve));

async function attach(f) {
    f.run('daily_diesel_sheet_attachment');
    await flush();
}

const html_of = (dialog) => dialog.opts.fields.find(x => x.fieldname === 'review').options;
const field = (dialog, name) => dialog.opts.fields.find(x => x.fieldname === name);

const rows_of = (f) => f.frm.doc.daily_diesel_entries;
// The scan rows shown under the table, by their number in the No. column.
const scan_rows_shown = (f) => [...(f.options.scan_rows || '').matchAll(/<span>(\d+)<\/span>/g)].map(m => Number(m[1]));
const entered = (n) => ({asset_name: `IS010${n}`, close_reading: 1240000 + 1000 * n, time_issued: `06:0${n}:00`});  // readings go up, like the meter

test('a new sheet starts with one empty row, drawn', () => {
    const f = fixture();
    assert.equal(rows_of(f).length, 1);
    // Redrawn with the row in it. The existing refresh handler redraws it before the row is
    // added, so without this the table showed "No rows".
    assert.equal(f.load_refreshed.filter(x => x.startsWith('daily_diesel_entries')).at(-1), 'daily_diesel_entries:1');
    assert.equal(rows_of(f)[0].open_reading, null);  // blank, not 0.0: Frappe shows undefined as 0.0
    assert.equal(rows_of(f)[0].close_reading, null);
});

test('attaching a scan reads it, shows the header crops and opens the dialog', async () => {
    const f = fixture();
    await attach(f);
    assert.equal(f.calls.length, 1);
    assert.match(f.calls[0].method, /daily_diesel_sheet\.scan_daily_sheet$/);
    assert.deepEqual({...f.calls[0].args}, {file_url: '/private/files/04668.pdf', docname: 'new-daily-diesel-sheet-1'});
    for (const name of ['location', 'asset_name', 'daily_diesel_sheet_ref', 'daily_sheet_date', 'shift', 'employee_name']) {
        assert.match(f.descriptions[name], /<img class="diesel-scan-crop img-fluid" src="data:image\/jpeg;base64,/, name);
    }
    assert.equal(f.dialogs.length, 1);
});

test('the dialog lists the suggestions, the first opening and the rows', async () => {
    const f = fixture();
    await attach(f);
    const d = f.dialogs[0];
    const html = html_of(d);
    assert.match(html, /Gwab/);
    assert.match(html, /IS0127/);
    assert.doesNotMatch(html, />shift</);  // typed from the scan, not suggested
    assert.match(html, /Row 1 Opening Reading/);
    assert.match(html, /1234567\.8/);
    assert.match(html, /04667, 05-12-2026, Night/);
    assert.match(html, /3 filled-in rows\. Type them into the table one at a time/);
    assert.doesNotMatch(html, /<a href/);  // link HTML from frappe.format stripped
    assert.equal((field(d, 'rows_preview').options.match(/class="diesel-scan-row"/g) || []).length, 3);
    assert.equal(d.opts.size, 'extra-large');
    assert.equal(field(d, 'overwrite').hidden, true);
    assert.equal(field(d, 'replace_rows').hidden, true);  // the one empty row isn't typed rows
});

test('nothing moves on Fill in Form: the table keeps its one row, row 1 gets the opening', async () => {
    const f = fixture();
    await attach(f);
    assert.deepEqual(scan_rows_shown(f), [1, 2, 3]);  // all of them, as soon as the scan is read
    const before = rows_of(f)[0];
    await f.dialogs[0].opts.primary_action({});
    assert.ok(f.set.indexOf('location') < f.set.indexOf('asset_name'));
    assert.equal(f.frm.doc.daily_diesel_sheet_ref, '04668');
    assert.equal(f.frm.doc.daily_sheet_date, '2026-12-05');
    assert.ok(!f.set.includes('shift'));
    assert.equal(rows_of(f).length, 1);
    assert.equal(rows_of(f)[0], before);
    assert.equal(rows_of(f)[0].open_reading, 1234567.8);
    assert.deepEqual(scan_rows_shown(f), [1, 2, 3]);
    // Drawn once, the opening put straight in (not through the handlers that redraw the table).
    assert.deepEqual(f.refreshed.filter(x => x.startsWith('daily_diesel_entries')), ['daily_diesel_entries:1']);
    assert.deepEqual(f.model_set, []);
});

test('one empty row below the typed rows; each row typed in takes its scan row off the top', async () => {
    const f = fixture();
    await attach(f);
    await f.dialogs[0].opts.primary_action({});

    f.type_row(rows_of(f)[0], {asset_name: 'IS0101', hours_km: '8293'});
    assert.equal(rows_of(f).length, 1);  // row 1 still being typed: no new row yet
    assert.deepEqual(scan_rows_shown(f), [1, 2, 3]);
    f.type_row(rows_of(f)[0], {close_reading: 1235067.9});
    assert.equal(rows_of(f).length, 2);  // its closing reading entered: an empty row 2 below it
    assert.equal(rows_of(f)[1].open_reading, 1235067.9);  // opening chained from row 1
    assert.equal(rows_of(f)[1].close_reading, null);
    assert.deepEqual(scan_rows_shown(f), [2, 3]);  // scan row 1 gone; 2 is right under empty row 2

    f.type_row(rows_of(f)[1], entered(2));
    assert.deepEqual(scan_rows_shown(f), [3]);
    f.type_row(rows_of(f)[2], entered(3));
    assert.equal(rows_of(f).length, 4);  // still one empty row, past the scan's 3
    assert.deepEqual(scan_rows_shown(f), []);
    assert.match(f.options.scan_rows, /All 3 rows on the scan are entered\./);
});

test('each scan cell sits under its table column, at the table\'s own width', async () => {
    const f = fixture();
    await attach(f);
    const html = f.options.scan_rows;
    const first = html.match(/<div class="grid-row">(.*?)<\/div><\/div><div class="grid-row">/)[1]
        .replace(/^<div class="data-row[^"]*">/, '');  // the row wrapper: its cells are next
    const cols = [...first.matchAll(/<div class="([^"]*)"([^>]*)>(.*?)<\/div>/g)].map(m => ({cls: m[1], attrs: m[2], inner: m[3]}));
    const by_field = Object.fromEntries(cols.filter(c => /data-fieldname/.test(c.attrs)).map(c => [c.attrs.match(/data-fieldname="([^"]+)"/)[1], c]));
    assert.deepEqual(Object.keys(by_field), ['asset_name', 'hours_km', 'open_reading', 'close_reading']);
    for (const c of Object.values(by_field)) assert.match(c.inner, /^<img class="dds-scan-cell img-fluid mh-100" src="data:image\/jpeg;base64,/);
    assert.match(by_field.open_reading.attrs, /width: 171px/);  // copied from the heading row, not set by the script
    // The checkbox stays, hidden: without it its column shrinks and every cell slides left.
    assert.equal(cols.find(c => c.cls.includes('row-check')).inner, '<input type="checkbox" class="grid-row-check invisible">');
    assert.equal(cols.find(c => c.cls.includes('row-index')).inner, '<span>1</span>');
    assert.equal(cols.find(c => c.cls.includes('pointer')).inner, '');  // no settings icon
    assert.match(html, /^<div><div class="form-grid-container dds-scan-grid">/);
});

test('before the table is drawn, whole row strips are shown instead', async () => {
    const f = fixture({}, SCAN, {drawn: false});
    await attach(f);
    assert.equal((f.options.scan_rows.match(/class="diesel-scan-row"/g) || []).length, 3);
});

test('the empty row is dropped on save, and not put back when the saved sheet loads', async () => {
    const f = fixture();
    await attach(f);
    await f.dialogs[0].opts.primary_action({});
    f.type_row(rows_of(f)[0], entered(1));
    assert.equal(rows_of(f).length, 2);
    f.run('validate');
    assert.deepEqual(rows_of(f).map(r => r.asset_name), ['IS0101']);  // Plant No. is required
    // Saved: the sheet reloads under its name. A row added now would mark it as changed.
    f.frm.doc.name = 'Gwab-IS0127-2026-12-05-Day-1';
    f.run('refresh');
    assert.equal(rows_of(f).length, 1);
    f.type_row(rows_of(f)[0], {hours_km: '8293'});  // editing again brings the empty row back
    assert.equal(rows_of(f).length, 2);
});

test('the closing reading alone opens the next row, typed in any order', () => {
    const f = fixture();
    f.type_row(rows_of(f)[0], {close_reading: 1235067.9});
    assert.equal(rows_of(f).length, 2);
    assert.equal(rows_of(f)[1].open_reading, 1235067.9);
    f.type_row(rows_of(f)[0], {asset_name: 'IS0101', time_issued: '06:16:00'});  // the rest of row 1 later
    assert.equal(rows_of(f).length, 2);  // still one empty row
});

test('a closing reading below the opening (a typing slip) doesn\'t open the next row', () => {
    const f = fixture();
    f.frm.doc.daily_diesel_entries[0].open_reading = 1234567.8;
    f.type_row(rows_of(f)[0], {close_reading: 123456.7});
    assert.equal(rows_of(f).length, 1);
    f.type_row(rows_of(f)[0], {close_reading: 1235067.9});  // corrected
    assert.equal(rows_of(f).length, 2);
});

test('the closing-below-opening message waits for a closing to be typed', () => {
    const f = fixture();
    const [first] = rows_of(f);
    f.type_row(first, {open_reading: 1000});  // closing still empty
    assert.deepEqual(f.messages, []);
    f.type_row(first, {close_reading: 900});
    assert.equal(f.messages.length, 1);
    f.type_row(first, {close_reading: 0});  // a typed 0 is a closing too
    assert.equal(f.messages.length, 2);
    f.type_row(first, {close_reading: null});  // cleared again
    assert.equal(f.messages.length, 2);
});

test('a message left open is closed before the scan window opens, so it can\'t cover it', async () => {
    const f = fixture();
    f.type_row(rows_of(f)[0], {open_reading: 1000, close_reading: 900});
    await attach(f);
    assert.deepEqual(f.messages, []);
    assert.deepEqual(f.shown, ['message', 'message closed', 'dialog']);
});

test('a row half typed is not dropped on save: the required-field check flags it', async () => {
    const f = fixture();
    f.type_row(rows_of(f)[0], {asset_name: 'IS0101'});
    f.run('validate');
    assert.equal(rows_of(f).length, 1);
});

test('extra empty rows at the bottom (Add Row) come back to one', () => {
    const f = fixture();
    f.type_row(rows_of(f)[0], entered(1));
    f.frm.add_child('daily_diesel_entries', {});
    f.frm.add_child('daily_diesel_entries', {});
    assert.equal(rows_of(f).length, 4);
    f.type_row(rows_of(f)[0], {hours_km: '8293'});
    assert.equal(rows_of(f).length, 2);
    assert.deepEqual(rows_of(f).map(r => r.idx), [1, 2]);
});

test('submitted sheets are left alone', () => {
    const f = fixture({docstatus: 1, name: 'Gwab-1', daily_diesel_entries: [{doctype: 'Daily Diesel Entries', name: 's-1', idx: 1, ...entered(1)}]});
    f.type_row(rows_of(f)[0], {hours_km: '1'});
    assert.equal(rows_of(f).length, 1);
});

test('the existing row handlers still chain readings', async () => {
    const f = fixture();
    await attach(f);
    await f.dialogs[0].opts.primary_action({});
    const first = rows_of(f)[0];
    f.type_row(first, {asset_name: 'IS0101', time_issued: '06:16:00'});
    f.type_row(first, {close_reading: 1235067.9});
    assert.equal(Math.round(first.litres_issued * 10) / 10, 500.1);
    assert.equal(Math.round(f.frm.doc.litres_issued_equipment * 10) / 10, 500.1);
    assert.equal(rows_of(f)[1].open_reading, 1235067.9);
});

test('values and rows already on the form are kept unless the clerk ticks Replace/Clear', async () => {
    const typed = () => [{doctype: 'Daily Diesel Entries', name: 'typed-1', idx: 1, asset_name: 'IS0101', open_reading: 1000}];
    const keep = fixture({employee_name: '2743', daily_diesel_entries: typed()});
    await attach(keep);
    const d = keep.dialogs[0];
    assert.equal(field(d, 'overwrite').hidden, false);
    assert.equal(field(d, 'replace_rows').hidden, false);
    assert.match(html_of(d), /the table already has 1/);
    await d.opts.primary_action({overwrite: 0, replace_rows: 0});
    assert.equal(keep.frm.doc.employee_name, '2743');
    assert.deepEqual(rows_of(keep).map(r => r.asset_name), ['IS0101']);  // half typed: no empty row yet
    assert.equal(rows_of(keep)[0].open_reading, 1000);  // typed opening kept

    const clear = fixture({employee_name: '2743', daily_diesel_entries: typed()});
    await attach(clear);
    await clear.dialogs[0].opts.primary_action({overwrite: 1, replace_rows: 1});
    assert.equal(clear.frm.doc.employee_name, '9101');
    assert.equal(rows_of(clear).length, 1);
    assert.equal(rows_of(clear)[0].open_reading, 1234567.8);
});

test('kept rows without an opening get it through Frappe, so it chains to what was typed', async () => {
    const typed = [
        {doctype: 'Daily Diesel Entries', name: 'typed-1', idx: 1, asset_name: 'IS0101', close_reading: 1235067.9},
        {doctype: 'Daily Diesel Entries', name: 'typed-2', idx: 2, asset_name: 'IS0102'},
    ];
    const f = fixture({daily_diesel_entries: typed});
    await attach(f);
    await f.dialogs[0].opts.primary_action({replace_rows: 0});
    assert.deepEqual(f.model_set, ['open_reading']);
    const [first, second] = rows_of(f);
    assert.equal(first.open_reading, 1234567.8);
    assert.equal(Math.round(first.litres_issued * 10) / 10, 500.1);  // the existing handler ran
    assert.equal(second.open_reading, 1235067.9);
});

test('opening a row shows its own row of the scan', async () => {
    const f = fixture();
    await attach(f);
    await f.dialogs[0].opts.primary_action({});
    f.type_row(rows_of(f)[0], entered(1));
    const shown = f.open_row(rows_of(f)[1]);
    assert.equal((shown.asset_name.match(/<img/g) || []).length, 2);  // the whole row, then FLEET No.
    for (const name of ['hours_km', 'open_reading', 'close_reading', 'litres_issued', 'time_issued', 'employee_name']) {
        assert.equal((shown[name].match(/<img/g) || []).length, 1, name);
    }
    f.type_row(rows_of(f)[1], entered(2));
    f.type_row(rows_of(f)[2], entered(3));
    assert.equal(f.open_row(rows_of(f)[3]).hours_km, '');  // past the scan's rows
});

test('removing the attachment clears the crops; submitted sheets are not scanned', async () => {
    const f = fixture();
    await attach(f);
    f.frm.doc.daily_diesel_sheet_attachment = '';
    f.run('daily_diesel_sheet_attachment');
    assert.equal(f.descriptions.location, '');
    assert.equal(f.options.scan_rows, '<div></div>');
    assert.equal(f.frm.dds_scan, null);
    assert.equal(f.calls.length, 1);
    assert.match(f.intro.text, /Attach the scanned sheet first/);

    const submitted = fixture({docstatus: 1});
    await attach(submitted);
    assert.equal(submitted.calls.length, 0);
});

test('Read Scan button only on a draft with a scan attached', () => {
    const f = fixture();
    f.run('refresh');
    assert.deepEqual(f.buttons, ['Read Scan']);
    const none = fixture({daily_diesel_sheet_attachment: ''});
    none.run('refresh');
    assert.deepEqual(none.buttons, []);
    const submitted = fixture({docstatus: 1});
    submitted.run('refresh');
    assert.deepEqual(submitted.buttons, []);

    // Attached on an unsaved sheet: there at once, without saving first. Removed: gone again.
    none.frm.doc.daily_diesel_sheet_attachment = '/private/files/04668.pdf';
    none.run('daily_diesel_sheet_attachment');
    assert.deepEqual(none.buttons, ['Read Scan']);
    none.frm.doc.daily_diesel_sheet_attachment = '';
    none.run('daily_diesel_sheet_attachment');
    assert.deepEqual(none.buttons, []);
});

test('only genuine JPEG crops are put on the page', async () => {
    const bad = JSON.parse(JSON.stringify(SCAN));
    bad.crops.site = 'javascript:alert(1)';
    bad.crops.date = 'data:image/jpeg;base64,AAAA" onerror="alert(1)';
    bad.row_images[0] = 'data:image/png;base64,AAAA';
    const f = fixture({}, bad);
    await attach(f);
    assert.equal(f.descriptions.location, '');
    assert.equal(f.descriptions.daily_sheet_date, '');
    assert.match(f.descriptions.shift, /<img/);
    assert.equal((field(f.dialogs[0], 'rows_preview').options.match(/<img/g) || []).length, 2);
    assert.doesNotMatch(f.options.scan_rows, /png/);  // only genuine JPEG crops
});

test('a scan with no rows and no suggestions still opens a normal dialog', async () => {
    const empty = {fields: {daily_diesel_sheet_ref: {value: null, status: 'missing'}}, opening: {value: null, status: 'type'}, warnings: ['Could not read the sheet number; please type it from the scan.'], notes: [], crops: {}, rows: [], row_images: []};
    const f = fixture({}, empty);
    await attach(f);
    const d = f.dialogs[0];
    assert.equal(d.opts.size, undefined);
    assert.match(html_of(d), /Not found/);
    assert.doesNotMatch(html_of(d), /Row 1 Opening/);
    await d.opts.primary_action({});
    assert.equal(rows_of(f).length, 1);  // still its one empty row
});

test('the form opened for another sheet shows none of this scan', async () => {
    const f = fixture();
    await attach(f);
    await f.dialogs[0].opts.primary_action({});
    // Frappe reuses the form object: open another sheet, with its own attachment.
    f.frm.doc = {name: 'Gwab-IS0127-2026-12-07-Day-1', docstatus: 0, daily_diesel_sheet_attachment: '/private/files/other.pdf',
        daily_diesel_entries: [{doctype: 'Daily Diesel Entries', name: 'other-1', idx: 1}]};
    f.run('refresh');
    assert.equal(f.options.scan_rows, '<div></div>');
    assert.equal(f.descriptions.location, '');
    assert.equal(f.open_row(f.frm.doc.daily_diesel_entries[0]).hours_km, '');
});

test('no CSS in the form script: styles live in public/css/dashboards.css', () => {
    const source = fs.readFileSync(SOURCE, 'utf8');
    assert.doesNotMatch(source, /style\s*=|\.css\(|\.style\./);
    const css = fs.readFileSync(path.join(__dirname, '../../is_production/public/css/dashboards.css'), 'utf8');
    for (const cls of ['.diesel-scan-crop', '.diesel-scan-list', '.diesel-scan-row-option', '.diesel-scan-row']) {
        assert.ok(css.includes(cls), cls);
    }
});

test('the field under the table is in the doctype, and the JSON keeps its layout', () => {
    const file = path.join(__dirname, '../../is_production/production/doctype/daily_diesel_sheet/daily_diesel_sheet.json');
    const text = fs.readFileSync(file, 'utf8');
    const meta = JSON.parse(text);
    const order = meta.field_order;
    assert.equal(order[order.indexOf('daily_diesel_entries') + 1], 'scan_rows');
    assert.equal(meta.fields.find(x => x.fieldname === 'scan_rows').fieldtype, 'HTML');
    const sorted = v => (Array.isArray(v) ? v.map(sorted) : v && typeof v === 'object'
        ? Object.fromEntries(Object.keys(v).sort().map(k => [k, sorted(v[k])])) : v);
    assert.equal(text, JSON.stringify(sorted(meta), null, 1) + '\n');  // as the file was: sorted keys, 1 space
});
