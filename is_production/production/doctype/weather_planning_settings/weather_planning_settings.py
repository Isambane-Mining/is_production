import frappe
from frappe import _
from frappe.model.document import Document
from is_production.production.controllers.weather_open_meteo import coordinates
from is_production.production.controllers.weather_schedule_policy import WEATHER_LAB_SITE, can_collect_rainfall


class WeatherPlanningSettings(Document):
    def validate(self):
        seen = set()
        for row in self.sites or []:
            if row.location in seen:
                frappe.throw(_('Use only one weather configuration per Location.'))
            seen.add(row.location)
            try:
                coordinates(row.latitude, row.longitude)
            except (ValueError, TypeError, OverflowError):
                frappe.throw(_('Enter valid decimal latitude and longitude for every Location.'))
        if self.enable_forecasts:
            if frappe.local.site != WEATHER_LAB_SITE:
                frappe.throw(_('The weather provider pilot is restricted to LAB.'))
            if self.provider not in ('Visual Crossing (free)', 'Open-Meteo (commercial)'):
                frappe.throw(_('Choose a supported weather provider.'))
            if not any(row.enabled for row in (self.sites or [])):
                frappe.throw(_('Enable at least one site.'))
            if self.provider == 'Open-Meteo (commercial)' and not self.open_meteo_key:
                frappe.throw(_('Enter an Open-Meteo commercial API key.'))

        if self.enable_automatic_collection:
            if not can_collect_rainfall(frappe.local.site):
                frappe.throw(_('Automatic rainfall collection is not allowed on this ERP site.'))
            if self.provider != 'Visual Crossing (free)' or (
                frappe.local.site == WEATHER_LAB_SITE and not self.enable_forecasts
            ):
                frappe.throw(_('Enable Visual Crossing before enabling automatic collection.'))
            if not 1 <= len(self._active_sites()) <= 20:
                frappe.throw(_('Enable between 1 and 20 locations for automatic weather collection.'))

    def _active_sites(self):
        return {(row.location,row.latitude,row.longitude) for row in (self.sites or []) if row.enabled}

    def on_update(self):
        if not self.enable_automatic_collection or not can_collect_rainfall(frappe.local.site):
            return
        previous = self.get_doc_before_save()
        if not previous or not previous.enable_automatic_collection or self._active_sites() - previous._active_sites():
            from is_production.production.controllers.weather_scheduler import queue_initial_collection
            queue_initial_collection()
