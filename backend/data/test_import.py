"""
Spreadsheet import: one endpoint for every model, the same checks as a
create, a dry run that writes nothing, and a commit that is all or nothing.
Each denial has a test.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import Contact
from foundation.models import AuditEntry
from foundation.roles import AUDITOR, CLERK, MANAGER

User = get_user_model()
URL = '/api/data/core/contact/import/'
COLUMNS = ['Full name', 'Type', 'E-mail', 'Parent company', 'Credit limit']


def client_for(username, role):
    user = User.objects.create_user(username, password='not-a-real-password-1')
    user.groups.add(Group.objects.get_or_create(name=role)[0])
    client = APIClient()
    client.force_login(user)
    return user, client


class ImportTests(TestCase):
    def setUp(self):
        self.manager, self.manager_client = client_for('manager', MANAGER)
        self.clerk, self.clerk_client = client_for('clerk', CLERK)
        Contact.objects.create(name='Makran Machinery', type='company', created_by=self.manager, updated_by=self.manager)

    def send(self, rows, client=None, **extra):
        return (client or self.manager_client).post(URL, {'columns': COLUMNS, 'rows': rows, **extra}, format='json')

    def test_a_dry_run_matches_columns_and_writes_nothing(self):
        body = self.send([['Ayesha Khan', 'Person', 'ayesha@example.com', 'Makran Machinery', '50,000']]).json()
        self.assertEqual(body['mapping'], {'0': 'name', '1': 'type', '2': 'email', '3': 'parent', '4': 'credit_limit'})
        self.assertEqual((body['total'], body['ready'], body['failed'], body['created']), (1, 1, 0, 0))
        self.assertEqual(Contact.objects.count(), 1)

    def test_each_failing_row_says_why_in_words(self):
        body = self.send([
            ['Ayesha Khan', 'Person', 'ayesha@example.com', '', ''],
            ['Bilal', 'Supplier', '', '', ''],
            ['Sana', 'Person', 'not-an-email', 'Nobody Ltd', 'lots'],
            ['', 'Person', '', '', ''],
        ]).json()
        self.assertEqual((body['total'], body['ready'], body['failed']), (4, 1, 3))
        rows = {r['row']: r['errors'] for r in body['rows']}
        self.assertIn('isn’t one of', rows[3]['type'][0])
        self.assertIn('No contact called “Nobody Ltd”', rows[4]['parent'][0])
        self.assertIn('isn’t a number', rows[4]['credit_limit'][0])
        self.assertIn('name', rows[5])

    def test_a_commit_with_failing_rows_is_refused_and_writes_nothing(self):
        response = self.send([['Ayesha', 'Person', '', '', ''], ['Bilal', 'Supplier', '', '', '']], commit=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn('1 row need fixing', response.json()['rows'][0])
        self.assertEqual(Contact.objects.count(), 1)

    def test_a_commit_writes_every_passing_row_with_its_audit_entry(self):
        response = self.send(
            [['Ayesha', 'Person', '', 'Makran Machinery', ''], ['Bilal', 'Supplier', '', '', '']],
            commit=True, skip_invalid=True, file_name='clients.csv',
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['created'], 1)
        ayesha = Contact.objects.get(name='Ayesha')
        self.assertEqual((ayesha.parent.name, ayesha.created_by), ('Makran Machinery', self.manager))
        entry = AuditEntry.objects.get(record_id=str(ayesha.pk), action=AuditEntry.ACTION_CREATE)
        self.assertEqual(entry.summary, 'Imported from clients.csv, row 2')

    def test_a_row_may_name_a_record_an_earlier_row_adds(self):
        rows = [['Bolan Foods', 'Company', '', '', ''], ['Sana', 'Person', '', 'Bolan Foods', '']]
        self.assertEqual(self.send(rows).json()['failed'], 0)
        self.assertEqual(self.send(rows, commit=True).status_code, 201)
        self.assertEqual(Contact.objects.get(name='Sana').parent.name, 'Bolan Foods')

    def test_every_problem_in_a_row_is_reported_at_once(self):
        body = self.send([['Sana', 'Person', 'not-an-email', 'Nobody Ltd', '']]).json()
        self.assertEqual(set(body['rows'][0]['errors']), {'email', 'parent'})

    def test_a_field_the_user_may_not_set_is_not_importable(self):
        # A Clerk reads a contact's credit limit but may not set it.
        body = self.send([['Ayesha', 'Person', '', '', '50000']], client=self.clerk_client).json()
        self.assertNotIn('credit_limit', body['mapping'].values())
        self.assertNotIn('credit_limit', [f['name'] for f in body['fields']])
        response = self.send([['Ayesha', 'Person', '', '', '1']], client=self.clerk_client, mapping={'0': 'name', '4': 'credit_limit'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('can’t be imported', response.json()['mapping'][0])

    def test_server_owned_fields_cannot_be_mapped(self):
        response = self.send([['Ayesha', 'Person', '', '', '']], mapping={'0': 'name', '1': 'created_by'})
        self.assertEqual(response.status_code, 400)

    def test_without_add_permission_the_import_is_forbidden(self):
        _, auditor = client_for('auditor', AUDITOR)
        response = self.send([['Ayesha', 'Person', '', '', '']], client=auditor, commit=True)
        self.assertIn(response.status_code, (403, 404))
        self.assertEqual(Contact.objects.count(), 1)

    def test_signed_out_is_refused(self):
        response = APIClient().post(URL, {'columns': COLUMNS, 'rows': [['A']]}, format='json')
        self.assertEqual(response.status_code, 401)

    def test_limits_and_unknown_keys_are_refused(self):
        self.assertEqual(self.send([['A']] * 2001).status_code, 400)
        self.assertEqual(self.send([['A']], extra='x').status_code, 400)
        self.assertEqual(self.manager_client.post(URL, {'columns': [], 'rows': []}, format='json').status_code, 400)
