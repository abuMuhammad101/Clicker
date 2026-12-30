"""
The company's own words, and the parts it switched off.

A pack is generic; what makes it feel like this company's software is that it
speaks their language. `Workspace.words` holds, as data:

    {
      "models": {"clearance.job": {"singular": "project", "plural": "projects"}},
      "apps":   {"clearance": "Operations"},
      "states": {"clearance.job": {"booked": "Received"}},
      "off":    ["clearance.container"],
      "fields": {"clearance.job": {"goods": "Description"}},
      "hidden":   {"water.connection": ["meter_number"]},
      "defaults": {"water.connection": {"district": "central"}},
      "look":   {"clearance.job": {"icon": "briefcase", "prefix": "PRJ"}}
    }

`fields` and `look` come from the pack itself (its neutral words, so a pack
born from one industry reads right for any business that picks it); the rest
from the company's answers.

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
    """The company's own name for a step, else the pack's neutral one (when it applies), else `default`."""
    key = _model_key(model)
    found = chosen_words()
    return (
        ((found.get('states') or {}).get(key) or {}).get(value)
        or ((found.get('base_states') or {}).get(key) or {}).get(value)
        or default
    )


def is_off(model):
    return _model_key(model) in (chosen_words().get('off') or ())


def hidden_fields(model):
    """Fields this company doesn't use at all: not readable, not writable, not anywhere."""
    hidden = set((chosen_words().get('hidden') or {}).get(_model_key(model)) or ())
    # `Schema.field_requires`: a field about a part of Clicker this company doesn't run.
    needs = getattr(getattr(model, 'Schema', None), 'field_requires', None)
    if needs:
        from django.apps import apps

        from schema.engine import is_exposed

        hidden |= {name for name, label in needs.items() if not is_exposed(apps.get_model(label))}
    return hidden


def hidden_defaults(model):
    """What the server puts in a hidden field the database still needs, on a new record."""
    return dict((chosen_words().get('defaults') or {}).get(_model_key(model)) or {})


def _swap(match, new):
    old = match.group(0)
    return new[:1].upper() + new[1:] if old[:1].isupper() else new


def reword(model, text):
    """'Close job' → 'Close project' once the company calls a job a project. Whole words only."""
    if not text:
        return text
    text = str(text)
    phrases = (chosen_words().get('phrases') or {}).get(_model_key(model)) or {}
    text = phrases.get(text, text)
    names = _names(model)
    if not names:
        return text
    for old, new in ((model._meta.verbose_name_plural, names.get('plural')), (model._meta.verbose_name, names.get('singular'))):
        if new and str(old).lower() != new.lower():
            text = re.sub(rf'\b{re.escape(str(old))}\b', lambda m, n=new: _swap(m, n), text, flags=re.IGNORECASE)
    return text


def choice_label(model, field, value, default):
    """A choice in this company's words ('Customs duty' → 'Government fees'), else `default`."""
    return (((chosen_words().get('choices') or {}).get(_model_key(model)) or {}).get(field) or {}).get(value) or default


def role_name(role):
    """A role as this company calls it ('Field agent' → 'Field staff'). The role's key never changes."""
    return (chosen_words().get('roles') or {}).get(role) or role


def field_label(model, name, default):
    """
    A field's label in this company's words ('Goods' → 'Description'). A link to a
    renamed model reads in its new name ('Job' → 'Project'). Else `default`.
    """
    own = ((chosen_words().get('fields') or {}).get(_model_key(model)) or {}).get(name)
    if own:
        return own
    try:
        target = model._meta.get_field(name).related_model
    except Exception:
        target = None
    return reword(target, default) if target is not None and hasattr(target, '_meta') else default


def _look(model):
    look = chosen_words().get('look')
    return (look.get(_model_key(model)) or {}) if look else {}


def icon(model, default):
    return _look(model).get('icon') or default


def prefix(model, default):
    """The document-number prefix: the company's own word ('PRJ' for projects), else the module's."""
    return _look(model).get('prefix') or default
