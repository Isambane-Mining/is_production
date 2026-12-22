frappe.ui.form.on('Daily Diesel Sheet', {
    onload: function(frm) {
        // Filter 'asset_name' in the main form based on 'location' and 'asset_category'
        frm.set_query('asset_name', function() {
            return {
                filters: {
                    'location': frm.doc.location,
                    'asset_category': ['in', ['Diesel Bowsers', 'Diesel Bulk']]
                }
            };
        });

        // Filter 'asset_name' in the daily_diesel_entries table based on 'location'
        // System Manager can see all Assets
        frm.fields_dict['daily_diesel_entries'].grid.get_field('asset_name').get_query = function(doc) {
            if (frappe.user.has_role('System Manager') || frappe.user.has_role('Academics User')) {
                return {};
            }

            return {
                filters: {
                    'location': frm.doc.location
                }
            };
        };
    },

    refresh: function(frm) {
        // Re-apply the filter for 'asset_name' in the main form on refresh
        frm.set_query('asset_name', function() {
            return {
                filters: {
                    'location': frm.doc.location,
                    'asset_category': ['in', ['Diesel Bowsers', 'Diesel Bulk']]
                }
            };
        });

        frm.refresh_field('daily_diesel_entries');
    },

    validate: function(frm) {
        let is_valid = true;

        // Validate that an attachment is present in the daily_diesel_sheet_attachment field
        if (!frm.doc.daily_diesel_sheet_attachment) {
            frappe.msgprint(__('Please attach the Daily Diesel Sheet before submitting.'));
            is_valid = false;
        }

        if (!is_valid) {
            frappe.validated = false; // Prevent form submission if validation fails
        }
    }
});

// Handling changes within the Daily Diesel Entries table
frappe.ui.form.on('Daily Diesel Entries', {
    close_reading: function(frm, cdt, cdn) {
        let row = locals[cdt][cdn];
        // Validate that close_reading is not less than open_reading
        if (dds_has_value(row.close_reading) && row.close_reading < row.open_reading) {
            frappe.msgprint(__('Close Reading cannot be less than Open Reading.'));
            frappe.validated = false;
        } else {
            // Calculate 'litres_issued' when 'close_reading' is updated
            if (row.open_reading && row.close_reading) {
                row.litres_issued = row.close_reading - row.open_reading;
                frm.refresh_field('daily_diesel_entries'); // Refresh the table to display updated values
            }

            // Set open_reading of all subsequent rows and make open_reading read-only from row 2 onward
            calculate_and_lock_open_reading(frm);

            // Trigger recalculation of total litres_issued_equipment
            calculate_total_litres_issued_equipment(frm);
        }
    },

    open_reading: function(frm, cdt, cdn) {
        let row = locals[cdt][cdn];
        // Validate that close_reading is not less than open_reading
        if (dds_has_value(row.close_reading) && row.close_reading < row.open_reading) {
            frappe.msgprint(__('Close Reading cannot be less than Open Reading.'));
            frappe.validated = false;
        } else {
            // Calculate 'litres_issued' when 'open_reading' is updated
            if (row.open_reading && row.close_reading) {
                row.litres_issued = row.close_reading - row.open_reading;
                frm.refresh_field('daily_diesel_entries'); // Refresh the table to display updated values
            }

            // Set open_reading of all subsequent rows and make open_reading read-only from row 2 onward
            calculate_and_lock_open_reading(frm);

            // Trigger recalculation of total litres_issued_equipment
            calculate_total_litres_issued_equipment(frm);
        }
    },

    daily_diesel_entries_add: function(frm, cdt, cdn) {
        // Recalculate total litres_issued_equipment when a new row is added
        calculate_total_litres_issued_equipment(frm);

        // Calculate open_reading for the new row
        calculate_and_lock_open_reading(frm);
    },

    daily_diesel_entries_remove: function(frm, cdt, cdn) {
        // Recalculate total litres_issued_equipment when a row is removed
        calculate_total_litres_issued_equipment(frm);
    }
});

