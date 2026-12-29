"""
Reading a sentence without a model of language: small, exact tools.

`Text` is a sentence that gets used up. Every reader takes the words it
understood out of it, so what is left at the end is exactly what nobody
understood. A question answers and says which words it didn't use; a command
stops, because acting on half a sentence is how the wrong bills get posted.

Amounts and dates are read the way people here write them: "50k", "1.5 lakh",
"Rs 2,00,000", "last 30 days", "12 march", "next friday".
"""
import datetime
import decimal
import re

from data.query import preset_range

USED = '|'

# Words that carry no instruction by themselves: leaving them unused is not a misunderstanding.
STOP = set(
    'the a an of in on for from by to is are was were be been and or with our your all any every each me us i we you it its '
    'show list give get find see tell display how many much what whats which who when where there do does did have has had than '
    'that this these those them they please can could would will should want need like just now also only still currently '
    'right so far at as into about records record ones one please ok hey hi clicker command total sum count number value worth '
    'amount amounts whose have yet everything details detail info information up out status s '
    "what's who's where's how's when's i'm it's there's that's".split()
)

SCALE = {
    'k': 1_000, 'thousand': 1_000, 'hazar': 1_000, 'lakh': 100_000, 'lac': 100_000, 'crore': 10_000_000, 'cr': 10_000_000,
    'm': 1_000_000, 'mn': 1_000_000, 'million': 1_000_000,
}
AMOUNT = r'(?:rs\.?\s*|pkr\s*|₨\s*)?(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|hazar|lakhs?|lacs?|crores?|cr|mn|m|million)?\b(?:\s*/-)?(?:\s*(?:rupees|rs|pkr))?'

MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december']
WEEKDAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
_MONTH = '(' + '|'.join(f'{m}|{m[:3]}' for m in MONTHS) + '|sept)'
_ORDINAL = r'(\d{1,2})(?:st|nd|rd|th)?'
DATE = (
    r'(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}'
    rf'|\d{{1,2}}(?:st|nd|rd|th)?(?:\s+of)?\s+(?:{_MONTH[1:-1]})\b(?:,?\s+\d{{4}})?'
    rf'|(?:{_MONTH[1:-1]})\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?:,?\s+\d{{4}})?'
    rf'|today|tomorrow|yesterday|in\s+\d+\s+days?|(?:next|this)\s+(?:{"|".join(WEEKDAYS)}))'
)


def tidy(text):
    """One spelling of quotes and spaces; the person's own words and capitals untouched."""
    text = text.replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"').replace('–', '-').replace(USED, ' ')
    return re.sub(r'\s+', ' ', text).strip()


class Text:
    """A sentence whose understood words are crossed out, keeping every position and the original capitals."""

    def __init__(self, text):
        self.original = tidy(text)
        self.left = self.original

    def find(self, pattern):
        return re.search(pattern, self.left, re.IGNORECASE)

    def cross_out(self, start, end):
        self.left = self.left[:start] + USED * (end - start) + self.left[end:]

    def take(self, pattern, group=0):
        """The first match among the words still unused, crossed out; or None."""
        match = self.find(pattern)
        if match:
            self.cross_out(*match.span(group))
        return match

    def take_phrase(self, phrase):
        """A whole word or phrase, whatever its capitals; hyphens and spaces are the same."""
        return self.take(whole(phrase))

    def has(self, phrase):
        return self.find(whole(phrase)) is not None

    def leftover(self):
        """The runs of words nobody used and that mean something: ["Makrn", "cotton yarn"]."""
        runs = []
        for run in re.split(r'[|,;:?!()"]+', self.left):
            words = [w.strip(".'-") for w in run.split()]
            while words and words[0].lower() in STOP | {''}:
                words.pop(0)
            while words and words[-1].lower() in STOP | {''}:
                words.pop()
            if words:
                runs.append(' '.join(words))
        return runs


def whole(phrase):
    """A regex for a phrase as whole words."""
    parts = [re.escape(part) for part in re.split(r'[\s\-]+', phrase.strip()) if part]
    return r"(?<![\w'])" + r'[\s\-]+'.join(parts) + r'(?![\w])'


def number(match_number, scale):
    value = decimal.Decimal(match_number.replace(',', ''))
    if scale:
        scale = scale.lower()
        value *= SCALE.get(scale) or SCALE[scale.rstrip('s')]
    return value


def plain(value):
    """A Decimal as the digits a filter or a field takes: 50000, never 5E+4."""
    text = f'{value:f}'
    return text.rstrip('0').rstrip('.') if '.' in text else text


def read_amount(text):
    """The amount a whole piece of text is, or None: "1.5 lakh" → 150000."""
    match = re.fullmatch(AMOUNT, text.strip(), re.IGNORECASE)
    return number(match.group(1), match.group(2)) if match else None


def _month_number(name):
    return next(i for i, m in enumerate(MONTHS, start=1) if m.startswith(name.lower()[:3]))


def _this_year(year, month, day, today):
    """A date said without its year is this year's, unless next year's is just around the corner ("due 5 January", in December)."""
    when = datetime.date(int(year or today.year), month, day)
    return when if year or (today - when).days < 300 else datetime.date(today.year + 1, month, day)


