/* Read-only operational-day heatmap; shared styles live in dashboards.css. */
(() => {
  const esc = frappe.utils.escape_html;
  frappe.pages['hauling-distance'].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Hauling Distance'), single_column: true });
    const view = new HaulingDistance(page);
    $(wrapper).data('haulingDistance', view);
  };

  class HaulingDistance {
    constructor(page) {
      this.page = page;
      this.request = 0;
      this.root = $('<div class="hauling-distance"><div class="hd-content" aria-live="polite"></div></div>').appendTo(page.main);
      const today = frappe.datetime.get_today();
      this.from = page.add_field({ fieldname: 'from_date', label: __('From Date'), fieldtype: 'Date',
        default: today.slice(0, 8) + '01', reqd: 1, change: () => this.refresh() });
      this.to = page.add_field({ fieldname: 'to_date', label: __('To Date'), fieldtype: 'Date',
        default: today, reqd: 1, change: () => this.refresh() });
      this.siteFilter = page.add_field({
      fieldname: 'sites',
      label: __('Site'),
      fieldtype: 'MultiSelectList',
      placeholder: __('All Sites'),
      get_data: () => (this.data?.sites || []).map(row => ({
        value: row.site,
        label: esc(row.site),
        description: ''
      })),
      change: () => {
        if (this.data) this.render(this.data);
      }
    });

    page.page_form.addClass('hd-filters');
      for (const control of [this.from, this.to, this.siteFilter]) {
        const id = `hauling-distance-${control.df.fieldname}`;
        control.$input.attr('id', id);
        $('<label class="hd-filter-label"></label>').attr('for', id).text(__(control.df.label)).prependTo(control.$wrapper);
      }
      $('<div class="hd-legend"><span><i class="hd-green"></i>' + __('Recorded') +
        '</span><span><i class="hd-red"></i>' + __('Missing') + '</span></div>').appendTo(page.page_form);
      this.ready = this.refresh();
    }

    async refresh() {
      if (!this.from || !this.to) return;
      const token = ++this.request;
    this.data = null;
      const start = this.from.get_value(), end = this.to.get_value();
      const content = this.root.find('.hd-content');
      content.empty(); // Never show a previous date range after an invalid selection or failed request.
      if (!start || !end || end < start) {
        content.text(__('Select a valid From Date and To Date.'));
        return;
      }
      content.text(__('Loading…'));
      try {
        const result = await frappe.call({ method: 'is_production.production.page.hauling_distance.hauling_distance.get_data',
          args: { from_date: start, to_date: end } });
        if (token !== this.request) return;
        this.data = result.message;
        this.render(this.data);
      } catch (error) {
        if (token === this.request) content.text(__('Unable to load hauling distances. Please try again.'));
      }
    }

    tooltip(site, day) {
      const lines = [`${site} · ${day.date}`, day.captured ? __('Recorded setup (may be carried forward)') : __('No hauling distance recorded')];
      for (const exc of day.excavators) {
        const identity = exc.asset && exc.asset !== exc.label ? `${exc.label} (${exc.asset})` : exc.label;
        lines.push(`${identity}: ${exc.distances.join(', ')} m`);
      }
      for (const change of day.changes) {
        lines.push(`${__('Changed')} · ${change.excavator}: ${change.from.join(', ')} → ${change.to.join(', ')} m (${__('previous')}: ${change.previous_date})`);
      }
      return lines.join('\n');
    }

    render(data) {
      const content = this.root.find('.hd-content').empty();
      if (!data.sites.length) {
        content.text(__('No permitted production sites.'));
        return;
      }
      const selected = this.siteFilter.get_value() || [];
      const sites = data.sites.filter(row => !selected.length || selected.includes(row.site));
      const months = new Map();
      data.dates.forEach((day, index) => {
        const key = day.slice(0, 7);
        if (!months.has(key)) months.set(key, []);
        months.get(key).push(index);
      });
      content.html(Array.from(months.values(), indices =>
        this.monthTable(data.dates, indices, sites, months.size > 1)
      ).join(''));
    }

    monthTable(dates, indices, sites, multiple) {
      const first = frappe.datetime.str_to_obj(dates[indices[0]]);
      const month = first.toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
      const suffix = multiple ? '' : `<small>${esc(first.toLocaleDateString(undefined, { month: 'short' }))}</small>`;
      const headings = indices.map(i => {
        const day = dates[i];
        return `<th scope="col" title="${esc(day)}">${esc(day.slice(8))}${suffix}</th>`;
      }).join('');
      const rows = sites.map(site => `<tr><th scope="row" class="hd-site">${esc(site.site)}</th>${indices.map(i => {
        const day = site.days[i];
        const tip = this.tooltip(site.site, day);
        return `<td><div class="hd-cell ${day.captured ? 'hd-green' : 'hd-red'}" tabindex="0" title="${esc(tip)}" aria-label="${esc(tip)}">${day.changed ? `<span class="hd-changed">${__('Changed')}</span>` : ''}</div></td>`;
      }).join('')}</tr>`).join('');
      return `<section class="hd-month">
        ${multiple ? `<h3>${esc(month)}</h3>` : ''}
        <div class="hd-scroll" role="region" aria-label="${__('Hauling distance by site and date')} · ${esc(month)}" tabindex="0">
          <table class="hd-table"><thead><tr><th class="hd-site" scope="col">${__('Site')}</th>${headings}</tr></thead><tbody>${rows}</tbody></table>
        </div>
      </section>`;
    }
  }
})();
