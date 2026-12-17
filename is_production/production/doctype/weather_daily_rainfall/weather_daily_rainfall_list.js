frappe.listview_settings["Weather Daily Rainfall"] = {
  hide_name_column: true,
  formatters: {
    rainfall_mm(value) {
      return value == null || value === '' ? 'Missing' : `${frappe.format(value, {fieldtype:'Float',precision:3})} mm`;
    }
  }
};
