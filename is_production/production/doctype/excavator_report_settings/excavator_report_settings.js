frappe.ui.form.on("Excavator Report Settings", {
    refresh(frm) {
        frm.set_intro(__("One email per recipient with a PNG for each selected site. Times are South African."), "blue");
    }
});

frappe.ui.form.on("Excavator Report Recipient", {
    choose_sites(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        const selected = JSON.parse(row.locations_json || "[]");
        const dialog = new frappe.ui.Dialog({
            title: __("Select report sites"),
            fields: [{
                fieldname: "sites", label: __("Sites"), fieldtype: "MultiSelectList",
                options: "Location",
                get_data: txt => frappe.db.get_link_options("Location", txt)
            }],
            primary_action_label: __("Apply"),
            async primary_action() {
                const sites = dialog.get_value("sites") || [];
                if (!Array.isArray(sites) || !sites.length) {
                    frappe.msgprint(__("Select at least one site."));
                    return;
                }
                await frappe.model.set_value(cdt, cdn, "locations_json", JSON.stringify(sites));
                await frappe.model.set_value(cdt, cdn, "site_list", sites.join(", "));
                frm.refresh_field("recipients");
                dialog.hide();
            }
        });
        dialog.show();
        dialog.set_value("sites", selected);
    }
});
