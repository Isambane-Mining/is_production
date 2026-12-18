"""Provider history validation and deterministic archive identities."""
import json
from datetime import date
from hashlib import sha256
from math import isfinite


def history_window(start, end, today):
    a, b = date.fromisoformat(start or ''), date.fromisoformat(end or '')
    if b >= today or not 0 <= (b-a).days < 31:
        raise ValueError('Choose up to 31 completed days, ending no later than yesterday.')
    return a, b


def normalize_history(payload, start, end):
    if payload['tzoffset'] != 2:
        raise ValueError('Expected South African local time.')
    results, seen = [], set()
    for row in payload['days']:
        day = date.fromisoformat(row['datetime'])
        if not start <= day <= end or day in seen:
            raise ValueError('Unexpected or duplicate history date.')
        seen.add(day)
        rain = row.get('precip')
        if rain is None:
            continue
        if type(rain) not in (int,float) or not isfinite(rain) or rain < 0:
            raise ValueError('Invalid rainfall amount.')
        results.append({'date':day.isoformat(), 'rain':rain})
    return results


def archive_key(*fields):
    return sha256(json.dumps(fields,sort_keys=True,allow_nan=False,separators=(',',':')).encode()).hexdigest()


def rainfall(value):
    """Missing/invalid values never become rain-free days."""
    return value if type(value) in (int, float) and isfinite(value) and value >= 0 else None


def history_view(records, start, end):
    from datetime import timedelta
    count = (end-start).days+1
    if not 1 <= count <= 366:
        raise ValueError('Choose an ordered date range of up to 366 days.')
    by_date = {str(r['date']): rainfall(r.get('rain')) for r in records}
    rows = [dict(date=(start+timedelta(days=i)).isoformat(),
                 rain=by_date.get((start+timedelta(days=i)).isoformat()), lost=None, bcm=None)
            for i in range(count)]
    values = [r['rain'] for r in rows if r['rain'] is not None]
    return dict(rows=rows, coverage=dict(present=len(values), expected=count, missing=count-len(values),
                total=round(sum(values),3) if values else None, rain_days=sum(v>0 for v in values)))


def saved_seasonality(records, cutoff):
    """Strict five-year comparisons; current day is never a completed day."""
    from calendar import monthrange
    years = list(range(cutoff.year-5, cutoff.year))
    by_date = {str(r['date']): rainfall(r.get('rain')) for r in records}

    def period(year, month, through=None):
        count = min(through, monthrange(year,month)[1]) if through is not None else monthrange(year,month)[1]
        values = [by_date.get(date(year,month,d).isoformat()) for d in range(1,count+1)]
        present = sum(v is not None for v in values)
        total = round(sum(values),3) if count and present == count else None
        return total, present, count

    rows = []
    current = cutoff.year*12+cutoff.month-1
    for key in range(cutoff.year*12,current+5):
        year, month0 = divmod(key,12)
        month = month0+1
        future, mtd = key>current, key==current
        through = cutoff.day-1 if mtd else None
        past = [period(y,month,through) for y in years]
        full = [period(y,month) for y in years]
        baseline = round(sum(p[0] for p in past)/5,3) if all(p[0] is not None for p in past) else None
        full_average = round(sum(p[0] for p in full)/5,3) if all(p[0] is not None for p in full) else None
        actual, present, expected = period(year,month,through) if not future else (None,0,0)
        rows.append(dict(date=date(year,month,1).isoformat(),kind='Estimate' if future else 'MTD' if mtd else 'Actual',
            baseline=baseline,full_month_average=full_average,days=through,
            actual=actual,estimate=full_average if future else None,actual_present=present,actual_expected=expected,
            baseline_present=sum(p[1] for p in past),baseline_expected=sum(p[2] for p in past)))
    available = sorted(k for k,v in by_date.items() if v is not None)
    return dict(years=years,rows=rows,present=len(available),first_date=available[0] if available else None,
                last_date=available[-1] if available else None,source='visual_crossing')


def snapshot_view(records, today, days, saved_at, now):
    from datetime import timedelta
    end = today+timedelta(days=days-1)
    result = {}
    for row in records if isinstance(records,list) else []:
        try:
            day = date.fromisoformat(row['date'])
            rain = rainfall(row.get('rain'))
            hourly = row.get('hourly')
            if rain is None or not isinstance(hourly,list) or len(hourly)!=24 or any(rainfall(v) is None for v in hourly):
                continue
            chance = row.get('chance')
            if chance is not None and (rainfall(chance) is None or chance>100):
                chance = None
            if today <= day <= end:
                result[day.isoformat()] = dict(date=day.isoformat(),rain=rain,chance=chance,hourly=hourly,
                    plan=None,lost=None,work=None,bcm=None)
        except (ValueError,TypeError,KeyError):
            continue
    return dict(rows=[result[k] for k in sorted(result)],missing=days-len(result),
                stale=saved_at is None or now-saved_at > timedelta(hours=8))


def snapshot_display(site, saved_at, first, last, records):
    from datetime import timedelta
    # A nullable display string avoids Frappe Float columns coercing missing totals to zero.
    total = None
    try:
        start, end = date.fromisoformat(str(first)), date.fromisoformat(str(last))
        expected = [(start+timedelta(days=i)).isoformat() for i in range((end-start).days+1)]
        if isinstance(records,list) and expected and [r['date'] for r in records] == expected:
            values = [rainfall(r.get('rain')) for r in records]
            if all(v is not None for v in values):
                total = format(round(sum(values),3),'g')
    except (ValueError,TypeError,KeyError):
        pass
    return dict(display_title=f'{site} · {str(saved_at)[:19]}',
                forecast_date_range=f'{first} – {last}',total_forecast_rainfall=total)