def read_date(text, today):
    """The date a whole piece of text is, or None. Day first, as Pakistan writes it."""
    text = text.strip().lower()
    simple = {'today': 0, 'tomorrow': 1, 'yesterday': -1}
    if text in simple:
        return today + datetime.timedelta(days=simple[text])
    match = re.fullmatch(r'in\s+(\d+)\s+days?', text)
    if match:
        return today + datetime.timedelta(days=min(int(match.group(1)), 36500))
    match = re.fullmatch(rf'(?:next|this)\s+({"|".join(WEEKDAYS)})', text)
    if match:
        ahead = (WEEKDAYS.index(match.group(1)) - today.weekday()) % 7 or 7
        return today + datetime.timedelta(days=ahead)
    try:
        match = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', text)
        if match:
            return datetime.date(*map(int, match.groups()))
        match = re.fullmatch(r'(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})', text)
        if match:
            day, month, year = map(int, match.groups())
            return datetime.date(year + 2000 if year < 100 else year, month, day)
        match = re.fullmatch(rf'{_ORDINAL}(?:\s+of)?\s+{_MONTH}(?:,?\s+(\d{{4}}))?', text)
        if match:
            return _this_year(match.group(3), _month_number(match.group(2)), int(match.group(1)), today)
        match = re.fullmatch(rf'{_MONTH}\s+{_ORDINAL}(?:,?\s+(\d{{4}}))?', text)
        if match:
            return _this_year(match.group(3), _month_number(match.group(1)), int(match.group(2)), today)
    except ValueError:
        return None
    return None


def _month_range(year, month):
    start = datetime.date(year, month, 1)
    following = datetime.date(year + (month == 12), month % 12 + 1, 1)
    return start, following - datetime.timedelta(days=1)


def say_date(day):
    return f'{day.day} {day.strftime("%b %Y")}'


def take_period(text, today):
    """
    A stretch of time out of a sentence: (operator and value for the list grammar, how to say it), or None.
    Presets stay presets, so the list's own filter chip reads "This month".
    """
    for phrase in ('today', 'yesterday', 'this month', 'last month', 'this year'):
        if text.take_phrase(phrase):
            return f'preset:{phrase.replace(" ", "_")}', phrase
    day = datetime.timedelta(days=1)
    monday = today - day * today.weekday()
    ranges = {
        'tomorrow': (today + day, today + day),
        'this week': (monday, monday + 6 * day),
        'last week': (monday - 7 * day, monday - day),
        'next week': (monday + 7 * day, monday + 13 * day),
        'next month': _month_range(today.year + (today.month == 12), today.month % 12 + 1),
        'last year': (datetime.date(today.year - 1, 1, 1), datetime.date(today.year - 1, 12, 31)),
    }
    for phrase, (start, end) in ranges.items():
        if text.take_phrase(phrase):
            return f'between:{start},{end}', phrase
    match = text.take(r'\b(?:older than|more than|over)\s+(\d{1,4})\s+days?(?:\s+(?:ago|old))?\b')
    if match:
        return f'older_than:{match.group(1)}', f'more than {match.group(1)} days ago'
    match = text.take(r'\b(?:in |within |over )?(?:the )?(last|past|next|coming)\s+(\d{1,3})\s+(day|week|month)s?\b')
    if match:
        count = int(match.group(2)) * {'day': 1, 'week': 7, 'month': 30}[match.group(3).lower()]
        said = f'{match.group(1).lower()} {match.group(2)} {match.group(3).lower()}{"" if match.group(2) == "1" else "s"}'
        if match.group(1).lower() in ('last', 'past'):
            return f'between:{today - count * day},{today}', said
        return f'between:{today},{today + count * day}', said
    match = text.take(rf'\bbetween\s+({DATE})\s+and\s+({DATE})')
    if match:
        dates = re.match(rf'between\s+({DATE})\s+and\s+({DATE})$', match.group(0), re.IGNORECASE)
        both = re.split(r'\s+and\s+', re.sub(r'(?i)^between\s+', '', dates.group(0)), maxsplit=1, flags=re.IGNORECASE)
        start, end = (read_date(part, today) for part in both)
        if start and end and start <= end:
            return f'between:{start},{end}', f'{say_date(start)} to {say_date(end)}'
    match = text.take(rf'\b(since|after|before|until|by|on)\s+(?={DATE})')
    if match:
        value = text.take(DATE)
        when = read_date(value.group(0), today) if value else None
        if when:
            word = match.group(1).lower()
            op = {'since': f'between:{when},9999-12-31', 'after': f'after:{when}', 'before': f'before:{when}',
                  'until': f'before:{when + day}', 'by': f'before:{when + day}', 'on': f'on:{when}'}[word]
            return op, f'{word} {say_date(when)}'
    match = text.take(rf'\b(?:in|for|during)\s+{_MONTH}\b(?:\s+(\d{{4}}))?')
    if match:
        month = _month_number(match.group(1))
        year = int(match.group(2)) if match.group(2) else today.year - (month > today.month)
        start, end = _month_range(year, month)
        return f'between:{start},{end}', start.strftime('%B %Y')
    return None


def previous_period(op, today):
    """The period before this one, as a filter value and a name ("last month"), for "how does that compare?"."""
    kind, _, value = op.partition(':')
    if kind == 'preset':
        start, end = preset_range(value, today)
    elif kind == 'between' and not value.endswith('9999-12-31'):
        start, end = (datetime.date.fromisoformat(v) for v in value.split(','))
    else:
        return None
    if start.day == 1 and (end + datetime.timedelta(days=1)).day == 1:
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        index = start.year * 12 + start.month - 1 - months
        before = datetime.date(index // 12, index % 12 + 1, 1)
        if start <= today <= end and months == 1:
            # A month still running is compared with the same days of the month before, not all of it.
            last = min(today.day, _month_range(before.year, before.month)[1].day)
            return f'between:{before},{before.replace(day=last)}', f'the same days of {before.strftime("%B")}'
        return f'between:{before},{start - datetime.timedelta(days=1)}', 'the period before'
    length = (end - start).days + 1
    return f'between:{start - datetime.timedelta(days=length)},{start - datetime.timedelta(days=1)}', 'the period before'
