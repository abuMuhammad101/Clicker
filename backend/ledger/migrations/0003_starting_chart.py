"""The starting chart of accounts: the ones automatic entries use. Theirs to rename and add to."""
from django.db import migrations

from ledger.chart import SYSTEM


def seed(apps, schema_editor):
    Account = apps.get_model('ledger', 'Account')
    for key, (code, name, kind) in SYSTEM.items():
        Account.objects.using(schema_editor.connection.alias).get_or_create(
            system_key=key, defaults={'code': code, 'name': name, 'kind': kind}
        )


class Migration(migrations.Migration):
    dependencies = [('ledger', '0002_lock_the_books')]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
