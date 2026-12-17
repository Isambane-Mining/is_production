frappe.listview_settings["Weather Forecast Snapshot"] = {
  hide_name_column: true,
  formatters: {
    total_forecast_rainfall(value) {
      return value == null || value === '' ? 'Missing' : `${frappe.format(value, {fieldtype:'Float',precision:3})} mm`;
    }
  }
};
