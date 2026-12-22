"""Clock and replay policy for automatic Weather Planning collection."""
from datetime import timedelta


def cron_for(timezone):
    if timezone == 'Africa/Johannesburg':
        return '10 0,6,12,18 * * *', '40 6 * * *'
    if timezone in ('UTC','Etc/UTC','GMT'):
        return '10 4,10,16,22 * * *', '40 4 * * *'
    raise ValueError('Weather scheduling supports a Johannesburg or UTC site timezone.')


def lookback(today, has_history, latest=None):
    days = 30 if not has_history else 7
    if latest:
        days = min(30,max(days,(today-latest).days-1))
    return today-timedelta(days=days), today-timedelta(days=1)


WEATHER_LAB_SITE = "juan.isambane.co.za"
LIVE_RAINFALL_SITES = frozenset({"isambane.co.za", "www.isambane.co.za"})


def can_collect_rainfall(site):
    return site == WEATHER_LAB_SITE or site in LIVE_RAINFALL_SITES
