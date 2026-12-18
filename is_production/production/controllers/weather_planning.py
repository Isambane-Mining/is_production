"""Pure planning calculations and demo provider. No ERP writes or network IO."""
from datetime import date, timedelta
from calendar import monthrange
from math import isfinite
from statistics import mean
from typing import Protocol

RAIN = (0,4,0,18,10,0,0,2,0,6,0,12,0,0)
LOSS = (0,1,0,6,3,0,0,1,0,2,0,4,0,0)
CHANCE = (5,60,10,90,80,10,5,40,10,65,5,85,10,5)
OBSERVED = (0,8,0,12,4,0,0,16,0,0,12,0,18,0,14,0)
OBSERVED_LOSS = (0,2,0,3,1,0,0,4,0,0,4,0,6,0,4,0)
MONTHS = (130,115,100,75,40,15,10,12,35,65,90,110)

class WeatherProvider(Protocol):
    def projected(self, site: str, day: date, index: int) -> tuple: ...
    def observed(self, site: str, day: date) -> tuple: ...

class DemoWeather:
    def factor(self, site):
        return 1 if site.casefold() == 'klipfontein' else (70 + sum(map(ord, site)) % 26) / 100

    def projected(self, site, day, index):
        f = self.factor(site)
        rain = round(RAIN[index] * f, 2)
        hours = [round(rain * x, 5) for x in (.2,.4,.3,.1)]
        return rain, CHANCE[index], LOSS[index], [0]*12 + hours + [0]*8

    def observed(self, site, day):
        f = self.factor(site)
        if day.year == 2026 and day.month == 12 and day.day <= 16:
            return round(OBSERVED[day.day-1]*f, 2), OBSERVED_LOSS[day.day-1]
        n = monthrange(day.year, day.month)[1]
        if day.day not in range(2, n+1, 3):
            return 0, 0
        mm = round(MONTHS[day.month-1] * f * (1 + (day.year % 5 - 2) / 20)
                   / len(range(2, n+1, 3)), 2)
        return mm, round(mm / 4, 1)

DEMO = DemoWeather()

def rate_check(rate):
    if not isfinite(rate) or not 0 <= rate <= 1_000_000:
        raise ValueError('Enter a nonnegative planned BCM/hour (up to 1,000,000).')

def forecast(site, start, days, rate, provider=DEMO, plan_hours=lambda _:18):
    rate_check(rate)
    if days not in (7,14):
        raise ValueError('Select a 7-day or 14-day forecast.')
    for_rows = []
    for i in range(days):
        day = start + timedelta(days=i)
        rain, chance, loss, hourly = provider.projected(site, day, i)
        plan = max(0, plan_hours(day))
        lost = min(plan, max(0, loss))
        work = plan-lost
        for_rows.append(dict(date=day.isoformat(), rain=rain, chance=chance,
                             lost=lost, plan=plan, work=work, bcm=round(work*rate, 2), hourly=hourly))
    return for_rows

def history(site, start, end, rate, provider=DEMO):
    rate_check(rate)
    span = (end-start).days
    if not 0 <= span <= 365:
        raise ValueError('Choose an ordered date range of up to 366 days.')
    rows = []
    for offset in range(span+1):
        d = start + timedelta(days=offset)
        rain, lost = provider.observed(site, d)
        rows.append(dict(date=d.isoformat(), rain=rain, lost=lost, bcm=round(lost*rate,2)))
    return rows

def seasonality(site, cutoff, provider=DEMO):
    years = list(range(cutoff.year-5, cutoff.year))
    def total(year, month, through=None):
        days = min(through or 31, monthrange(year, month)[1])
        return sum(provider.observed(site, date(year, month, d))[0] for d in range(1,days+1))
    def baseline(month, through=None):
        return round(mean(total(y, month, through) for y in years),2)
    rows = []
    next_year_month = cutoff.year*12 + cutoff.month-1
    for key in range(cutoff.year*12, next_year_month+5):
        y, m0 = divmod(key,12)
        m = m0+1
        full = baseline(m)
        future = key > next_year_month
        days = cutoff.day if key == next_year_month else None
        base = baseline(m, days) if days else full
        rows.append(dict(date=date(y,m,1).isoformat(), kind='Estimate' if future else 'MTD' if days else 'Actual',
                         baseline=base, full_month_average=full, days=days,
                         actual=None if future else round(total(y,m,days),2),
                         estimate=full if future else None))
    return dict(years=years, rows=rows)
