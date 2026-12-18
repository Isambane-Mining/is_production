frappe.ui.form.on('Weather Forecast Snapshot', {
  refresh(frm) {
    const escape = value => frappe.utils.escape_html(String(value ?? '—'));
    const number = value => value == null ? '—' : escape(frappe.format(value, {fieldtype:'Float',precision:3}));
    let rows;
    try { rows = JSON.parse(frm.doc.forecast_data || '[]'); } catch { rows = []; }
    if (!Array.isArray(rows)) rows = [];
    frm.fields_dict.daily_preview.$wrapper.html(
      '<h5>Saved daily forecast</h5><div class="table-responsive"><table class="table table-bordered">'
      + '<thead><tr><th>Forecast date (SAST)</th><th>Rainfall (mm)</th><th>Chance (%)</th></tr></thead><tbody>'
      + rows.filter(row => row && typeof row === 'object').map(row => `<tr><td>${escape(row.date)}</td><td>${number(row.rain)}</td><td>${number(row.chance)}</td></tr>`).join('')
      + '</tbody></table></div>');
  }
});