// Update open_reading for all rows after the first and make them read-only
function calculate_and_lock_open_reading(frm) {
    frm.doc.daily_diesel_entries.forEach(function(row, idx) {
        // For row 2 and onward
        if (idx > 0) {
            let previous_row = frm.doc.daily_diesel_entries[idx - 1];
            if (previous_row.close_reading) {
                row.open_reading = previous_row.close_reading;
                frm.fields_dict['daily_diesel_entries'].grid.grid_rows[idx].toggle_editable("open_reading", false);
            }
        }
    });
    frm.refresh_field('daily_diesel_entries');
}

// Helper function to calculate and update total litres_issued_equipment
function calculate_total_litres_issued_equipment(frm) {
    let total_litres_issued = 0;
    frm.doc.daily_diesel_entries.forEach(function(row) {
        total_litres_issued += row.litres_issued || 0;
    });
    frm.set_value('litres_issued_equipment', total_litres_issued);
    frm.refresh_field('litres_issued_equipment');
}

// ---------------------------------------------------------------------------
// Filling in the sheet from its scan
// ---------------------------------------------------------------------------

const DDS_SCAN_METHOD = 'is_production.production.doctype.daily_diesel_sheet.daily_diesel_sheet.scan_daily_sheet';

// Header fields the scan can suggest, in the order they are filled in: Site first,
// so the bowser filter is right when the bowser is set.
const DDS_SCAN_FIELDS = ['location', 'asset_name', 'daily_diesel_sheet_ref', 'daily_sheet_date', 'shift', 'employee_name'];

// Which part of the scan to show under which header field, for the clerk to check or type from.
const DDS_HEADER_CROPS = {
    location: 'site',
    asset_name: 'top_right',  // the bowser is written beside the serial number
    daily_diesel_sheet_ref: 'receipt_number',
    daily_sheet_date: 'date',
    shift: 'shift',
};

// Which cell of a row to show under which field of that row (open the row to see them).
const DDS_ROW_CROPS = {
    asset_name: 'fleet_no',
    hours_km: 'hours_km',
    open_reading: 'opening',
    close_reading: 'closing',
    litres_issued: 'total_litres',
    time_issued: 'time',
    employee_name: 'received_by',
};

// A row is entered once its closing reading is: then the next, empty, row is added below it
// (its opening is that closing) and the row's scan row comes off the top.
const DDS_ENTRY_FIELDS = ['close_reading'];
// A row with none of these is empty (its opening may already be chained from the row above).
const DDS_VALUE_FIELDS = ['asset_name', 'hours_km', 'close_reading', 'time_issued', 'employee_name'];

frappe.ui.form.on('Daily Diesel Sheet', {
    refresh: function(frm) {
        dds_show_attach_hint(frm);
        dds_show_read_button(frm);
        // The form is reused for every sheet opened: show only this sheet's scan.
        if (!dds_scan_of(frm)) dds_show_header_crops(frm, {crops: {}, rows: []});
        // A new sheet starts with its one empty row. A saved one gets it back when a row is
        // typed in: adding it on load would mark the saved sheet as changed.
        if (frm.is_new() && dds_keep_one_empty_row(frm)) frm.refresh_field('daily_diesel_entries');
        dds_show_scan_rows(frm);
    },
    daily_diesel_sheet_attachment: function(frm) {
        // A scan was attached: read it straight away. Removed: clear what it showed.
        dds_show_attach_hint(frm);
        dds_show_read_button(frm);
        if (frm.doc.daily_diesel_sheet_attachment && frm.doc.docstatus === 0) {
            dds_read_scan(frm);
        } else if (!frm.doc.daily_diesel_sheet_attachment) {
            frm.dds_scan = null;
            dds_show_header_crops(frm, {crops: {}, rows: []});
            dds_show_scan_rows(frm);
        }
    },
    validate: function(frm) {
        // The empty row at the bottom isn't saved: Plant No. and Time Issued are required.
        dds_drop_empty_rows(frm);
    },
});

