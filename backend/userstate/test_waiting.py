"""
"Waiting for you": a step that is this user's to take, and nothing else.
Each test proves a denial: someone else's step, a step barred to its maker,
an exit like Cancel, and a record the user can't see are all left out.
"""
from django.test import TestCase

from billing.testing import BillingWorld

URL = '/api/waiting/'


class WaitingTests(BillingWorld, TestCase):
    def setUp(self):
        self.build_world()
        customer = self.customer()
        bill = self.make_bill(customer, '1000.00')
        self.adjustment = self.make_adjustment(bill, '100.00')  # requested by the officer

    def groups(self, client):
        response = client.get(URL)
        self.assertEqual(response.status_code, 200)
        return {(g['model'], g['action']): g for g in response.json()['groups']}

    def test_an_approval_waits_for_a_manager_with_the_record_named(self):
        group = self.groups(self.manager_client)[('adjustment', 'Approve')]
        self.assertEqual(group['count'], 1)
        self.assertEqual(group['records'][0]['id'], self.adjustment.pk)
        self.assertEqual(group['label'], 'Credits & write-offs')

    def test_it_does_not_wait_for_whoever_requested_it(self):
        self.assertNotIn(('adjustment', 'Approve'), self.groups(self.officer_client))

    def test_it_does_not_wait_for_someone_without_the_grant(self):
        for client in (self.cashier_client, self.auditor_client):
            self.assertNotIn(('adjustment', 'Approve'), self.groups(client))

    def test_exits_are_never_a_to_do(self):
        actions = {action for _, action in self.groups(self.manager_client)}
        self.assertFalse(actions & {'Cancel', 'Reject'})

    def test_once_approved_it_stops_waiting(self):
        self.assertEqual(self.transition(self.manager_client, '/api/data/billing/adjustment/', self.adjustment, 'approve').status_code, 200)
        self.assertNotIn(('adjustment', 'Approve'), self.groups(self.manager_client))

    def test_signed_out_is_refused(self):
        from rest_framework.test import APIClient

        self.assertEqual(APIClient().get(URL).status_code, 401)
