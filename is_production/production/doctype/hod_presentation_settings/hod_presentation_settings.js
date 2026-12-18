(() => {
frappe.ui.form.on('HOD Presentation Settings', {
    refresh(frm) {
        // These properties affect only this form, not other users of the shared tables.
        const live = ['www.isambane.co.za', 'isambane.co.za'].includes(frappe.boot.sitename);
        frm.set_df_property('enable_weekly_dispatch', 'hidden', !live);
        if (frm.doc.last_presentation) {
            frm.add_custom_button(__('Last delivered file'), () => frappe.set_route('Form', 'File', frm.doc.last_presentation));
        }
        frm.add_custom_button(__('Delivery history'), () => frappe.set_route('List', 'HOD Presentation Delivery'));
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
            const open = row => {
                const sites = hodRecipientSites(row);
                if (!sites.length) {
                    return frappe.msgprint(__('This recipient has no sites yet. Open their row and select the sites they should receive.'));
                }
                return hodPreviewSites(frm, sites);
            };
            if (recipients.length === 1) return open(recipients[0]);
            frappe.prompt([{fieldname:'recipient', label:__('Recipient'), fieldtype:'Select',
                options:recipients.map(row => row.user), reqd:1}],
                values => open(recipients.find(row => row.user === values.recipient)),
                __('Preview recipient sites'), __('Preview'));
        });
        const missing = (frm.doc.recipients || []).filter(row => row.user && !hodRecipientSites(row).length).length;
        const automatic = live && Number(frm.doc.enable_weekly_dispatch) && frm.doc.delivery_site === frappe.boot.sitename;
        const status = automatic
            ? __('Automatic delivery: Monday at 06:00 SAST. Preview sends no email.')
            : __('Automatic delivery is off. Preview sends no email.');
        frm.set_intro(missing
            ? status + ' ' + __('Select sites for the {0} recipient(s) with no sites assigned.', [missing])
            : status, missing ? 'orange' : automatic ? 'green' : 'blue');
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
        if (frm.doctype !== 'HOD Presentation Settings') return;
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
        if (frm.doctype === 'HOD Presentation Settings' && locals[cdt][cdn].hod_sites) {
            return frappe.model.set_value(cdt, cdn, 'hod_sites', '').then(() => {
                const open = frm.fields_dict.recipients.grid.get_row(cdn)?.grid_form;
                if (open?.wrapper.is(':visible')) return frm.script_manager.trigger('form_render', cdt, cdn);
            });
        }
    }
});
})();