frappe.ui.form.on('Daily Diesel Entries', {
    form_render: function(frm, cdt, cdn) {
        dds_show_row_crops(frm, cdn);
    },
    // Typing a row in: once it's entered, an empty row is added below it.
    asset_name: frm => dds_row_changed(frm),
    hours_km: frm => dds_row_changed(frm),
    close_reading: frm => dds_row_changed(frm),
    time_issued: frm => dds_row_changed(frm),
    employee_name: frm => dds_row_changed(frm),
    daily_diesel_entries_remove: frm => dds_row_changed(frm),
});

function dds_scan_of(frm) {
    // The scan read for the attachment this sheet has now, if any.
    const scan = frm.dds_scan;
    return scan && scan.file_url === frm.doc.daily_diesel_sheet_attachment ? scan : null;
}

function dds_row_is_empty(row) {
    return !DDS_VALUE_FIELDS.some(f => dds_has_value(row[f]));
}

function dds_row_is_entered(row) {
    // A closing below the opening is a typing slip (the existing handler warns about it):
    // don't open the next row on it.
    const below_opening = dds_has_value(row.open_reading) && dds_has_value(row.close_reading)
        && row.close_reading < row.open_reading;
    return DDS_ENTRY_FIELDS.every(f => dds_has_value(row[f])) && !below_opening;
}

function dds_row_changed(frm) {
    if (dds_keep_one_empty_row(frm)) frm.refresh_field('daily_diesel_entries');
    dds_show_scan_rows(frm);
}

function dds_keep_one_empty_row(frm) {
    // The table always ends in one empty row on a draft: added once the last row is entered,
    // with its opening where that row closed. Returns whether the table changed.
    if (frm.doc.docstatus !== 0) return false;
    // frappe.model.clear_doc puts a new list on the doc, so read it afresh each time.
    const table = () => frm.doc.daily_diesel_entries || (frm.doc.daily_diesel_entries = []);
    let changed = false;
    // More than one empty row at the bottom (Add Row, or rows deleted): keep one.
    while (table().length >= 2 && dds_row_is_empty(table().at(-1)) && dds_row_is_empty(table().at(-2))) {
        frappe.model.clear_doc(table().at(-1).doctype, table().at(-1).name);
        changed = true;
    }
    const last = table().at(-1);
    if (!last || dds_row_is_entered(last)) {
        // Readings null, not left out: Frappe shows a missing reading as 0.0, a null one as blank.
        const open_reading = last && dds_has_value(last.close_reading) ? last.close_reading : null;
        frm.add_child('daily_diesel_entries', {open_reading, close_reading: null});
        changed = true;
    }
    return changed;
}

function dds_drop_empty_rows(frm) {
    // Empty rows at the bottom are dropped before saving.
    const table = () => frm.doc.daily_diesel_entries || [];
    let dropped = false;
    while (table().length && dds_row_is_empty(table().at(-1))) {
        frappe.model.clear_doc(table().at(-1).doctype, table().at(-1).name);
        dropped = true;
    }
    if (dropped) frm.refresh_field('daily_diesel_entries');
}

function dds_show_scan_rows(frm) {
    // Under Daily Diesel Entries: the scan rows still to type, from the one for the table's
    // last (empty) row down, each cell under its table column. Typing a row in adds the next
    // empty row and takes its scan row off the top.
    const scan = dds_scan_of(frm);
    const esc = frappe.utils.escape_html;
    const n_scan = scan ? (scan.rows || []).length : 0;
    let inner = '';
    if (n_scan) {
        const from = Math.max((frm.doc.daily_diesel_entries || []).length - 1, 0);
        if (from < n_scan) {
            const header = dds_grid_header(frm);
            const rows = [];
            for (let i = from; i < n_scan; i++) rows.push(dds_scan_row_html(header, scan, i));
            inner = `<div class="form-grid-container dds-scan-grid"><div class="form-grid"><div class="grid-body"><div class="rows">${rows.join('')}</div></div></div></div>`;
        } else {
            inner = `<p class="text-muted small">${esc(__('All {0} rows on the scan are entered.', [n_scan]))}</p>`;
        }
    }
    // Never empty: Frappe only redraws an HTML field that has content.
    frm.set_df_property('scan_rows', 'options', `<div>${inner}</div>`);
}

