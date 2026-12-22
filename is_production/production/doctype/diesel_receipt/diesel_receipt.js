// Copyright (c) 2025, Isambane Mining (Pty) Ltd and contributors
// For license information, please see license.txt

const SCAN_METHOD = 'is_production.production.doctype.diesel_receipt.diesel_receipt.scan_receipt';

// Fields the scan can suggest. Order matters: site first, so the bowser
// filter and the tank are valid when they are set.
const SCAN_FIELD_ORDER = [
    'location', 'asset_name', 'diesel_receipt_tank', 'employee_name', 'date_time_diesel_receipt',
    'bowser_plant_hours_km', 'open_reading_ltrs', 'close_reading_ltrs', 'diesel_receipt',
];

// Which parts of the scan to show under which field, for the clerk to type from.
const SCAN_CROPS = {
    diesel_receipt: ['receipt_number'],
    location: ['site'],
    date_time_diesel_receipt: ['date', 'time'],
    asset_name: ['fleet_no'],
    bowser_plant_hours_km: ['hours_km'],
    open_reading_ltrs: ['opening'],
    close_reading_ltrs: ['closing'],
    litres_dispensed: ['total_litres'],
    employee_name: ['received_by', 'issued_by'],
};

frappe.ui.form.on('Diesel Receipt', {
    setup: function(frm) {
        // Set once here (not only when Site changes) so the filter also applies
        // when an existing receipt is opened or Site is filled in by a scan.
        frm.set_query('asset_name', function() {
            return {
                filters: {
                    'asset_category': 'Diesel Bowsers',
                    'location': frm.doc.location
                }
            };
        });
    },
    refresh: function(frm) {
        show_attach_hint(frm);
        if (frm.doc.docstatus === 0 && frm.doc.diesel_) {
            frm.add_custom_button(__('Read Scan'), () => scan_diesel_sheet(frm));
        }
    },
    diesel_: function(frm) {
        // A new scan was attached: read it straight away. Removed: clear the crops.
        show_attach_hint(frm);
        if (frm.doc.diesel_ && frm.doc.docstatus === 0) {
            scan_diesel_sheet(frm);
        } else if (!frm.doc.diesel_) {
            show_scan_crops(frm, {});
        }
    },
    close_reading_ltrs: function(frm) {
        // Trigger validation after setting litres_dispensed
        frm.trigger('calculate_litres_dispensed');
        frm.trigger('validate_readings');
    },
    open_reading_ltrs: function(frm) {
        // Trigger validation after setting litres_dispensed
        frm.trigger('calculate_litres_dispensed');
        frm.trigger('validate_readings');
    },
    calculate_litres_dispensed: function(frm) {
        // Calculate litres_dispensed when both close_reading_ltrs and open_reading_ltrs are filled
        if (frm.doc.close_reading_ltrs && frm.doc.open_reading_ltrs) {
            frm.set_value('litres_dispensed', frm.doc.close_reading_ltrs - frm.doc.open_reading_ltrs);
        }
    },
    validate_readings: function(frm) {
        // Validate that close_reading_ltrs is greater than or equal to open_reading_ltrs
        if (frm.doc.open_reading_ltrs && frm.doc.close_reading_ltrs) {
            if (frm.doc.close_reading_ltrs < frm.doc.open_reading_ltrs) {
                frappe.msgprint(__('Close Reading (Liters) must be greater than or equal to Open Reading (Liters).'));
                frappe.validated = false;
            }
        }
    },
    validate: function(frm) {
        // Trigger reading validation
        frm.trigger('validate_readings');

        // Only show the confirmation message for new documents (draft state)
        if (frm.is_new() && !frm.confirmed) {
            frappe.confirm(
                'Are you sure this diesel receipt information is correct and that a signed-off diesel receipt slip was attached?',
                function() {
                    frm.confirmed = true; // Mark as confirmed to avoid repeat confirmations
                    frm.save(); // Proceed with saving after user confirms
                },
                function() {
                    frappe.msgprint('Please review the diesel receipt information before saving.');
                    frm.confirmed = false; // Reset confirmation flag if not confirmed
                }
            );
            return false; // Prevent save until confirmation is handled
        }
        frm.confirmed = false;  // Reset the flag after confirmation
    }
});

// ---------------------------------------------------------------------------
// Reading a scanned diesel sheet
// ---------------------------------------------------------------------------

function show_attach_hint(frm) {
    // Attaching the scan first fills in the most; typing first means fewer suggestions get used.
    if (frm.doc.docstatus === 0 && !frm.doc.diesel_) {
        frm.set_intro(__('Attach scan first, please.'), 'blue');
    } else {
        frm.set_intro('');
    }
}

function scan_diesel_sheet(frm) {
    return frappe.call({
        method: SCAN_METHOD,
        args: { file_url: frm.doc.diesel_, docname: frm.doc.name },
        freeze: true,
        freeze_message: __('Reading the diesel sheet...'),
    }).then(r => {
        if (!r.message) return;
        show_scan_crops(frm, scan_crops(r.message, r.message.row));
        show_scan_review(frm, r.message);
    });
}

function scan_crops(scan, row) {
    // The whole document's crops (serial, date; all of a ticket) plus one row's cells.
    return Object.assign({}, scan.crops || {}, (scan.rows || [])[row] || {});
}

function is_scan_image(src) {
    return typeof src === 'string' && /^data:image\/jpeg;base64,[A-Za-z0-9+/=]+$/.test(src);
}

