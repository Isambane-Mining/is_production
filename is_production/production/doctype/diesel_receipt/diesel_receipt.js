// Copyright (c) 2025, Isambane Mining (Pty) Ltd and contributors
// For license information, please see license.txt

const SCAN_METHOD = 'is_production.production.doctype.diesel_receipt.diesel_receipt.scan_receipt';

// Order matters: location first, so the bowser filter and tank are valid when they are set.
const SCAN_FIELD_ORDER = [
    'location', 'asset_name', 'diesel_receipt_tank', 'date_time_diesel_receipt',
    'bowser_plant_hours_km', 'open_reading_ltrs', 'close_reading_ltrs',
    'employee_name', 'diesel_receipt',
];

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
        if (frm.doc.docstatus === 0 && frm.doc.diesel_) {
            frm.add_custom_button(__('Read Scan'), () => scan_diesel_sheet(frm));
        }
    },
    diesel_: function(frm) {
        // A new scan was attached: read it straight away.
        if (frm.doc.diesel_ && frm.doc.docstatus === 0) {
            scan_diesel_sheet(frm);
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

function scan_diesel_sheet(frm) {
    return frappe.call({
        method: SCAN_METHOD,
        args: { file_url: frm.doc.diesel_, docname: frm.doc.name },
        freeze: true,
        freeze_message: __('Reading the diesel sheet...'),
    }).then(r => {
        if (r.message) show_scan_review(frm, r.message);
    });
}

function show_scan_review(frm, scan) {
    const esc = frappe.utils.escape_html;
    const rows = SCAN_FIELD_ORDER.filter(f => scan.fields[f]).map(fieldname => {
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
            <td class="text-muted">${esc(s.read_as ?? '')}</td>
            <td><b>${esc(format_value(frm, fieldname, s.value))}</b>
                ${differs ? `<div class="small text-muted">${__('Form has')}: ${esc(format_value(frm, fieldname, current))}</div>` : ''}</td>
            <td>${badge(s.status)}</td>
        </tr>`).join('');

    const list = (items, cls) => items.length
        ? `<ul class="${cls}" style="padding-left: 1.2em">${items.map(i => `<li>${esc(i)}</li>`).join('')}</ul>` : '';

    const dialog = new frappe.ui.Dialog({
        title: __('Check the values read from the scan'),
        size: 'large',
        fields: [
            {
                fieldtype: 'HTML',
                fieldname: 'review',
                options: `
                    ${list(scan.warnings, 'text-danger')}
                    <table class="table table-bordered table-sm">
                        <thead><tr>
                            <th>${__('Field')}</th><th>${__('Written on sheet')}</th>
                            <th>${__('Will be set to')}</th><th></th>
                        </tr></thead>
                        <tbody>${table}</tbody>
                    </table>
                    ${list(scan.notes, 'text-muted small')}`,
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
                message: scan.warnings.length
                    ? __('Form filled in. Please fix the items marked Check or Not found.')
                    : __('Form filled in from the scan. Please check it before saving.'),
                indicator: scan.warnings.length ? 'orange' : 'green',
            }, 7);
        },
    });
    dialog.show();
}

async function apply_scan(frm, rows, overwrite) {
    // One field at a time, so each field's change handler (e.g. the bowser
    // filter on Site, litres dispensed on the readings) runs in order.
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