function dds_grid_header(frm) {
    // The table's heading row as drawn: its columns carry their widths and field names.
    const grid = frm.fields_dict.daily_diesel_entries.grid;
    const wrapper = grid && grid.wrapper && grid.wrapper[0];
    return wrapper ? wrapper.querySelector('.grid-heading-row .data-row') : null;
}

function dds_scan_row_html(header, scan, i) {
    // Scan row i laid out like a table row: a copy of the heading row (so every column has
    // the table's own width), its number in No. and each cell's crop in its field's column.
    const cells = scan.rows[i] || {};
    if (!header) {
        // The table isn't drawn yet: the whole row strip instead.
        const src = scan.row_images[i];
        return dds_is_scan_image(src)
            ? `<div class="diesel-scan-row-option"><b>${i + 1}</b><img class="diesel-scan-row" src="${src}" alt=""></div>` : '';
    }
    const row = header.cloneNode(true);
    for (const col of row.querySelectorAll('.col')) {
        const key = DDS_ROW_CROPS[col.getAttribute('data-fieldname')];
        if (col.classList.contains('row-index')) {
            col.innerHTML = `<span>${i + 1}</span>`;
        } else if (col.classList.contains('row-check')) {
            // Hidden, not removed: the checkbox gives its column, and so the others, their width.
            col.innerHTML = col.innerHTML.replace('grid-row-check', 'grid-row-check invisible');
        } else if (key && dds_is_scan_image(cells[key])) {
            col.innerHTML = `<img class="dds-scan-cell img-fluid mh-100" src="${cells[key]}" alt="">`;
        } else {
            col.innerHTML = '';
        }
    }
    return `<div class="grid-row">${row.outerHTML}</div>`;
}

function dds_show_attach_hint(frm) {
    // Attaching the scan first fills in the most; typing first means fewer suggestions get used.
    if (frm.doc.docstatus === 0 && !frm.doc.daily_diesel_sheet_attachment) {
        frm.set_intro(__('Attach the scanned sheet first, please: most of the form is filled in from it.'), 'blue');
    } else {
        frm.set_intro('');
    }
}

function dds_show_read_button(frm) {
    // Reads the scan again, e.g. after its window was closed.
    if (frm.doc.docstatus === 0 && frm.doc.daily_diesel_sheet_attachment) {
        frm.add_custom_button(__('Read Scan'), () => dds_read_scan(frm));
    } else {
        frm.remove_custom_button(__('Read Scan'));
    }
}

function dds_read_scan(frm) {
    return frappe.call({
        method: DDS_SCAN_METHOD,
        args: {file_url: frm.doc.daily_diesel_sheet_attachment, docname: frm.doc.name},
        freeze: true,
        freeze_message: __('Reading the diesel sheet...'),
    }).then(r => {
        if (!r.message) return;
        frm.dds_scan = Object.assign(r.message, {file_url: frm.doc.daily_diesel_sheet_attachment});
        dds_show_header_crops(frm, r.message);
        dds_show_scan_rows(frm);
        dds_show_review(frm, r.message);
    });
}

function dds_is_scan_image(src) {
    return typeof src === 'string' && /^data:image\/jpeg;base64,[A-Za-z0-9+/=]+$/.test(src);
}

function dds_images(sources) {
    // img-fluid (Frappe's own) keeps a crop inside its field even where the browser still has
    // an old dashboards.css: that file is cached for a year.
    const images = sources.filter(dds_is_scan_image).map(src => `<img class="diesel-scan-crop img-fluid" src="${src}" alt="">`);
    return images.length ? `<span class="text-muted small">${__('From the scan')}</span>${images.join('')}` : '';
}

