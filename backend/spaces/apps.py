from django.apps import AppConfig


class SpacesConfig(AppConfig):
    """Room that customers take up, for any business: bays, rooms, lockers, desks."""

    default_auto_field = 'django.db.models.BigAutoField'
    name = 'spaces'
    verbose_name = 'Spaces'
