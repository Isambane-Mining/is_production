import json
from frappe.model.document import Document
from is_production.production.controllers.weather_archive_data import snapshot_display


class WeatherForecastSnapshot(Document):
    def before_insert(self):
        try:
            rows = json.loads(self.forecast_data)
        except (ValueError, TypeError):
            rows = []
        self.update(snapshot_display(self.site, self.saved_at, self.first_forecast_date,
                                     self.last_forecast_date, rows))