function dds_show_header_crops(frm, scan) {
    const crops = scan.crops || {};
    for (const [fieldname, key] of Object.entries(DDS_HEADER_CROPS)) {
        frm.set_df_property(fieldname, 'description', dds_images([crops[key]]));
    }
    // The bowser operator signs every row's ISSUED BY: show the first.
    const first = (scan.rows || [])[0] || {};
    frm.set_df_property('employee_name', 'description', dds_images([first.issued_by]));
}

function dds_show_row_crops(frm, cdn) {
    // Each row of the table shows its own row of the scan: the whole row under Plant No.,
    // and each cell under its field.
    const scan = dds_scan_of(frm);
    const row = (frm.doc.daily_diesel_entries || []).find(r => r.name === cdn);
    const grid_row = frm.fields_dict.daily_diesel_entries.grid.grid_rows_by_docname[cdn];
    const fields = grid_row && grid_row.grid_form && grid_row.grid_form.fields_dict;
    if (!row || !fields) return;
    const cells = (scan && scan.rows[row.idx - 1]) || {};
    const strip = scan && scan.row_images[row.idx - 1];
    for (const [fieldname, key] of Object.entries(DDS_ROW_CROPS)) {
        if (!fields[fieldname]) continue;
        const sources = fieldname === 'asset_name' ? [strip, cells[key]] : [cells[key]];
        fields[fieldname].set_description(dds_images(sources));
    }
}

function dds_show_review(frm, scan) {
    const esc = frappe.utils.escape_html;
    const suggested = DDS_SCAN_FIELDS.filter(f => scan.fields[f] && scan.fields[f].status !== 'type').map(fieldname => {
        const s = scan.fields[fieldname];
        const current = frm.doc[fieldname];
        const differs = dds_has_value(current) && dds_has_value(s.value) && String(current) !== String(s.value);
        return {fieldname, s, current, differs};
    });
    const conflicts = suggested.filter(r => r.differs);
    const existing = (frm.doc.daily_diesel_entries || []).filter(r => !dds_row_is_empty(r)).length;
    const n_rows = (scan.rows || []).length;

    const badge = status => ({
        ok: `<span class="indicator-pill green">${__('OK')}</span>`,
        check: `<span class="indicator-pill orange">${__('Check')}</span>`,
        missing: `<span class="indicator-pill red">${__('Not found')}</span>`,
    })[status] || '';

    const lines = suggested.map(({fieldname, s, current, differs}) => `
        <tr>
            <td>${esc(__(frappe.meta.get_label(frm.doctype, fieldname)))}</td>
            <td><b>${esc(dds_format_value(frm.doctype, fieldname, s.value))}</b>
                ${differs ? `<div class="small text-muted">${__('Form has')}: ${esc(dds_format_value(frm.doctype, fieldname, current))}</div>` : ''}</td>
            <td>${badge(s.status)}</td>
        </tr>`);
    const opening = scan.opening || {};
    if (n_rows && dds_has_value(opening.value)) {
        lines.push(`
        <tr>
            <td>${__('Row 1 Opening Reading')}</td>
            <td><b>${esc(dds_format_value('Daily Diesel Entries', 'open_reading', opening.value))}</b>
                ${opening.note ? `<div class="small text-muted">${esc(opening.note)}</div>` : ''}</td>
            <td>${badge(opening.status)}</td>
        </tr>`);
    }

    const list = (items, cls) => items.length
        ? `<ul class="diesel-scan-list ${cls}">${items.map(i => `<li>${esc(i)}</li>`).join('')}</ul>` : '';

    let rows_text = '';
    if (n_rows && !existing) {
        rows_text = __('The scan has {0} filled-in rows. Type them into the table one at a time: each row of the scan is shown under the table while its row is typed.', [n_rows]);
    } else if (n_rows) {
        rows_text = __('The scan has {0} filled-in rows; the table already has {1}.', [n_rows, existing]);
    }

    const strips = (scan.row_images || []).map((src, i) => dds_is_scan_image(src)
        ? `<div class="diesel-scan-row-option"><b>${__('Row {0}', [i + 1])}</b><img class="diesel-scan-row" src="${src}" alt="${__('Row {0}', [i + 1])}"></div>`
        : '');

    const dialog = new frappe.ui.Dialog({
        title: __('Suggested from the scan'),
        size: n_rows ? 'extra-large' : undefined,  // room for the row strips at a readable size
        fields: [
            {
                fieldtype: 'HTML',
                fieldname: 'review',
                options: `
                    ${list(scan.warnings || [], 'text-danger')}
                    <table class="table table-bordered table-sm">
                        <thead><tr><th>${__('Field')}</th><th>${__('Will be set to')}</th><th></th></tr></thead>
                        <tbody>${lines.join('')}</tbody>
                    </table>
                    ${list(scan.notes || [], 'text-muted small')}
                    <p class="small">${esc(rows_text)}</p>`,
            },
            {
                fieldtype: 'Check',
                fieldname: 'overwrite',
                label: __('Replace the {0} value(s) already on the form', [conflicts.length]),
                hidden: conflicts.length === 0,
            },
            {
                fieldtype: 'Check',
                fieldname: 'replace_rows',
                label: __('Clear the {0} rows already in the table', [existing]),
                hidden: !(existing && n_rows),
            },
            {fieldtype: 'Section Break', label: __('Rows on the scan'), collapsible: 1, hidden: !n_rows},
            {fieldtype: 'HTML', fieldname: 'rows_preview', options: strips.join('')},
        ],
        primary_action_label: __('Fill in Form'),
        primary_action: async (values) => {
            dialog.hide();
            await dds_apply_scan(frm, scan, suggested, values);
            frappe.show_alert({
                message: __('Suggestions filled in. Check the ones marked Check, then type each row from the scan.'),
                indicator: 'orange',
            }, 7);
        },
    });
    // Messages sit above dialogs: one left open would cover this window and block every click.
    frappe.hide_msgprint(true);
    dialog.show();
}

