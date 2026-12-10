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
        if (row.close_reading < row.open_reading) {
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
        if (row.close_reading < row.open_reading) {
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

// A row of the table is entered once these are filled in; until then its row of the
// scan is shown under the table.
const DDS_ENTRY_FIELDS = ['asset_name', 'close_reading', 'time_issued'];

frappe.ui.form.on('Daily Diesel Sheet', {
    refresh: function(frm) {
        dds_show_attach_hint(frm);
        if (frm.doc.docstatus === 0 && frm.doc.daily_diesel_sheet_attachment) {
            frm.add_custom_button(__('Read Scan'), () => dds_read_scan(frm));
        }
        // The form is reused for every sheet opened: show only this sheet's scan.
        if (!dds_scan_of(frm)) dds_show_header_crops(frm, {crops: {}, rows: []});
        dds_show_scan_rows(frm);
    },
    daily_diesel_sheet_attachment: function(frm) {
        // A scan was attached: read it straight away. Removed: clear what it showed.
        dds_show_attach_hint(frm);
        if (frm.doc.daily_diesel_sheet_attachment && frm.doc.docstatus === 0) {
            dds_read_scan(frm);
        } else if (!frm.doc.daily_diesel_sheet_attachment) {
            frm.dds_scan = null;
            dds_show_header_crops(frm, {crops: {}, rows: []});
            dds_show_scan_rows(frm);
        }
    },
});

frappe.ui.form.on('Daily Diesel Entries', {
    form_render: function(frm, cdt, cdn) {
        dds_show_row_crops(frm, cdn);
    },
    // Typing a row in takes its strip off the list under the table.
    asset_name: frm => dds_show_scan_rows(frm),
    close_reading: frm => dds_show_scan_rows(frm),
    time_issued: frm => dds_show_scan_rows(frm),
    daily_diesel_entries_remove: frm => dds_show_scan_rows(frm),
});

function dds_scan_of(frm) {
    // The scan read for the attachment this sheet has now, if any.
    const scan = frm.dds_scan;
    return scan && scan.file_url === frm.doc.daily_diesel_sheet_attachment ? scan : null;
}

function dds_show_scan_rows(frm) {
    // Under the table: each row of the scan that still needs typing in, numbered like the table.
    const scan = dds_scan_of(frm);
    const esc = frappe.utils.escape_html;
    let inner = '';
    if (scan && (scan.row_images || []).length) {
        const rows = frm.doc.daily_diesel_entries || [];
        const todo = [], done = [];
        scan.row_images.forEach((src, i) => {
            if (!dds_is_scan_image(src)) return;
            const row = rows[i];
            (!row || DDS_ENTRY_FIELDS.some(f => !dds_has_value(row[f])) ? todo : done).push({src, n: i + 1});
        });
        const strips = todo.map(({src, n}) =>
            `<div class="diesel-scan-row-option"><b>${__('Row {0}', [n])}</b><img class="diesel-scan-row" src="${src}" alt="${__('Row {0}', [n])}"></div>`);
        const heading = todo.length
            ? __('Rows on the scan still to enter')
            : __('All {0} rows on the scan are entered.', [done.length]);
        const entered = todo.length && done.length
            ? `<p class="text-muted small">${esc(__('Entered: rows {0}. Open a row to see its part of the scan.', [done.map(d => d.n).join(', ')]))}</p>`
            : '';
        inner = `<p class="text-muted small">${esc(heading)}</p>${strips.join('')}${entered}`;
    }
    // Never empty: Frappe only redraws an HTML field that has content.
    frm.set_df_property('scan_rows', 'options', `<div>${inner}</div>`);
}

function dds_show_attach_hint(frm) {
    // Attaching the scan first fills in the most; typing first means fewer suggestions get used.
    if (frm.doc.docstatus === 0 && !frm.doc.daily_diesel_sheet_attachment) {
        frm.set_intro(__('Attach the scanned sheet first, please: most of the form is filled in from it.'), 'blue');
    } else {
        frm.set_intro('');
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
    const images = sources.filter(dds_is_scan_image).map(src => `<img class="diesel-scan-crop" src="${src}" alt="">`);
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
    const existing = (frm.doc.daily_diesel_entries || []).length;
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
        rows_text = __('The scan has {0} filled-in rows: {0} empty rows will be added to the table. Open each row to type it from its part of the scan.', [n_rows]);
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
                label: __('Replace the {0} rows in the table with {1} empty rows', [existing, n_rows]),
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
    dialog.show();
}

async function dds_apply_scan(frm, scan, suggested, values) {
    // Header fields one at a time, so each field's change handler runs in order.
    for (const {fieldname, s, current} of suggested) {
        if (!dds_has_value(s.value)) continue;
        if (dds_has_value(current) && !values.overwrite) continue;
        await frm.set_value(fieldname, s.value);
    }

    // One empty row per filled-in row on the scan, row 1 with its suggested opening reading
    // (the rows below open where the row above closes).
    const n_rows = (scan.rows || []).length;
    const existing = (frm.doc.daily_diesel_entries || []).length;
    const opening = (scan.opening || {}).value;
    if (n_rows && (!existing || values.replace_rows)) {
        if (existing) frm.clear_table('daily_diesel_entries');
        // Readings null, not left out: Frappe shows a missing reading as 0.0, a null one as blank.
        // Row 1's opening goes in with the row and the table is drawn once: setting it afterwards
        // runs the opening-reading handlers, which redraw the table three more times (it
        // collapsed and grew back), with nothing to chain while no row has a closing reading.
        for (let i = 0; i < n_rows; i++) {
            const open_reading = i === 0 && dds_has_value(opening) ? opening : null;
            frm.add_child('daily_diesel_entries', {open_reading, close_reading: null});
        }
        frm.refresh_field('daily_diesel_entries');
    } else {
        // Rows the clerk typed are kept: set row 1's opening through Frappe, so it chains to them.
        const first = (frm.doc.daily_diesel_entries || [])[0];
        if (first && dds_has_value(opening) && !dds_has_value(first.open_reading)) {
            await frappe.model.set_value(first.doctype, first.name, 'open_reading', opening);
        }
    }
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
