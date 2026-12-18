"""Open-Meteo commercial forecast adapter, independent of Frappe."""
from datetime import timedelta
from math import isfinite

ENDPOINT = 'https://customer-api.open-meteo.com/v1/forecast'


def coordinates(latitude, longitude):
    lat, lon = float(latitude), float(longitude)
    if not isfinite(lat) or not isfinite(lon) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError('Enter valid latitude and longitude in decimal degrees.')
    return lat, lon


def parse_forecast(payload, start, days):
    hourly = payload['hourly']
    if payload['utc_offset_seconds'] != 7200 or payload['hourly_units']['precipitation'] != 'mm':
        raise ValueError('Unexpected forecast timezone or units.')
    rows = []
    for i in range(days):
        date = start + timedelta(days=i)
        day = date.isoformat()
        next_day = (date + timedelta(days=1)).isoformat()
        # Open-Meteo timestamps precipitation at interval end: D 00:00 is not part of D.
        stamps = [f'{day}T{hour:02d}:00' for hour in range(1, 24)] + [f'{next_day}T00:00']
        j = i * 24 + 1
        amounts = hourly['precipitation'][j:j+24]
        if hourly['time'][j:j+24] != stamps or len(amounts) != 24:
            raise ValueError('Incomplete forecast timeline.')
        if any(type(v) not in (float,int) or not isfinite(v) or v < 0 for v in amounts):
            raise ValueError('One or more hourly precipitation amounts are unavailable.')
        probs = (hourly.get('precipitation_probability') or [])[j:j+24]
        chance = max(probs) if len(probs) == 24 and all(
            type(p) in (float,int) and isfinite(p) and 0 <= p <= 100 for p in probs
        ) else None
        rows.append(dict(date=day, rain=round(sum(amounts),2), chance=chance, hourly=amounts,
                         plan=None, lost=None, work=None, bcm=None))
    return rows


def fetch_forecast(lat, lon, key, start, days):
    import requests
    try:
        response = requests.get(ENDPOINT, params={
            'latitude':lat, 'longitude':lon, 'apikey':key,
            'timezone':'Africa/Johannesburg', 'start_date':start.isoformat(),
            'end_date':(start + timedelta(days=days)).isoformat(),
            'hourly':'precipitation,precipitation_probability',
        }, timeout=(3, 6), allow_redirects=False)
        if response.status_code != 200:
            return None
        return parse_forecast(response.json(), start, days)
    except (requests.RequestException, ValueError, TypeError, KeyError, IndexError, OverflowError):
        # Never show provider URLs, exception strings, response bodies or keys.
        return None