async function dds_apply_scan(frm, scan, suggested, values) {
    // Header fields one at a time, so each field's change handler runs in order.
    for (const {fieldname, s, current} of suggested) {
        if (!dds_has_value(s.value)) continue;
        if (dds_has_value(current) && !values.overwrite) continue;
        await frm.set_value(fieldname, s.value);
    }

    // The table's one empty row; row 1 gets the suggested opening. The table is drawn once:
    // the opening goes straight into the row, not through the opening-reading handlers
    // (they redraw the table three more times).
    const opening = (scan.opening || {}).value;
    if (values.replace_rows) frm.clear_table('daily_diesel_entries');
    dds_keep_one_empty_row(frm);
    const rows = frm.doc.daily_diesel_entries;
    const first = rows[0];
    if (first && dds_has_value(opening) && !dds_has_value(first.open_reading)) {
        if (rows.length === 1 && dds_row_is_empty(first)) {
            first.open_reading = opening;
        } else {
            // Rows the clerk typed are kept: set it through Frappe, so it chains to them.
            await frappe.model.set_value(first.doctype, first.name, 'open_reading', opening);
        }
    }
    frm.refresh_field('daily_diesel_entries');
    dds_show_scan_rows(frm);
}

function dds_has_value(v) {
    return v !== null && v !== undefined && v !== '';
}

function dds_format_value(doctype, fieldname, value) {
    // Display only. frappe.format returns HTML for most fields but a bare
    // number for some (seen on v16), so accept anything and fall back to the raw value.
    if (!dds_has_value(value)) return '';
    const df = frappe.meta.get_docfield(doctype, fieldname);
    try {
        const out = df ? frappe.format(value, df, {inline: true}) : value;
        return String(out ?? value).replace(/<[^>]*>/g, '');
    } catch (e) {
        return String(value);
    }
}
