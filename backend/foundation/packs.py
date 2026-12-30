"""
Packs: a way of working that a business picks once, when it sets Clicker up.

A pack runs one or more journeys (the apps and roles in `settings`). It
says which apps a company runs, which roles exist and which model its home
page points at first. A pack is named after how the work runs ("Jobs and
projects"), never after one industry, so a clearing agency, a repair
workshop and a contractor can all run the same pack.

Clicker serves any business: every pack sits on the same shared core
(contacts, products, invoices, payments), a company whose work fits no
industry pack runs the core alone ("general"), and a company with two ways
of working adds the second pack to the first.

Which pack runs is decided in this order:

1. `CLICKER_JOURNEY` in the environment (a host that fixes
   it, set per database). It can't be changed from the app.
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
        # What its owner is walked through (see foundation.guide); each model says its own part.
        'guide': ['core.branch', 'core.staff', 'core.contact', 'clearance.job', 'billing.bill'],
        'icon': 'briefcase',
        'available': True,
        # What the company calls one piece of work: renames the home model everywhere.
        'nouns': [['job', 'jobs'], ['project', 'projects'], ['work order', 'work orders'], ['case', 'cases']],
        # The sidebar group the pack's own models sit in.
        'group': 'Operations',
        # Parts a company can switch off: the model and the question that decides it.
        'optional': {'clearance.container': 'Do you track shipping containers and their free days?'},
        # Added beside another pack, it starts in plain words; the shipping part can be turned on later.
        'as_extra': {'noun': 'job', 'off': ['clearance.container']},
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
        'promise': 'Invoice everyone every cycle, take payments, and chase what is overdue.',
        'fits': ['Schools and academies', 'Housing societies', 'Gyms and clubs', 'Internet and cable'],
        'journey': 'water',
        'home': 'water.connection',
        'guide': ['core.branch', 'water.tariff', 'core.staff', 'core.contact', 'water.connection', 'billing.bill'],
        'icon': 'repeat',
        'available': True,
        'nouns': [['account', 'accounts'], ['member', 'members'], ['student', 'students'], ['subscriber', 'subscribers'], ['connection', 'connections']],
        'group': 'Accounts',
        'optional': {'water.recoverycase': 'Do you chase overdue accounts through overdue follow-ups?'},
        'as_extra': {'noun': 'account'},
        # The pack was born at a utility. Unless the company bills "connections", it
        # reads as ordinary recurring billing: utility-only fields are not there (the
        # server fills the ones the database needs), and the rest is in plain words.
        'neutral_words': {
            'unless_noun': 'connection',
            'hidden': {
                'water.connection': ['district', 'size_mm', 'billing_basis', 'meter_number'],
                'water.tariff': ['category', 'sewerage_percent'],
                'water.billingrun': ['district'],
            },
            'defaults': {
                'water.connection': {'district': 'central', 'size_mm': 15, 'billing_basis': 'average'},
                'water.tariff': {'category': 'commercial'},
            },
            'fields': {
                'water.connection': {'consumer': 'Customer', 'tariff': 'Plan', 'assessed_monthly_kgal': 'Quantity each month'},
                'water.tariff': {'rate_per_kgal': 'Price'},
                'water.recoverycase': {'consumer': 'Customer'},
            },
            'icons': {'water.connection': 'repeat'},
            'models': {
                'water.tariff': {'singular': 'plan', 'plural': 'plans'},
                'water.connectionbill': {'singular': 'billed item', 'plural': 'billed items'},
            },
            'choices': {'water.connection': {'status': {'disconnected': 'Stopped'}}},
            'other_states': {'water.recoverycase': {'disconnection_ordered': 'Suspension ordered'}},
            'phrases': {
                'water.connection': {
                    'What the invoice is based on. For an average connection it is the average; for a metered one, the last reading’s monthly use.':
                        'The plan’s price is multiplied by this on each invoice. Use 1 for a flat fee.',
                    'Assessed (thousand gallons a month)': 'Quantity each month, in all',
                },
                'water.billingrun': {
                    'One draft invoice for every active connection in scope. A month is billed once per connection.':
                        'One draft invoice for everyone active. Nobody is billed twice for the same month.',
                },
                'water.recoverycase': {
                    'Order disconnection': 'Suspend service',
                    'order disconnection on {this}': 'suspend service on {this}',
                    'A Manager orders this. Nothing is disconnected automatically.':
                        'A Manager decides this. Nothing is switched off automatically.',
                    'What the consumer owed the day the case was opened, kept for comparison.':
                        'What the customer owed the day the case was opened, kept for comparison.',
                    'Everything this consumer owes on posted invoices today': 'Everything this customer owes on posted invoices today',
                    'Days since the consumer’s oldest unpaid invoice fell due': 'Days since the customer’s oldest unpaid invoice fell due',
                },
                'core.contact': {
                    'Overdue follow-ups for this consumer that are not yet settled or written off':
                        'Overdue follow-ups for this customer that are not yet settled or written off',
                },
            },
        },
    },
    'general': {
        'label': 'Customers, products and invoices',
        'promise': 'The shared core on its own: who you sell to, what you sell, what they owe.',
        'fits': ['Shops', 'Consultants and freelancers', 'Any other business'],
        'journey': 'general',
        'home': 'core.contact',
        'guide': ['core.branch', 'catalog.product', 'core.staff', 'core.contact', 'billing.bill'],
        'icon': 'building-2',
        'available': True,
        # The lists the setup page draws: the core has no app of its own to read them from.
        'preview': ['core.contact', 'catalog.product', 'billing.bill', 'billing.payment'],
    },
    'trading': {
        'label': 'Shop, stock and sales',
        'promise': 'Know what every branch holds, sell it, and collect what you’re owed.',
        'fits': ['Shops and wholesalers', 'Food and dry goods', 'Distributors'],
        'journey': 'trading',
        'home': 'catalog.product',
        'guide': ['core.branch', 'catalog.product', 'stock.stockmove', 'core.staff', 'core.contact', 'billing.bill'],
        'icon': 'store',
        'available': True,
        'preview': ['core.branch', 'catalog.product', 'billing.bill', 'billing.payment', 'core.contact'],
        'as_extra': {},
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
_cache = {'at': 0.0, 'value': None, 'also': [], 'words': {}, 'loaded': False}


def pack_for_journey(journey):
    return next((key for key, pack in PACKS.items() if pack['journey'] == journey), None)


def forget():
    """Drop the cached choice; the next question reads the database again."""
    _cache.update(at=0.0, value=None, also=[], words={}, loaded=False)


def _load():
    now = time.monotonic()
    if _cache['loaded'] and now - _cache['at'] < _TTL_SECONDS:
        return
    from .models import Workspace

    try:
        row = Workspace.objects.filter(pk=Workspace.SINGLETON).values_list('pack', 'words', 'also').first()
    except DatabaseError:
        # Before the first migrate (and while the post-migrate seed runs on a fresh
        # database) there is no table: nothing has been chosen.
        _cache.update(value=None, also=[], words={}, loaded=False)
        return
    pack, words, also = row or (None, {}, [])
    _cache.update(at=now, value=pack or None, also=list(also or []), words=words or {}, loaded=True)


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


def added_packs():
    """The packs the company runs beside its first one; none where the environment fixes the pack."""
    if settings.CLICKER_JOURNEY:
        return []
    _load()
    return _cache['also']


def running_journeys():
    """
    The journey keys whose apps and roles this deployment runs, the company's
    first pack leading; empty means everything.
    """
    if settings.CLICKER_JOURNEY:
        return [settings.CLICKER_JOURNEY]
    keys = [chosen_pack(), *added_packs()]
    return [PACKS[key]['journey'] for key in keys if key in PACKS and PACKS[key]['journey']]


def running_pack():
    """The pack key running here, from the environment or the company's choice, or None."""
    if settings.CLICKER_JOURNEY:
        return pack_for_journey(settings.CLICKER_JOURNEY)
    return chosen_pack()


def fixed_by_server():
    """True when the environment decides the pack, so the app can't choose or change it."""
    return bool(settings.CLICKER_JOURNEY)
