frappe.listview_settings["Weather Forecast Snapshot"] = {
  hide_name_column: true,
  formatters: {
    total_forecast_rainfall(value) {
      if (value == null || (typeof value === 'string' && value.trim() === '')) return __('No reading yet');
      if (Number(value) === 0) return __('0 mm (no rain)');
      return `${frappe.format(value, {fieldtype:'Float',precision:3})} mm`;
    }
  }
};
