"""Two-step sign-in: what it lets in, and what it refuses."""
import time

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from . import totp
from .models import TwoStep

LOGIN = '/api/auth/login/'
BASE = '/api/auth/two-step/'
PASSWORD = 'correct-horse-battery-staple'


class TwoStepTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('owner', 'o@example.com', PASSWORD)
        self.client = APIClient()
        self.client.force_login(self.user)

    def turn_on(self):
        started = self.client.post(f'{BASE}start/', {'password': PASSWORD}, format='json').json()
        secret = started['secret']
        code = totp.code_at(secret, int(time.time() // 30) - 1)
        confirmed = self.client.post(f'{BASE}confirm/', {'code': code}, format='json')
        self.assertEqual(confirmed.status_code, 200, confirmed.content)
        return secret, confirmed.json()['recovery_codes']

    def sign_in(self, **extra):
        client = APIClient()
        return client, client.post(LOGIN, {'username': 'owner', 'password': PASSWORD, **extra}, format='json')

    def test_the_password_alone_no_longer_signs_in(self):
        self.turn_on()
        client, response = self.sign_in()
        self.assertEqual(response.json(), {'two_step_required': True})
        self.assertEqual(client.get('/api/auth/me/').status_code, 401)

    def test_a_right_code_signs_in_once(self):
        secret, _ = self.turn_on()
        code = totp.code_at(secret, int(time.time() // 30))
        client, response = self.sign_in(code=code)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(client.get('/api/auth/me/').status_code, 200)
        self.assertEqual(self.sign_in(code=code)[1].status_code, 400)

    def test_a_recovery_code_works_once(self):
        _, codes = self.turn_on()
        self.assertIn('user', self.sign_in(code=codes[0])[1].json())
        self.assertEqual(self.sign_in(code=codes[0])[1].status_code, 400)

    def test_wrong_codes_lock_the_account_like_wrong_passwords(self):
        self.turn_on()
        for _ in range(5):
            self.assertEqual(self.sign_in(code='000000x')[1].status_code, 400)
        self.assertEqual(self.sign_in(code='000000x')[1].status_code, 429)

    def test_turning_it_off_needs_the_password_and_a_code(self):
        _, codes = self.turn_on()
        for body in ({'password': 'wrong', 'code': codes[0]}, {'password': PASSWORD, 'code': 'nope'}):
            self.assertEqual(self.client.post(f'{BASE}disable/', body, format='json').status_code, 400)
        done = self.client.post(f'{BASE}disable/', {'password': PASSWORD, 'code': codes[0]}, format='json')
        self.assertEqual(done.status_code, 200)
        self.assertFalse(TwoStep.objects.exists())

    def test_the_admin_site_refuses_a_session_that_skipped_the_second_step(self):
        self.turn_on()
        other = APIClient()
        other.force_login(self.user)
        self.assertEqual(other.get('/admin/').status_code, 302)
