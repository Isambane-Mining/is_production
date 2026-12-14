(() => {
  const esc = frappe.utils.escape_html;
  const method = 'is_production.production.page.excavator_production.excavator_production.get_data';

  frappe.pages['excavator-production'].on_page_load = wrapper => {
    const page = frappe.ui.make_app_page({
      parent: wrapper, title: __('Excavator Production'), single_column: true
    });
    const root = $('<section class="exc-prod" aria-live="polite"></section>').appendTo(page.main);
    let request = 0;
    let hours = [];
    let ready = false;
    const field = (fieldname, label, fieldtype, options, value) => page.add_field({
      fieldname, label: __(label), fieldtype, options, default: value, reqd: 1,
      change: refresh
    });
    const site = field('site', 'Site', 'Link', 'Location', frappe.defaults.get_user_default('Location'));
    const date = field('prod_date', 'Production Date', 'Date', null, frappe.datetime.get_today());
    const shift = field('shift', 'Shift', 'Select', 'Day\nNight', 'Day');

    async function refresh() {
      if (!ready) return;
      const token = ++request;
      const args = { site: site.get_value(), prod_date: date.get_value(), shift: shift.get_value() };
      if (!args.site || !args.prod_date || !args.shift) {
        root.text(__('Select a site, production date and shift.'));
        return;
      }
      root.text(__('Loading…'));
      try {
        const response = await frappe.call({ method, args });
        if (token !== request) return;
        hours = response.message || [];
        if (!hours.length) {
          root.text(__('No hours recorded for this shift.'));
          return;
        }
        draw(hours.length - 1);
      } catch (error) {
        if (token === request) root.text(__('Unable to load excavator production.'));
      }
    }

    function draw(selected) {
      const all = selected === hours.length;
      const rows = new Map();
      for (const hour of all ? hours : [hours[selected]]) {
        for (const { machine, bcm, groups } of hour.machines) {
          if (!rows.has(machine)) rows.set(machine, { total: 0, details: [] });
          const row = rows.get(machine);
          row.total += bcm;
          groups.forEach(({ distance, trucks }, index) => {
            const labels = trucks.map(t => `<span class="ep-truck">${esc(t)}</span>`).join(' ');
            row.details.push(`<div class="ep-group">
              <div>${all && !index ? `<small>${esc(hour.slot)}</small>` : ''}
                ${labels || '—'}</div>
              <div>${formatDistance(distance)}</div></div>`);
          });
        }
      }
      const peak = Math.max(1, ...Array.from(rows.values(), r => r.total));
      const nav = [...hours.map(h => h.slot), __('All hours')].map((label, i) =>
        `<button type="button" class="btn btn-sm ${i === selected ? 'btn-primary' : 'btn-default'}"
          aria-pressed="${i === selected}" data-hour="${i}">${esc(label)}</button>`).join('');
      const body = [...rows].sort(([a], [b]) => a.localeCompare(b)).map(([id, row]) =>
        `<div class="ep-row">
          <strong>${esc(id)}</strong>
          <div class="ep-output"><b>${row.total.toLocaleString()}</b>
            <progress aria-hidden="true" max="${peak}" value="${row.total}"></progress></div>
          <div>${row.details.join('')}</div>
        </div>`).join('');
      root.html(`<nav>${nav}</nav><div class="ep-table">
        <div class="ep-row ep-head"><div>${__('Excavator')}</div><div>${__('Production (BCM)')}</div>
          <div class="ep-group"><div>${__('Allocated ADTs')}</div><div>${__('Haul distance')}</div></div>
        </div>${body || `<div class="p-3">${__('No excavators recorded.')}</div>`}</div>`);
    }

    root.on('click', 'button[data-hour]', function () {
      draw(Number(this.dataset.hour));
      root.find('button[aria-pressed=true]').trigger('focus');
    });
    ready = true;
    $(wrapper).on('show', refresh);
    refresh();
  };

  function formatDistance(distance) {
    if (!distance) return `<span class="text-muted">${__('Not recorded')}</span>`;
    const range = distance.match(/^(\d+)\s*[-–]\s*(\d+)$/);
    return range ? `${range[1] / 1000}–${range[2] / 1000} km` : esc(distance);
  }
})();
