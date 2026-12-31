"""Export: a list as CSV, never more than its reader sees. Each denial has a test."""
import csv
import io

from django.test import TestCase

from core.models import Contact
from data.export import safe_text
from foundation.roles import AUDITOR, CLERK, MANAGER
from foundation.test_roles import member_of
from rest_framework.test import APIClient

URL = '/api/data/core/contact/export/'


def rows(response):
    return list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))))


class ExportTests(TestCase):
    def setUp(self):
        self.manager, self.client_ = member_of(MANAGER, 'manager')
        self.acme = Contact.objects.create(name='Acme', type='company', city='Lahore', credit_limit='5000.50')
        Contact.objects.create(name='Sana', type='person', parent=self.acme, city='Karachi', tax_id='HIDDEN-1')
        Contact.objects.create(name='Old Co', type='company', active=False)

    def test_the_file_is_the_list_with_labels_for_values(self):
        response = self.client_.get(URL, {'columns': 'name,type,parent,credit_limit,active', 'ordering': 'name'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment; filename="contact-', response['Content-Disposition'])
        body = rows(response)
        self.assertEqual(len(body[0]), 5)
        self.assertEqual(body[1], ['Acme', 'Company', '', '5000.50', 'Yes'])
        self.assertEqual(body[2][:3], ['Sana', 'Person', 'Acme'])
        self.assertEqual(len(body), 3)  # archived records stay out, as on screen

    def test_filters_and_search_apply(self):
        self.assertEqual([r[0] for r in rows(self.client_.get(URL, {'columns': 'name', 'filter': 'city:contains:lahore'}))[1:]], ['Acme'])
        self.assertEqual([r[0] for r in rows(self.client_.get(URL, {'columns': 'name', 'q': 'sana'}))[1:]], ['Sana'])

    def test_a_field_that_does_not_apply_to_a_record_is_empty(self):
        Contact.objects.filter(name='Sana').update(website='https://sana.example')
        body = rows(self.client_.get(URL, {'columns': 'name,website', 'q': 'sana'}))
        self.assertEqual(body[1], ['Sana', ''])

    def test_an_unknown_or_hidden_column_is_refused(self):
        for columns in ('name,password', 'created_by,name,nope'):
            response = self.client_.get(URL, {'columns': columns})
            self.assertEqual(response.status_code, 400)
            self.assertIn('columns', response.json())

    def test_a_role_without_the_list_gets_404_and_signed_out_401(self):
        _, clerk = member_of(CLERK, 'clerk')
        self.assertEqual(clerk.get('/api/data/billing/payment/export/').status_code, 404)
        self.assertEqual(APIClient().get(URL).status_code, 401)

    def test_a_reader_who_cannot_edit_can_still_export(self):
        _, auditor = member_of(AUDITOR, 'auditor')
        self.assertEqual(auditor.get(URL).status_code, 200)

    def test_a_record_rule_narrows_the_file(self):
        _, recovery = member_of('Recovery officer', 'recovery')
        response = recovery.get('/api/data/billing/bill/export/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(rows(response)), 1)

    def test_text_that_looks_like_a_formula_is_not_one(self):
        Contact.objects.create(name='=HYPERLINK("http://x","y")', type='company')
        names = [r[0] for r in rows(self.client_.get(URL, {'columns': 'name'}))]
        self.assertIn('\'=HYPERLINK("http://x","y")', names)
        self.assertEqual(safe_text('Plain'), 'Plain')
