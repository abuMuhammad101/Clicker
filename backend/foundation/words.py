"""
The company's own words, and the parts it switched off.

A pack is generic; what makes it feel like this company's software is that it
speaks their language. `Workspace.words` holds, as data:

    {
      "models": {"clearance.job": {"singular": "project", "plural": "projects"}},
      "apps":   {"clearance": "Operations"},
      "states": {"clearance.job": {"booked": "Received"}},
      "off":    ["clearance.container"]
    }

Every name a person reads goes through here (the registry, the schema, workflow
sentences, refusals), so renaming is one write and no screen changes. A label
written with the old word in it ("Close job") is reworded too. Switched-off
models are not exposed at all, like another pack's.
"""
import re

from .packs import chosen_words


def _model_key(model):
    return f'{model._meta.app_label}.{model._meta.model_name}'


def _names(model):
    return (chosen_words().get('models') or {}).get(_model_key(model)) or {}


def singular(model):
    return _names(model).get('singular') or str(model._meta.verbose_name)


def plural(model):
    return _names(model).get('plural') or str(model._meta.verbose_name_plural)


def app_name(app_config):
    return (chosen_words().get('apps') or {}).get(app_config.label) or str(app_config.verbose_name)


def state_name(model, value, default):
    return ((chosen_words().get('states') or {}).get(_model_key(model)) or {}).get(value) or default


def is_off(model):
    return _model_key(model) in (chosen_words().get('off') or ())


def _swap(match, new):
    old = match.group(0)
    return new[:1].upper() + new[1:] if old[:1].isupper() else new


def reword(model, text):
    """'Close job' → 'Close project' once the company calls a job a project. Whole words only."""
    names = _names(model)
    if not names or not text:
        return text
    text = str(text)
    for old, new in ((model._meta.verbose_name_plural, names.get('plural')), (model._meta.verbose_name, names.get('singular'))):
        if new and str(old).lower() != new.lower():
            text = re.sub(rf'\b{re.escape(str(old))}\b', lambda m, n=new: _swap(m, n), text, flags=re.IGNORECASE)
    return text
