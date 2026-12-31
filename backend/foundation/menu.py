"""
The menu's sections, in the order work moves: who and what you deal with, the
work itself, what you're owed and paid, and the things set up once.

Each model says where it sits (`Schema.menu = (section, position)`), so the
sidebar needs no knowledge of any module. A model that says nothing keeps a
section of its own, named after its app, just above Setup: installing a
module still makes it appear.
"""
from django.apps import apps

from . import words

# (key, heading). A heading of None is filled in by `_heading`.
SECTIONS = [
    ('contacts', 'Contacts'),
    ('products', 'Products & stock'),
    ('jobs', None),
    ('recurring', 'Subscriptions'),
    ('spaces', 'Spaces'),
    ('sales', 'Sales'),
    ('money', 'Money'),
    ('accounting', 'Accounting'),
    ('setup', 'Setup'),
]
LAST = 'setup'


def place(model):
    """`(section, position)` for a model: what it declares, else its app's own section."""
    declared = getattr(getattr(model, 'Schema', None), 'menu', None)
    return declared or (model._meta.app_label, 0)


def _heading(key):
    # Work that moves through stages is headed by the company's own word for it.
    name = words.plural(apps.get_model('clearance.job')) if key == 'jobs' else key
    return name[:1].upper() + name[1:]


def build_menu(registry, places):
    """
    `registry` (build_registry's apps) regrouped as menu sections:
    [{key, label, models: [{app_label, model}]}], only with what is listed there.
    `places` maps (app_label, model) to `(section, position)`.
    """
    found = {}
    for app in registry:
        for entry in app['models']:
            if not entry['nav']:
                continue
            key = (app['app_label'], entry['model'])
            section, position = places[key]
            found.setdefault(section, []).append((position, entry['label'].lower(), key, app['label']))

    headings = dict(SECTIONS)
    known = [key for key, _ in SECTIONS if key != LAST]
    order = known + [key for key in found if key not in headings] + [LAST]

    menu = []
    for section in order:
        items = sorted(found.get(section, []))
        if not items:
            continue
        label = headings[section] or _heading(section) if section in headings else items[0][3]
        menu.append({
            'key': section,
            'label': label,
            'models': [{'app_label': app_label, 'model': model} for _, _, (app_label, model), _ in items],
        })
    return menu
