"""
What posted documents and cost lines already in the database should have been
carrying: who posted them (from the trail), who each posted bill was addressed
to, and what a cost line was approved at (what it says today).
"""
from django.db import migrations

ADDRESS_FIELDS = ['street', 'street2', 'city', 'tax_id']


def forward(apps, schema_editor):
    db = schema_editor.connection.alias
    Entry = apps.get_model('foundation', 'AuditEntry')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    for name in ('bill', 'payment'):
        model = apps.get_model('billing', name)
        content_type = ContentType.objects.using(db).filter(app_label='billing', model=name).first()
        if content_type is None:
            continue
        posted = Entry.objects.using(db).filter(content_type=content_type, action='transition').order_by('timestamp', 'id')
        for entry in posted.iterator():
            change = entry.changes.get('state')
            if change and change['after'] == 'posted' and entry.actor_id:
                model.objects.using(db).filter(pk=entry.record_id).update(posted_by_id=entry.actor_id)

    Bill = apps.get_model('billing', 'Bill')
    for bill in Bill.objects.using(db).exclude(state='draft').select_related('customer').iterator():
        party = bill.customer
        Bill.objects.using(db).filter(pk=bill.pk).update(billed_to={
            'name': party.name,
            'fields': {name: str(getattr(party, name) or '') for name in ADDRESS_FIELDS},
        })

    BillLine = apps.get_model('billing', 'BillLine')
    for line in BillLine.objects.using(db).filter(pass_through=True).iterator():
        BillLine.objects.using(db).filter(pk=line.pk).update(
            approved_amount=round(line.quantity * line.unit_price, 2)
        )


class Migration(migrations.Migration):
    dependencies = [
        ('billing', '0003_bill_billed_to_bill_posted_by_and_more'),
        ('core', '0012_staff_email'),
        ('foundation', '0007_workspace'),
    ]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
