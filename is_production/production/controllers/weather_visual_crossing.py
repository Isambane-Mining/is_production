"""Visual Crossing Timeline forecast adapter, independent of Frappe."""
from datetime import timedelta
from is_production.production.controllers.weather_open_meteo import coordinates, parse_forecast

ENDPOINT = 'https://weather.visualcrossing.com/VisualCrossingWebServices/rest/services/timeline'


def parse_timeline(payload, start, days):
    if payload['tzoffset'] != 2:
        raise ValueError('Forecast is not in South African local time.')
    rows = payload['days']
    expected = [(start + timedelta(days=i)).isoformat() for i in range(days+1)]
    if [row['datetime'] for row in rows] != expected:
        raise ValueError('Forecast lacks the complete date range and final midnight.')
    times, precip, prob = [], [], []
    for date, row in zip(expected, rows):
        hours = row['hours'] if date != expected[-1] else row['hours'][:1]
        for hour in hours:
            stamp = hour['datetime']
            if len(stamp) != 8 or not stamp.endswith(':00:00'):
                raise ValueError('Expected hourly timestamps.')
            times.append(f'{date}T{stamp[:5]}')
            precip.append(hour.get('precip'))
            prob.append(hour.get('precipprob'))
    return parse_forecast({
        'utc_offset_seconds':7200,
        'hourly_units':{'precipitation':'mm'},
        'hourly':{'time':times,'precipitation':precip,'precipitation_probability':prob},
    },start,days)


def fetch_visual_crossing(lat, lon, start, days, key=None):
    import requests
    lat, lon = coordinates(lat, lon)
    end = start + timedelta(days=days)
    url = f'{ENDPOINT}/{lat:.4f},{lon:.4f}/{start.isoformat()}/{end.isoformat()}'
    params = {'unitGroup':'metric', 'contentType':'json', 'include':'days,hours',
              'elements':'datetime,precip,precipprob'}
    if key:
        params['key'] = key
    try:
        response = requests.get(url, params=params, timeout=(3,6), allow_redirects=False)
        if response.status_code != 200:
            return None
        return parse_timeline(response.json(),start,days)
    except (requests.RequestException, ValueError, TypeError, KeyError, IndexError, OverflowError):
        # Never return provider exception details or substitute demo weather.
        return None


def fetch_history(lat, lon, start, end, key=None):
    import requests
    from is_production.production.controllers.weather_archive_data import normalize_history
    if not 0 <= (end-start).days < 31:
        raise ValueError('Historical requests are limited to 31 daily records.')
    lat,lon = coordinates(lat,lon)
    url = f'{ENDPOINT}/{lat:.4f},{lon:.4f}/{start.isoformat()}/{end.isoformat()}'
    params = {'unitGroup':'metric','contentType':'json','include':'days','elements':'datetime,precip'}
    if key:
        params['key'] = key
    try:
        response = requests.get(url,params=params,timeout=(3,8),allow_redirects=False)
        if response.status_code != 200:
            return None
        return normalize_history(response.json(),start,end)
    except (requests.RequestException,ValueError,TypeError,KeyError,IndexError,OverflowError):
        return None
