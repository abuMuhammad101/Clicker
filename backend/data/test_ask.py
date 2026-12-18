"""
Plain-language questions: answered by the list query and the user's own
scope, so an answer never counts what the user couldn't open. Denials first.
"""
from django.test import TestCase
from rest_framework.test import APIClient

from billing.testing import BillingWorld
from core.models import Contact

URL = '/api/ask/'


class AskTests(BillingWorld, TestCase):
    def setUp(self):
        self.build_world()
        self.indus = self.customer('Indus Traders')
        self.bolan = self.customer('Bolan Foods')
        self.make_bill(self.indus, '150000.00')
        self.make_bill(self.indus, '20000.00')
        self.make_bill(self.bolan, '500000.00')
        Contact.objects.filter(pk=self.bolan.pk).update(city='Quetta')

    def ask(self, question, client=None):
        response = (client or self.manager_client).post(URL, {'question': question}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_counts_records_of_the_kind_named(self):
        body = self.ask('How many bills do we have?')
        self.assertEqual((body['kind'], body['value'], body['model']['model']), ('count', '3', 'bill'))
        self.assertEqual(body['link'], '/billing/bill')

    def test_a_linked_record_by_name_and_an_amount(self):
        body = self.ask('bills for Indus over 1 lakh')
        self.assertEqual(body['value'], '1')
        self.assertIn('Customer is Indus Traders', body['understood'])
        self.assertIn('filter=customer:in:', body['link'])

    def test_a_total(self):
        body = self.ask('total of bills for indus')
        self.assertEqual(body['kind'], 'sum')
        self.assertEqual(body['value'], '170000.00')

    def test_a_place_by_its_value(self):
        body = self.ask('contacts in Quetta')
        self.assertEqual(body['value'], '1')

    def test_an_unknown_kind_of_record_says_how_to_ask(self):
        body = self.ask('what is the weather')
        self.assertEqual(body['kind'], 'unknown')
        self.assertIn('Name the kind of record', body['help'])

    def test_a_model_the_user_cannot_see_is_never_answered(self):
        # A role with no grants: bills are not a kind of record it can ask about at all.
        _, client = self._member('Nobody yet', 'new-x')
        self.assertEqual(self.ask('how many bills', client=client)['kind'], 'unknown')

    def test_signed_out_and_bad_input_are_refused(self):
        self.assertEqual(APIClient().post(URL, {'question': 'bills'}, format='json').status_code, 401)
        self.assertEqual(self.manager_client.post(URL, {'question': ''}, format='json').status_code, 400)
        self.assertEqual(self.manager_client.post(URL, {'question': 'x' * 301}, format='json').status_code, 400)

    def _member(self, role, username):
        from django.contrib.auth.models import Group

        Group.objects.get_or_create(name=role)
        from foundation.test_roles import member_of

        return member_of(role, username)
