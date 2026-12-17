import frappe
from frappe import _
from frappe.model.document import Document
from is_production.production.controllers.weather_open_meteo import coordinates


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
            if frappe.local.site != 'juan.isambane.co.za':
                frappe.throw(_('The weather provider pilot is restricted to LAB.'))
            if self.provider not in ('Visual Crossing (free)', 'Open-Meteo (commercial)'):
                frappe.throw(_('Choose a supported weather provider.'))
            if not any(row.enabled for row in (self.sites or [])):
                frappe.throw(_('Enable at least one site.'))
            if self.provider == 'Open-Meteo (commercial)' and not self.open_meteo_key:
                frappe.throw(_('Enter an Open-Meteo commercial API key.'))
