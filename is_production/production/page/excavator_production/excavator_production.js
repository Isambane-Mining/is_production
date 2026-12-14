(() => {
  const esc = frappe.utils.escape_html;
  const method = 'is_production.production.page.excavator_production.excavator_production.get_data';

  const dailyMethod = method.replace(/get_data$/, 'daily_report');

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
    const date = field('prod_date', 'Production Date', 'Date', null, frappe.datetime.add_days(frappe.datetime.get_today(), -1));
    const shift = field('shift', 'Shift', 'Select', '24 hours\nDay\nNight', '24 hours');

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
        if (args.shift === '24 hours') {
          const dailyArgs = {site: args.site, prod_date: args.prod_date};
          const {message} = await frappe.call({method: dailyMethod, args: dailyArgs});
          if (token === request) showDaily(message, dailyArgs);
          return;
        }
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

    function showDaily(report, args) {
      if (!report) {
        root.text(__('No hours recorded for this production day.'));
        return;
      }
      const filename = (args.site + '-' + args.prod_date).replace(/[^a-zA-Z0-9_-]/g, '-');
      const panel = $('<div>').css({maxWidth: '900px', margin: '16px auto'}).appendTo(root.empty());
      const actions = $('<div>').css({display: 'flex', gap: 8, marginBottom: 12}).appendTo(panel);
      const images = report.pages.map(data => 'data:image/png;base64,' + data);
      $('<a class="btn btn-default">').text(__('Download PNG')).attr({
        href: images[0], download: filename + '.png'
      }).appendTo(actions);
      const pdf = $('<button class="btn btn-primary" type="button">').text(__('Download PDF')).appendTo(actions);
      pdf.on('click', async () => {
        pdf.prop('disabled', true);
        try {
          const result = await frappe.call({method: dailyMethod, args: {...args, pdf: 1}});
          if (!result.message?.pdf || !panel[0].isConnected) return;
          const bytes = Uint8Array.from(atob(result.message.pdf), ch => ch.charCodeAt(0));
          const url = URL.createObjectURL(new Blob([bytes], {type: 'application/pdf'}));
          const link = document.createElement('a');
          link.download = filename + '.pdf';
          link.href = url;
          link.click();
          setTimeout(() => URL.revokeObjectURL(url), 30000);
        } catch (error) {
          frappe.msgprint(__('Unable to export PDF.'));
        } finally {
          pdf.prop('disabled', false);
        }
      });
      if (report.hours !== 24) {
        $('<div class="alert alert-warning">').text(
          __('Partial day. {0} of 24 hours recorded.', [report.hours])
        ).appendTo(panel);
      }
      const addImage = (parent, src, alt) => $('<img>').attr({src, alt}).css({
        display: 'block', width: '100%', height: 'auto', borderRadius: 10, marginBottom: 12
      }).appendTo(parent);
      addImage(panel, images[0], __('Excavator production for {0} on {1}', [args.site, args.prod_date]));
      if (images.length > 1) {
        const details = $('<details>').appendTo(panel);
        $('<summary>').text(__('Truck allocations by haul distance')).css({
          cursor: 'pointer', padding: '12px 0', fontWeight: 600
        }).appendTo(details);
        images.slice(1).forEach(src => addImage(details, src, __('Truck allocations')));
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