function show_scan_crops(frm, crops) {
    // Put each handwritten part of the scan under its field, so the clerk types from it.
    // img-fluid (Frappe's own) keeps it inside the field with an old cached dashboards.css too.
    for (const [fieldname, keys] of Object.entries(SCAN_CROPS)) {
        const images = keys.filter(k => is_scan_image(crops[k])).map(k =>
            `<img class="diesel-scan-crop img-fluid" src="${crops[k]}" alt="${frappe.utils.escape_html(k)}">`);
        frm.set_df_property(fieldname, 'description',
            images.length ? `<span class="text-muted small">${__('From the scan')}</span>${images.join('')}` : '');
    }
}

function show_scan_review(frm, scan) {
    const esc = frappe.utils.escape_html;
    const rows = SCAN_FIELD_ORDER.filter(f => scan.fields[f] && scan.fields[f].status !== 'type').map(fieldname => {
        const s = scan.fields[fieldname];
        const current = frm.doc[fieldname];
        const differs = has_value(current) && has_value(s.value) && String(current) !== String(s.value);
        return { fieldname, s, current, differs };
    });
    const conflicts = rows.filter(r => r.differs);

    const badge = status => ({
        ok: `<span class="indicator-pill green">${__('OK')}</span>`,
        check: `<span class="indicator-pill orange">${__('Check')}</span>`,
        missing: `<span class="indicator-pill red">${__('Not found')}</span>`,
    })[status] || '';

    const table = rows.map(({ fieldname, s, current, differs }) => `
        <tr>
            <td>${esc(__(frappe.meta.get_label(frm.doctype, fieldname)))}</td>
            <td><b>${esc(format_value(frm, fieldname, s.value))}</b>
                ${differs ? `<div class="small text-muted">${__('Form has')}: ${esc(format_value(frm, fieldname, current))}</div>` : ''}</td>
            <td>${badge(s.status)}</td>
        </tr>`).join('');

    const list = (items, cls) => items.length
        ? `<ul class="diesel-scan-list ${cls}">${items.map(i => `<li>${esc(i)}</li>`).join('')}</ul>` : '';

    let dialog = null;  // declared first: Frappe may fire onchange while building the dialog

    // A sheet with several filled-in rows: let the clerk say which row this receipt is.
    const row_images = (scan.row_images || []).map((src, i) => is_scan_image(src)
        ? `<div class="diesel-scan-row-option"><b>${__('Row {0}', [i + 1])}</b><img class="diesel-scan-row" src="${src}" alt="${__('Row {0}', [i + 1])}"></div>`
        : '');
    const row_fields = (scan.rows || []).length > 1 ? [
        {fieldtype: 'HTML', fieldname: 'rows_preview', options: row_images.join('')},
        {
            fieldtype: 'Select',
            fieldname: 'row',
            label: __('This receipt is row'),
            options: scan.rows.map((_, i) => String(i + 1)).join('\n'),
            default: String((scan.row || 0) + 1),
            onchange: () => dialog && show_scan_crops(frm, scan_crops(scan, Number(dialog.get_value('row')) - 1)),
        },
    ] : [];

    dialog = new frappe.ui.Dialog({
        title: __('Suggested from the scan'),
        size: row_fields.length ? 'extra-large' : undefined,  // room for the row strips at a readable size
        fields: [
            ...row_fields,
            {
                fieldtype: 'HTML',
                fieldname: 'review',
                options: `
                    ${list(scan.warnings, 'text-danger')}
                    <table class="table table-bordered table-sm">
                        <thead><tr><th>${__('Field')}</th><th>${__('Will be set to')}</th><th></th></tr></thead>
                        <tbody>${table}</tbody>
                    </table>
                    ${list(scan.notes, 'text-muted small')}
                    <p class="small">${__('Type the hours, readings and time from the parts of the scan shown under each field.')}</p>`,
            },
            {
                fieldtype: 'Check',
                fieldname: 'overwrite',
                label: __('Replace the {0} value(s) already on the form', [conflicts.length]),
                hidden: conflicts.length === 0,
            },
        ],
        primary_action_label: __('Fill in Form'),
        primary_action: async (values) => {
            dialog.hide();
            await apply_scan(frm, rows, values.overwrite);
            frappe.show_alert({
                message: __('Suggestions filled in. Check the ones marked Check, then type the rest from the scan.'),
                indicator: 'orange',
            }, 7);
        },
    });
    // Messages sit above dialogs: one left open would cover this window and block every click.
    frappe.hide_msgprint(true);
    dialog.show();
}

async function apply_scan(frm, rows, overwrite) {
    // One field at a time, so each field's change handler (e.g. the bowser
    // filter on Site) runs in order.
    for (const { fieldname, s, current } of rows) {
        if (!has_value(s.value)) continue;
        if (has_value(current) && !overwrite) continue;
        await frm.set_value(fieldname, s.value);
    }
}

function has_value(v) {
    return v !== null && v !== undefined && v !== '';
}

function format_value(frm, fieldname, value) {
    // Display only. frappe.format returns HTML for most fields but a bare
    // number for some (seen on v16), so accept anything and fall back to the raw value.
    if (!has_value(value)) return '';
    const df = frappe.meta.get_docfield(frm.doctype, fieldname);
    try {
        const out = df ? frappe.format(value, df, { inline: true }, frm.doc) : value;
        return String(out ?? value).replace(/<[^>]*>/g, '');
    } catch (e) {
        return String(value);
    }
}
