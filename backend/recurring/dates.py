"""Billing periods, counted from the first one so a 31st never drifts to the 28th."""
import calendar
import datetime

MONTHS = {'monthly': 1, 'quarterly': 3, 'yearly': 12}


def period_start(first, frequency, index):
    """The first day of period `index` (0 is `first` itself)."""
    if frequency == 'weekly':
        return first + datetime.timedelta(weeks=index)
    month = first.month - 1 + MONTHS[frequency] * index
    year, month = first.year + month // 12, month % 12 + 1
    return datetime.date(year, month, min(first.day, calendar.monthrange(year, month)[1]))
