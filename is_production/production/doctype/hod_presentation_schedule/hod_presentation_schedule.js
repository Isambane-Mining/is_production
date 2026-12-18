(() => {
frappe.ui.form.on('HOD Presentation Schedule', {
    refresh(frm) {
        if (frm.doc.name === 'Daily HOD') {
            frm.disable_save();
            for (const field of frm.meta.fields) {
                if (field.fieldname) frm.set_df_property(field.fieldname, 'read_only', 1);
            }
            frm.set_intro(__('This record is retained for delivery history. Configure Daily HOD in HOD Presentation Settings.'));
            frm.add_custom_button(__('HOD Presentation Settings'), () => frappe.set_route('Form', 'HOD Presentation Settings'));
            return;
        }
        // These properties affect only this form, not other users of the shared tables.
        frm.fields_dict.recipients.grid.update_docfield_property('enabled', 'read_only', 1);
        const grid = frm.fields_dict.recipients.grid;
        grid.update_docfield_property('receive_all_sites', 'hidden', 1);
        grid.update_docfield_property('hod_sites', 'hidden', 1);
        grid.update_docfield_property('user_email', 'read_only', 1);
        grid.update_docfield_property('user', 'label', __('Recipient'));
        const formula = frm.fields_dict.au_target_filter;
        for (const option of formula.$input?.find('option').toArray() || []) {
            if (['85% A & U', '100% A & U'].includes(option.value)) {
                option.textContent = __('Isambane Formula') + ' ' + option.value;
            }
        }
        frm.add_custom_button(__('Preview in HOD'), () => {
            const recipients = (frm.doc.recipients || []).filter(row => row.user);
            if (!recipients.length) return frappe.msgprint(__('Add a recipient first.'));
            const open = row => hodPreviewSites(frm, hodRecipientSites(row));
            if (recipients.length === 1) return open(recipients[0]);
            frappe.prompt([{fieldname:'recipient', label:__('Recipient'), fieldtype:'Select',
                options:recipients.map(row => row.user), reqd:1}],
                values => open(recipients.find(row => row.user === values.recipient)),
                __('Preview recipient sites'), __('Preview'));
        });
        const scheduleMatches = frm.doc.enabled && frm.doc.name === 'Daily HOD' &&
            frm.doc.delivery_site === frappe.boot.sitename &&
            frm.doc.frequency === 'Weekly' && frm.doc.weekday === 'Monday' &&
            /^06:00(:00)?$/.test(frm.doc.send_time || '');
        const inactive = __('Automatic delivery is inactive for these settings. Preview uses your own access and sends no email.');
        frappe.db.get_single_value('HOD Presentation Settings', 'enable_weekly_dispatch')
            .then(enabled => {
                const automatic = Boolean(Number(enabled)) && scheduleMatches;
                frm.set_intro(automatic
                    ? __('Weekly HOD dispatch is enabled for this site. Preview uses your own access and sends no email.')
                    : inactive, automatic ? 'green' : 'blue');
            })
            .catch(() => frm.set_intro(inactive, 'blue'));
    }
});

function hodPreviewSites(frm, site) {
    if (!site.length) return frappe.msgprint(__('Select at least one site.'));
    const today = frappe.datetime.get_today();
    const day = new Date(today + 'T00:00:00Z').getUTCDay();
    frappe.route_options = {
        site, end_date: frappe.datetime.add_days(today, -(day || 7)),
        presentation_type: frm.doc.presentation_type || 'All',
        summary_type: frm.doc.summary_type, machine_scope: frm.doc.machine_scope,
        asset_ownership: frm.doc.asset_ownership, au_target_filter: frm.doc.au_target_filter
    };
    frappe.set_route('hod-presentation');
}

function hodRecipientSites(row) {
    try {
        const sites = JSON.parse(row.hod_sites || '[]');
        return Array.isArray(sites) ? sites.filter(site => typeof site === 'string') : [];
    } catch {
        return [];
    }
}

frappe.ui.form.on('Production Notification Recipient', {
    form_render(frm, cdt, cdn) {
        if (frm.doctype !== 'HOD Presentation Schedule' || frm.doc.name === 'Daily HOD') return;
        const editor = frm.fields_dict.recipients.grid.get_row(cdn)?.grid_form;
        const row = locals[cdt][cdn];
        if (!editor || row.parentfield !== 'recipients') return;
        const fields = editor.fields_dict;
        fields.receive_all_sites?.$wrapper.hide();
        fields.hod_sites?.$wrapper.hide();
        editor.form_area.find('.hod-recipient-picker').remove();
        const parent = $('<div class="hod-recipient-picker"></div>');
        if (fields.notes) parent.insertBefore(fields.notes.$wrapper);
        else parent.appendTo(editor.form_area);
        const selected = hodRecipientSites(row);
        if (!frm.is_new() && !frm.perm[0].write) {
            parent.text(selected.join(', '));
            return;
        }
        let last = JSON.stringify(selected);
        const picker = frappe.ui.form.make_control({
            parent, render_input: true,
            df: {
                fieldname: 'selected_hod_sites', label: __('Sites'), fieldtype: 'MultiSelectList',
                reqd: 1, placeholder: __('Choose sites for this recipient'),
                get_data(txt) {
                    return frappe.db.get_link_options('Location', txt);
                },
                onchange() {
                    const chosen = [...new Set(picker.get_value())];
                    if (last === JSON.stringify(chosen)) return;
                    last = JSON.stringify(chosen);
                    frappe.model.set_value(cdt, cdn, 'hod_sites', last);
                    summary.text(chosen.join(', '));
                }
            }
        });
        const summary = $('<small class="text-muted"></small>').appendTo(parent);
        summary.text(selected.join(', '));
        return picker.set_value(JSON.parse(last));
    },
    user(frm, cdt, cdn) {
        if (frm.doctype === 'HOD Presentation Schedule' && frm.doc.name !== 'Daily HOD' && locals[cdt][cdn].hod_sites) {
            return frappe.model.set_value(cdt, cdn, 'hod_sites', '').then(() => {
                const open = frm.fields_dict.recipients.grid.get_row(cdn)?.grid_form;
                if (open?.wrapper.is(':visible')) return frm.script_manager.trigger('form_render', cdt, cdn);
            });
        }
    }
});
})();
