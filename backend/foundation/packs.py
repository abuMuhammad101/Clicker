"""
Packs: a way of working that a business picks once, when it sets Clicker up.

A pack is the generic name for what the demo sprint called a journey. It
says which apps a company runs, which roles exist and which model its home
page points at first. A pack is named after how the work runs ("Jobs and
projects"), never after one industry, so a clearing agency, a repair
workshop and a contractor can all run the same pack.

Which pack runs is decided in this order:

1. `CLICKER_JOURNEY` in the environment (the rehearsed demo machines, set
   per database). It can't be changed from the app.
2. The company's own choice, stored in `Workspace` (one row: one company,
   one database).
3. Nothing chosen yet: every app is exposed (tests and plain development),
   and a person who may set the company up is shown the setup page.
"""
import time

from django.conf import settings
from django.db import DatabaseError

# The order is the order the setup page shows them in.
PACKS = {
    'jobs': {
        'label': 'Jobs and projects',
        'promise': 'Work that moves through stages, then gets billed with every cost on it.',
        'fits': ['Clearing and forwarding', 'Repair workshops', 'Contractors', 'Print and event agencies'],
        'journey': 'clearance',
        'home': 'clearance.job',
        'icon': 'briefcase',
        'available': True,
        # What the company calls one piece of work: renames the home model everywhere.
        'nouns': [['job', 'jobs'], ['project', 'projects'], ['work order', 'work orders'], ['case', 'cases']],
        # The sidebar group the pack's own models sit in.
        'group': 'Operations',
        # Parts a company can switch off: the model and the question that decides it.
        'optional': {'clearance.container': 'Do you track shipping containers and their free days?'},
        # Words that make a pack born in a clearing agency read right for any business.
        'neutral': {
            'fields': {'goods': 'Description', 'assigned_to': 'Assigned to'},
            'icon': 'briefcase',
        },
        # Role names for a company that says no to the pack's industry part: the
        # roles keep their keys (grants, rules), only the name a person reads changes.
        'neutral_roles': {
            'when_off': 'clearance.container',
            'names': {'Documentation': 'Office', 'Field agent': 'Field staff'},
        },
        # The rest of the pack's language for a company that isn't clearing shipments:
        # step names (the company can still rename any), actions, sentences, and the
        # names of costs. Keys never change; only what a person reads.
        'neutral_words': {
            'when_off': 'clearance.container',
            'states': {
                'booked': 'Received', 'gd_filed': 'Planned', 'assessed': 'Quoted', 'duty_paid': 'Approved',
                'examined': 'In progress', 'released': 'Completed', 'gate_out': 'Delivered',
            },
            'phrases': {
                'clearance.job': {
                    'File GD': 'Plan',
                    'file the GD for {this}': 'plan {this}',
                    'Record assessment': 'Send quote',
                    'record the assessment on {this}': 'send the quote for {this}',
                    'Duty paid': 'Approved',
                    'record the duty as paid on {this}': 'record {this} as approved',
                    'Examined': 'Start work',
                    'record the examination on {this}': 'start work on {this}',
                    'Release': 'Complete',
                    'If this is a green-channel job, it can be released straight after duty is paid, without an examination.':
                        'A job that needs no work step can be completed straight after it is approved.',
                    'Gate out': 'Deliver',
                    'Drafts this job’s invoice from the service fee and the approved disbursements.':
                        'Drafts this job’s invoice from the service fee and the approved costs.',
                    'Disbursements': 'Costs',
                    'Paid out, open jobs': 'Costs paid, open jobs',
                },
            },
            'models': {'clearance.disbursement': {'singular': 'cost', 'plural': 'costs'}},
            'choices': {
                'clearance.disbursement': {
                    'kind': {
                        'customs_duty': 'Government fees', 'port_charges': 'Site charges',
                        'shipping_line_do': 'Third-party fees', 'terminal_handling': 'Handling',
                        'examination_labour': 'Labour', 'demurrage': 'Late fees',
                    },
                },
            },
        },
        # Each noun's document-number prefix: PRJ-2026-0001 for a project.
        'prefixes': {'job': 'JOB', 'project': 'PRJ', 'work order': 'WO', 'case': 'CASE'},
    },
    'recurring': {
        'label': 'Recurring billing and collections',
        'promise': 'Bill everyone every cycle, take payments, and chase what is overdue.',
        'fits': ['Schools and academies', 'Housing societies', 'Gyms and clubs', 'Internet and cable'],
        'journey': 'water',
        'home': 'water.connection',
        'icon': 'repeat',
        'available': True,
        'nouns': [['account', 'accounts'], ['member', 'members'], ['student', 'students'], ['subscriber', 'subscribers'], ['connection', 'connections']],
        'group': 'Accounts',
        'optional': {'water.recoverycase': 'Do you chase overdue accounts through recovery cases?'},
    },
    'trading': {
        'label': 'Trading and distribution',
        'promise': 'Take orders, deliver them, and collect from every shop on time.',
        'fits': ['Wholesalers', 'Distributors', 'FMCG dealers', 'Building materials'],
        'journey': None,
        'home': None,
        'icon': 'package',
        'available': False,
    },
    'spend': {
        'label': 'Purchases and expenses',
        'promise': 'Ask, approve, buy and pay, with nobody approving their own spend.',
        'fits': ['Any company with a team', 'Factories', 'NGOs', 'Multi-branch shops'],
        'journey': None,
        'home': None,
        'icon': 'receipt',
        'available': False,
    },
}

# How long a process trusts its cached answer to "which pack runs here?". A pack
# is chosen once, so this only matters in the minute after setup, and only for
# the other workers of a multi-process server (the one that saved it is cleared).
_TTL_SECONDS = 30
_cache = {'at': 0.0, 'value': None, 'words': {}, 'loaded': False}


def pack_for_journey(journey):
    return next((key for key, pack in PACKS.items() if pack['journey'] == journey), None)


def forget():
    """Drop the cached choice; the next question reads the database again."""
    _cache.update(at=0.0, value=None, words={}, loaded=False)


def _load():
    now = time.monotonic()
    if _cache['loaded'] and now - _cache['at'] < _TTL_SECONDS:
        return
    from .models import Workspace

    try:
        row = Workspace.objects.filter(pk=Workspace.SINGLETON).values_list('pack', 'words').first()
    except DatabaseError:
        # Before the first migrate (and while the post-migrate seed runs on a fresh
        # database) there is no table: nothing has been chosen.
        _cache.update(value=None, words={}, loaded=False)
        return
    pack, words = row or (None, {})
    _cache.update(at=now, value=pack or None, words=words or {}, loaded=True)


def chosen_pack():
    """The pack the company chose (stored), or None. Never raises: no table yet means none."""
    _load()
    return _cache['value']


def chosen_words():
    """The company's own words and switched-off parts (see foundation.words); {} when none."""
    if settings.CLICKER_JOURNEY:
        return {}
    _load()
    return _cache['words']


def running_journey():
    """The journey key whose apps and roles this deployment runs, or '' for everything."""
    if settings.CLICKER_JOURNEY:
        return settings.CLICKER_JOURNEY
    pack = chosen_pack()
    return (PACKS.get(pack) or {}).get('journey') or ''


def running_pack():
    """The pack key running here, from the environment or the company's choice, or None."""
    if settings.CLICKER_JOURNEY:
        return pack_for_journey(settings.CLICKER_JOURNEY)
    return chosen_pack()


def fixed_by_server():
    """True when the environment decides the pack, so the app can't choose or change it."""
    return bool(settings.CLICKER_JOURNEY)
