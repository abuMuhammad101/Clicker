"""
Inviting someone to the team, and setting a password from a link. Each
denial has a test: a link works once, a stale or forged link is refused, and
asking for a link never says whether an email has an account.
"""
import re

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import Staff
from core.test_team import TEAM, person
from foundation.models import AuditEntry

User = get_user_model()
FORGOT = '/api/auth/password/forgot/'
CHECK = '/api/auth/password/check/'
SET = '/api/auth/password/set/'
GOOD_PASSWORD = 'harbour-gate-blue-42'


def link_parts(message):
    found = re.search(r'set-password\?uid=([^&\s]+)&token=([^\s]+)', message.body)
    return {'uid': found.group(1), 'token': found.group(2)}


class InviteTests(TestCase):
    def setUp(self):
        cache.clear()  # the link throttle counts per address
        self.manager, self.manager_client, _ = person('Manager', 'ayesha', 'Ayesha Khan')

    def invite(self, client=None, **values):
        data = {'display_name': 'Sana Iqbal', 'email': 'Sana@Example.com', 'role': 'Billing officer', **values}
        with self.captureOnCommitCallbacks(execute=True):
            return (client or self.manager_client).post(TEAM, data, format='json')

    def test_inviting_creates_an_account_with_no_password_and_emails_a_link(self):
        response = self.invite()
        self.assertEqual(response.status_code, 201, response.content)
        staff = Staff.objects.get(display_name='Sana Iqbal')
        user = staff.user
        self.assertEqual((user.username, user.email), ('sana@example.com', 'sana@example.com'))
        self.assertFalse(user.has_usable_password())
        self.assertEqual(set(user.groups.values_list('name', flat=True)), {'Billing officer'})
        self.assertEqual(response.json()['values']['sign_in'], 'invited')
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Ayesha Khan invited you', mail.outbox[0].subject)
        self.assertTrue(AuditEntry.objects.filter(record_id=str(staff.pk), action='create').exists())

    def test_the_link_sets_a_password_once_and_then_they_can_sign_in(self):
        self.invite()
        parts = link_parts(mail.outbox[0])
        check = APIClient().post(CHECK, parts, format='json').json()
        self.assertEqual((check['name'], check['first_time']), ('Sana Iqbal', True))
        self.assertEqual(APIClient().post(SET, {**parts, 'password': GOOD_PASSWORD}, format='json').status_code, 200)
        client = APIClient(enforce_csrf_checks=False)
        signed_in = client.post('/api/auth/login/', {'username': 'sana@example.com', 'password': GOOD_PASSWORD}, format='json')
        self.assertEqual(signed_in.status_code, 200)
        # Used once: the same link is refused now.
        again = APIClient().post(SET, {**parts, 'password': 'another-long-pass-77'}, format='json')
        self.assertEqual(again.status_code, 400)
        self.assertEqual(Staff.objects.get(display_name='Sana Iqbal').user.check_password(GOOD_PASSWORD), True)

    def test_a_forged_or_weak_attempt_is_refused(self):
        self.invite()
        parts = link_parts(mail.outbox[0])
        self.assertEqual(APIClient().post(SET, {**parts, 'token': 'x-y', 'password': GOOD_PASSWORD}, format='json').status_code, 400)
        self.assertEqual(APIClient().post(CHECK, {'uid': 'nope', 'token': 'nope'}, format='json').status_code, 400)
        weak = APIClient().post(SET, {**parts, 'password': '123'}, format='json')
        self.assertEqual(weak.status_code, 400)
        self.assertTrue(weak.json()['password'])

    def test_a_deactivated_persons_link_stops_working(self):
        self.invite()
        parts = link_parts(mail.outbox[0])
        staff = Staff.objects.get(display_name='Sana Iqbal')
        self.manager_client.patch(f'{TEAM}{staff.pk}/', {'active': False}, format='json')
        self.assertEqual(APIClient().post(SET, {**parts, 'password': GOOD_PASSWORD}, format='json').status_code, 400)

    def test_only_someone_who_may_add_to_the_team_can_invite(self):
        _, coordinator_client, _ = person('Coordinator', 'mehwish', 'Mehwish Rauf')
        self.assertEqual(self.invite(client=coordinator_client).status_code, 403)
        _, officer_client, _ = person('Billing officer', 'bilal', 'Bilal Ahmed')
        self.assertEqual(self.invite(client=officer_client).status_code, 404)
        self.assertFalse(User.objects.filter(email='sana@example.com').exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_an_email_already_on_the_team_or_without_a_role_is_refused(self):
        self.assertEqual(self.invite().status_code, 201)
        self.assertEqual(self.invite(display_name='Sana Two').status_code, 400)
        self.assertEqual(self.invite(email='new@example.com', role='').status_code, 400)
        self.assertEqual(User.objects.filter(email__iexact='sana@example.com').count(), 1)

    def test_forgot_password_answers_the_same_whether_or_not_the_email_exists(self):
        self.manager.email = 'ayesha@example.com'
        self.manager.save()
        known = APIClient().post(FORGOT, {'email': 'AYESHA@example.com'}, format='json')
        unknown = APIClient().post(FORGOT, {'email': 'nobody@example.com'}, format='json')
        self.assertEqual((known.status_code, unknown.status_code), (200, 200))
        self.assertEqual(known.json(), unknown.json())
        self.assertEqual([m.to for m in mail.outbox], [['ayesha@example.com']])
        parts = link_parts(mail.outbox[0])
        self.assertFalse(APIClient().post(CHECK, parts, format='json').json()['first_time'])

    def test_asking_for_links_is_throttled(self):
        codes = [APIClient().post(FORGOT, {'email': 'nobody@example.com'}, format='json').status_code for _ in range(6)]
        self.assertEqual(codes[-1], 429)

    def test_setting_a_password_signs_out_their_other_sessions(self):
        self.manager.email = 'ayesha@example.com'
        self.manager.save()
        APIClient().post(FORGOT, {'email': 'ayesha@example.com'}, format='json')
        parts = link_parts(mail.outbox[0])
        self.assertEqual(self.manager_client.get('/api/auth/me/').status_code, 200)
        APIClient().post(SET, {**parts, 'password': GOOD_PASSWORD}, format='json')
        self.assertEqual(self.manager_client.get('/api/auth/me/').status_code, 401)
