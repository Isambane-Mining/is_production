"""Pure scheduling rules, shared by validation, automatic and manual runs."""
import hashlib
import json
import re
from datetime import date, datetime, time, timedelta

LIVE_DELIVERY_SITES = frozenset({'www.isambane.co.za', 'isambane.co.za'})
WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
DEFAULTS = {
    'summary_type': 'Average Per Machine',
    'machine_scope': 'Include Swing/Spare',
    'asset_ownership': 'All Assets',
    'au_target_filter': 'Industry Formula',
    'presentation_type': 'All',
}

RECIPIENT_FIELDS = ('user', 'user_full_name', 'user_email', 'enabled', 'hod_sites', 'notes')


TYPES = ('All', 'Production', 'Engineering', 'Production and Engineering', 'Safety')


def presentation_type(doc):
    value = doc.get('presentation_type') or 'All'
    if value not in TYPES:
        raise ValueError('Select a supported HOD presentation type.')
    return value


def previous_sunday(today: date) -> date:
    return today - timedelta(days=today.weekday() + 1)


def send_time(value) -> time:
    if isinstance(value, timedelta):
        total = int(value.total_seconds())
        if not 0 <= total < 86400:
            raise ValueError('Send time must be within one day.')
        result = time(total // 3600, total % 3600 // 60, total % 60)
    elif isinstance(value, time):
        result = value
    else:
        result = time.fromisoformat(str(value or '06:00:00'))
    if result.second or result.microsecond:
        raise ValueError('Use a whole minute for send time.')
    return result


def delivery_allowed_on_site(site):
    return site in LIVE_DELIVERY_SITES


def is_monday_schedule(doc):
    try:
        return (doc.get('name') == 'Daily HOD' and doc.get('frequency') == 'Weekly'
                and doc.get('weekday') == 'Monday' and bool(doc.get('send_time'))
                and send_time(doc.get('send_time')) == time(6))
    except (TypeError, ValueError):
        return False


def migrate_weekly_enabled(doc, previous_switch, site):
    return (delivery_allowed_on_site(site) and bool(int(previous_switch or 0))
            and bool(int(doc.get('enabled') or 0))
            and doc.get('delivery_site') == site and is_monday_schedule(doc))


def due_slot(doc, now: datetime):
    if not int(doc.get('enabled') or 0):
        return None
    frequency = doc.get('frequency') or 'Daily'
    if frequency not in ('Daily', 'Weekly'):
        raise ValueError('Frequency must be Daily or Weekly.')
    if frequency == 'Weekly':
        weekday = doc.get('weekday')
        if weekday not in WEEKDAYS:
            raise ValueError('Select a valid weekday.')
        if WEEKDAYS[now.weekday()] != weekday:
            return None
    scheduled = datetime.combine(now.date(), send_time(doc.get('send_time')))
    if not 0 <= (now - scheduled).total_seconds() < 900:
        return None
    return scheduled.strftime('%Y-%m-%dT%H:%M')


def sites(doc):
    rows = doc.get('sites') or []
    values = [str(row.get('location') or '').strip() for row in rows]
    if not values or any(not value for value in values):
        raise ValueError('Select at least one site.')
    values = list(dict.fromkeys(values))
    return values


def selected_sites(row, available=None):
    """Never infer an opt-in from the legacy checkbox or from an empty row."""
    try:
        values = json.loads(row.get('hod_sites') or '[]')
    except (TypeError, ValueError):
        values = None
    if (not isinstance(values, list) or not values or
            any(not isinstance(value, str) or not value.strip() for value in values)):
        raise ValueError(f"Choose valid Sites for {row.get('user') or 'each recipient'}.")
    selection = tuple(dict.fromkeys(values))
    if len(selection) > 30:
        raise ValueError('A presentation supports up to 30 sites per recipient.')
    if available is None:
        return selection
    if not set(selection).issubset(available):
        raise ValueError('Recipient sites changed. Save the HOD schedule again before sending.')
    return tuple(site for site in available if site in selection)


def recipient_locations(rows):
    """Build the schedule index from explicit recipient selections only."""
    return list(dict.fromkeys(site for row in rows for site in selected_sites(row)))


def recipient_values(doc):
    return [{key: row.get(key) for key in RECIPIENT_FIELDS} for row in doc.get('recipients') or []]


def assignments_complete(doc):
    rows = doc.get('recipients') or []
    if not doc.get('run_as') or not rows or any(not row.get('user') for row in rows):
        return False
    try:
        return bool(recipient_locations(rows))
    except ValueError:
        return False


def delivery_groups(doc, user_lookup, *, sending=False):
    """Return one address list per identical, explicit site selection."""
    available = sites(doc)
    groups, seen = {}, {}
    for row in doc.get('recipients') or []:
        if sending and not int(row.get('enabled', 1)):
            continue
        user = str(row.get('user') or '').strip()
        account = user_lookup(user) if user else None
        if not account:
            raise ValueError('Select an existing User for every recipient.')
        if sending and not int(account.get('enabled') or 0):
            continue
        value = str(account.get('email') or '').strip()
        if not re.fullmatch(r'[^\s<>@,;]+@[^\s<>@,;]+\.[^\s<>@,;]+', value):
            raise ValueError('Every recipient must have a valid email address.')
        chosen = selected_sites(row, available)
        key = value.casefold()
        if key in seen:
            if seen[key] != chosen:
                raise ValueError('The same email has conflicting site selections.')
            continue
        seen[key] = chosen
        groups.setdefault(chosen, []).append(value)
    if not groups:
        raise ValueError('Add at least one eligible recipient with selected sites.')
    return groups


def recipients(doc, user_lookup, *, sending=False):
    groups = delivery_groups(doc, user_lookup, sending=sending)
    return [address for group in groups.values() for address in group]


def report_filters(doc, today):
    presentation_type(doc)
    return {'site': sites(doc), 'end_date': str(previous_sunday(today)),
            **{key: doc.get(key) or default for key, default in DEFAULTS.items()}}


def delivery_key(name, slot):
    return hashlib.sha256(f'{name}\0{slot}'.encode()).hexdigest()[:40]
