"""
Command: what it refuses first, then what it does.

It may never see, say or do anything its user couldn't through the app, may
never do anything before a yes, and does exactly what it showed or nothing.
"""
import datetime
import threading

from django.db import connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from rest_framework.test import APIClient

from billing.models import Bill, Payment
from clearance.models import Disbursement, Job
from clearance.testing import ClearanceWorld
from core.models import Contact
from foundation.models import AuditEntry
from foundation.numbering import Sequence

from . import language
from .lexicon import Lexicon
from .models import Conversation, Plan

URL = '/api/command/'


class Talk(ClearanceWorld):
    """Say things to Command as somebody, and read what comes back."""

    def setUp(self):
        self.build_world()
        self.talk = {}

    def say(self, client, text, status=200, fresh=False, **extra):
        body = {'text': text, **extra}
        if not fresh and id(client) in self.talk:
            body['conversation'] = self.talk[id(client)]
        response = client.post(URL, body, format='json')
        self.assertEqual(response.status_code, status, response.content)
        data = response.json()
        if status == 200:
            self.talk[id(client)] = data['conversation']['id']
            answer = data['turns'][1]
            return {**answer['body'], 'text': answer['text']}
        return data

    def block(self, body, kind):
        return next((b for b in body['blocks'] if b['type'] == kind), None)

    def settle(self, client, plan, do, status=200):
        response = client.post(f'{URL}plans/{plan["id"]}/', {'do': do}, format='json')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()


class DenialTests(Talk, TestCase):
    def setUp(self):
        super().setUp()
        self.job = self.make_job(assigned=self.staff['agent'], fee='125000.00')
        self.spend = self.make_disbursement(self.job, '9000.00', 'transport', 'TRN-1', client=self.coordinator_client)

    def test_signed_out_is_refused(self):
        for response in (APIClient().get(URL), APIClient().post(URL, {'text': 'jobs'}, format='json')):
            self.assertEqual(response.status_code, 401)

    def test_another_persons_conversation_and_plan_do_not_exist(self):
        body = self.say(self.accounts_client, 'approve all disbursements')
        plan, conversation = self.block(body, 'plan'), self.talk[id(self.accounts_client)]
        other = self.coordinator_client
        self.assertEqual(other.get(f'{URL}{conversation}/').status_code, 404)
        self.assertEqual(other.delete(f'{URL}{conversation}/').status_code, 404)
        self.say(other, 'yes', status=404, conversation=conversation)
        self.settle(other, plan, 'confirm', status=404)
        self.spend.refresh_from_db()
        self.assertEqual(self.spend.state, 'recorded')
        self.assertNotIn(conversation, [c['id'] for c in other.get(URL).json()['conversations']])

    def test_a_step_without_the_grant_is_refused_and_no_plan_is_made(self):
        body = self.say(self.documentation_client, 'approve all disbursements')
        self.assertIn('don’t have permission', body['text'])
        self.assertFalse(Plan.objects.exists())

    def test_a_grant_taken_away_after_the_card_was_shown_stops_the_plan(self):
        plan = self.block(self.say(self.accounts_client, 'approve all disbursements'), 'plan')
        self.accounts.groups.clear()
        self.accounts = type(self.accounts).objects.get(pk=self.accounts.pk)
        self.accounts_client.force_login(self.accounts)
        self.settle(self.accounts_client, plan, 'confirm')
        self.spend.refresh_from_db()
        self.assertEqual(self.spend.state, 'recorded')

    def test_whoever_recorded_it_cannot_approve_it_through_command(self):
        mine = self.make_disbursement(self.job, '500.00', 'transport', 'TRN-2', client=self.owner_client)
        body = self.say(self.owner_client, 'approve all disbursements')
        plan = self.block(body, 'plan')
        self.assertEqual([e['id'] for e in plan['effects'] if e.get('main')], [self.spend.pk])
        self.assertEqual(plan['left_out'][0]['count'], 1)
        self.assertIn('someone else has to do this', plan['left_out'][0]['reason'])
        self.settle(self.owner_client, plan, 'confirm')
        mine.refresh_from_db()
        self.assertEqual(mine.state, 'recorded')

    def test_a_field_the_role_cannot_read_is_never_said_or_set(self):
        for sentence in (f'what is the service fee on {self.job.number}', f'set the service fee on {self.job.number} to 5', 'average service fee', 'jobs over 1 lakh'):
            body = self.say(self.documentation_client, sentence)
            self.assertNotIn('125000', str(body), sentence)
            self.assertNotIn('1,25,000', str(body), sentence)
            self.assertIsNone(self.block(body, 'plan'), sentence)
        phrases = str(self.documentation_client.get(URL).json()['phrases'])
        self.assertNotIn('service fee', phrases.lower())

    def test_a_record_outside_the_persons_scope_is_not_there(self):
        hidden = self.make_job(assigned=self.staff['agent2'], fee='1.00')
        body = self.say(self.agent_client, hidden.number)
        self.assertEqual(body['text'], f'I couldn’t find {hidden.number}.')
        self.assertEqual(self.block(self.say(self.agent_client, 'how many jobs'), 'figure')['value'], '1')
        # Nor by claiming to have its page open.
        body = self.say(self.agent_client, 'what is next for this job', context={'app_label': 'clearance', 'model': 'job', 'id': hidden.pk})
        self.assertNotIn(hidden.number, str(body))

    def test_a_kind_of_record_the_role_cannot_see_is_unknown_not_forbidden(self):
        body = self.say(self.documentation_client, 'how many bills')
        self.assertEqual(body['blocks'], [])
        self.assertNotIn('bill', body['text'].lower().replace('billed', ''))

    def test_viewing_as_a_role_cannot_talk_to_command(self):
        response = self.owner_client.post(URL, {'text': 'jobs'}, format='json', HTTP_X_VIEW_AS_ROLE='Documentation')
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Conversation.objects.exists())

    def test_nothing_happens_before_a_yes(self):
        before = (AuditEntry.objects.count(), Job.objects.count(), list(Sequence.objects.values_list('key', 'last')))
        plan = self.block(self.say(self.owner_client, f'new job for {self.client_contact.name}'), 'plan')
        self.assertIsNotNone(plan)
        self.assertEqual(before, (AuditEntry.objects.count(), Job.objects.count(), list(Sequence.objects.values_list('key', 'last'))))

    def test_a_command_with_words_it_does_not_know_does_nothing(self):
        for sentence in ('approve all disbursements for Makrn', 'approve all disbursements but not the transport ones for Zed', 'approve them'):
            body = self.say(self.accounts_client, sentence, fresh=True)
            self.assertIsNone(self.block(body, 'plan'), sentence)

    def test_bad_input_is_refused(self):
        for body in ({}, {'text': ''}, {'text': 5}, {'text': 'x' * 501}, {'text': 'jobs', 'conversation': 'x'}, {'text': 'jobs', 'as': 'owner'}):
            self.assertEqual(self.owner_client.post(URL, body, format='json').status_code, 400, body)
        plan = self.block(self.say(self.accounts_client, 'approve all disbursements'), 'plan')
        for body in ({}, {'do': 'delete'}, {'do': 'confirm', 'operations': []}):
            self.assertEqual(self.accounts_client.post(f'{URL}plans/{plan["id"]}/', body, format='json').status_code, 400, body)


class DoingTests(Talk, TestCase):
    def setUp(self):
        super().setUp()
        self.job = self.make_job(assigned=self.staff['agent'], fee='125000.00')

    def test_the_open_record_is_the_subject(self):
        page = {'app_label': 'clearance', 'model': 'job', 'id': self.job.pk}
        plan = self.block(self.say(self.owner_client, 'set the vessel to MV Karachi', context=page), 'plan')
        self.assertEqual([e['id'] for e in plan['effects'] if e['main']], [self.job.pk])

    def test_opening_another_record_changes_the_subject(self):
        other = Job.objects.create(client=self.client_contact)
        self.say(self.owner_client, self.job.number)
        page = {'app_label': 'clearance', 'model': 'job', 'id': other.pk}
        plan = self.block(self.say(self.owner_client, 'set the vessel to MV Karachi', context=page), 'plan')
        self.assertEqual([e['id'] for e in plan['effects'] if e['main']], [other.pk])

    def test_a_set_is_shown_then_done_and_audited_under_the_person(self):
        spends = [self.make_disbursement(self.job, amount, 'transport', f'T-{amount}') for amount in ('1000.00', '60000.00', '90000.00')]
        plan = self.block(self.say(self.accounts_client, 'approve disbursements over 50k'), 'plan')
        self.assertEqual(plan['title'], 'Approve 2 disbursements')
        self.assertFalse(Disbursement.objects.filter(state='approved').exists())
        done = self.settle(self.accounts_client, plan, 'confirm')
        self.assertEqual(done['plans'][-1]['status'], 'done')
        self.assertEqual(set(Disbursement.objects.filter(state='approved').values_list('pk', flat=True)), {s.pk for s in spends[1:]})
        entry = AuditEntry.objects.filter(action=AuditEntry.ACTION_TRANSITION).order_by('-id').first()
        self.assertEqual((entry.actor, entry.summary), (self.accounts, 'Asked for in Command'))
        # Settled once: a second press is refused and nothing runs twice.
        self.settle(self.accounts_client, plan, 'confirm', status=409)

    def test_side_effects_are_on_the_card_before_they_happen(self):
        self.advance(self.job, 'released')
        body = self.say(self.owner_client, f'gate out {self.job.number}')
        plan = self.block(body, 'plan')
        self.assertIn('bill', [e.get('kind') for e in plan['effects'] if not e.get('main')])
        self.assertFalse(Bill.objects.exists())
        done = self.say(self.owner_client, 'yes')
        self.assertEqual(Bill.objects.count(), 1, done)

    def test_side_effects_the_person_cannot_open_are_counted_not_named(self):
        self.advance(self.job, 'released')
        plan = self.block(self.say(self.coordinator_client, f'gate out {self.job.number}'), 'plan')
        from data.access import can

        if not can(self.coordinator, Bill, 'view'):
            self.assertTrue(any(e.get('unseen') for e in plan['effects']))

    def test_if_the_record_moved_meanwhile_nothing_is_done_and_a_fresh_card_is_shown(self):
        plan = self.block(self.say(self.owner_client, f'set the vessel on {self.job.number} to MV Karachi'), 'plan')
        Job.objects.filter(pk=self.job.pk).update(vessel='MV Lahore')
        answer = self.settle(self.owner_client, plan, 'confirm')
        self.job.refresh_from_db()
        self.assertEqual(self.job.vessel, 'MV Lahore')
        self.assertIn('Something changed', answer['turns'][0]['text'])
        fresh = self.block(answer['turns'][0]['body'], 'plan')
        self.assertEqual(fresh['effects'][0]['changes'][0]['before'], 'MV Lahore')
        self.settle(self.owner_client, fresh, 'confirm')
        self.job.refresh_from_db()
        self.assertEqual(self.job.vessel, 'MV Karachi')

    def test_undo_puts_a_change_back_unless_someone_has_touched_it(self):
        self.say(self.owner_client, f'set the vessel on {self.job.number} to MV Karachi')
        self.say(self.owner_client, 'yes')
        self.say(self.owner_client, 'undo')
        self.job.refresh_from_db()
        self.assertEqual(self.job.vessel, '')
        self.say(self.owner_client, f'set the vessel on {self.job.number} to MV Karachi')
        self.say(self.owner_client, 'yes')
        Job.objects.filter(pk=self.job.pk).update(vessel='MV Other')
        self.assertIn('changed since', self.say(self.owner_client, 'undo')['text'])
        self.job.refresh_from_db()
        self.assertEqual(self.job.vessel, 'MV Other')

    def test_a_step_is_never_quietly_undone(self):
        self.say(self.owner_client, f'mark {self.job.number} as documents received')
        self.say(self.owner_client, 'yes')
        self.assertIn('can’t be undone', self.say(self.owner_client, 'undo')['text'])

    def test_it_asks_for_what_is_missing_and_carries_on(self):
        self.assertEqual(self.say(self.owner_client, 'record a payment')['text'], 'Which customer?')
        self.assertIn('amount', self.say(self.owner_client, self.client_contact.name)['text'])
        body = self.say(self.owner_client, '1.5 lakh and post it')
        self.assertIn('Reference', body['text'])
        plan = self.block(self.say(self.owner_client, 'CHQ-77'), 'plan')
        self.assertEqual(plan['title'], 'New payment, then post it')
        self.say(self.owner_client, 'go ahead')
        payment = Payment.objects.get()
        self.assertEqual((str(payment.amount), payment.reference, payment.state), ('150000.00', 'CHQ-77', 'posted'))

    def test_several_steps_in_one_sentence_are_all_or_nothing(self):
        plan = self.block(self.say(self.owner_client, f'move {self.job.number} to assessed'), 'plan')
        change = plan['effects'][0]['changes'][0]
        self.assertEqual((change['before'], change['via'], change['after']), ('Booked', ['Documents in', 'GD filed'], 'Assessed'))
        self.say(self.owner_client, 'yes')
        self.job.refresh_from_db()
        self.assertEqual(self.job.state, 'assessed')
        body = self.say(self.owner_client, f'move {self.job.number} to closed')
        self.assertIsNone(self.block(body, 'plan'))
        self.assertIn('not further', body['text'])
        self.job.refresh_from_db()
        self.assertEqual(self.job.state, 'assessed')

    def test_a_name_that_fits_two_records_is_asked_about(self):
        Contact.objects.create(name='Bolan Foods', type='company', is_customer=True)
        Contact.objects.create(name='Bolan Steel', type='company', is_customer=True)
        body = self.say(self.owner_client, 'archive Bolan')
        self.assertEqual({c['label'] for c in self.block(body, 'choices')['choices']}, {'Bolan Foods', 'Bolan Steel'})
        self.assertIsNotNone(self.block(self.say(self.owner_client, self.block(body, 'choices')['choices'][0]['say']), 'plan'))

    def test_nothing_is_ever_deleted(self):
        body = self.say(self.owner_client, f'delete {self.job.number}')
        self.assertIsNone(self.block(body, 'plan'))
        self.assertTrue(Job.objects.filter(pk=self.job.pk).exists())


class AskingTests(Talk, TestCase):
    def setUp(self):
        super().setUp()
        self.other = Contact.objects.create(name='Zarghun Mills', type='company', is_customer=True)
        self.job = self.make_job(assigned=self.staff['agent'], fee='125000.00')
        for amount in ('1000.00', '60000.00', '90000.00'):
            self.make_disbursement(self.job, amount, 'transport', f'T-{amount}')

    def test_every_answer_links_to_the_list_it_came_from(self):
        body = self.say(self.owner_client, 'disbursements over 50k')
        records = self.block(body, 'records')
        self.assertEqual(records['total'], 2)
        listed = self.owner_client.get('/api/data/clearance/disbursement/?' + records['link'].split('?')[1]).json()
        self.assertEqual(listed['count'], 2)

    def test_follow_ups_narrow_the_last_list_and_a_new_subject_does_not_inherit_it(self):
        self.say(self.owner_client, 'disbursements over 50k')
        self.assertEqual(self.block(self.say(self.owner_client, 'only over 80k'), 'records')['total'], 1)
        self.assertEqual(self.block(self.say(self.owner_client, 'how many disbursements'), 'figure')['value'], '3')
        self.assertEqual(self.say(self.owner_client, 'what is the weather')['blocks'], [])

    def test_them_after_a_top_list_is_only_those(self):
        self.say(self.accounts_client, 'biggest 2 disbursements')
        plan = self.block(self.say(self.accounts_client, 'approve them'), 'plan')
        self.assertEqual(plan['title'], 'Approve 2 disbursements')

    def test_it_says_which_words_it_could_not_use(self):
        body = self.say(self.owner_client, 'disbursements for Makrn')
        self.assertEqual(body['unused'], ['Makrn'])
        self.assertIn('Makrn', body['text'])

    def test_one_record_its_field_and_its_history(self):
        self.assertIn('Service fee is Rs 1,25,000', self.say(self.owner_client, f'what is the service fee on {self.job.number}')['text'])
        self.assertIsNotNone(self.block(self.say(self.owner_client, 'what happened to it?'), 'history'))

    def test_a_typing_slip_is_put_right_and_said(self):
        body = self.say(self.owner_client, 'disbursments by kind')
        self.assertIsNotNone(self.block(body, 'breakdown'))
        self.assertIn('Read “disbursments” as “disbursements”', body['steps'])

    def test_people_say_invoice(self):
        self.assertEqual(Lexicon(self.owner).named(language.Text('how many invoices')).key, 'billing.bill')

    def test_every_starter_and_help_example_is_understood(self):
        said = self.owner_client.get(URL).json()['starters']
        said += [e for s in self.block(self.say(self.owner_client, 'help'), 'help')['sections'] for e in s['examples']]
        for sentence in said:
            self.assertNotIn('I didn’t follow', self.say(self.owner_client, sentence, fresh=True)['text'], sentence)

    def test_a_conversation_is_kept_and_can_be_forgotten(self):
        self.say(self.owner_client, 'how many jobs')
        pk = self.talk[id(self.owner_client)]
        kept = self.owner_client.get(f'{URL}{pk}/').json()
        self.assertEqual([t['speaker'] for t in kept['turns']], ['person', 'command'])
        self.assertEqual(self.owner_client.delete(f'{URL}{pk}/').status_code, 204)
        self.assertEqual(self.owner_client.get(f'{URL}{pk}/').status_code, 404)


class TwoTabsTests(Talk, TransactionTestCase):
    def test_a_plan_confirmed_twice_at_once_runs_once(self):
        plan = self.block(self.say(self.owner_client, f'new job for {self.client_contact.name}'), 'plan')
        before, codes = Job.objects.count(), []

        def press():
            client = APIClient()
            client.force_login(self.owner)
            codes.append(client.post(f'{URL}plans/{plan["id"]}/', {'do': 'confirm'}, format='json').status_code)
            connection.close()

        threads = [threading.Thread(target=press) for _ in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(codes), [200, 409])
        self.assertEqual(Job.objects.count(), before + 1)


class LanguageTests(SimpleTestCase):
    today = datetime.date(2026, 12, 24)

    def test_amounts_as_people_write_them(self):
        for said, value in {'50k': '50000', '1.5 lakh': '150000', 'Rs 2,00,000': '200000', '2 crore': '20000000', '75000/-': '75000'}.items():
            self.assertEqual(language.plain(language.read_amount(said)), value, said)
        self.assertIsNone(language.read_amount('fifty'))

    def test_dates_day_first_and_the_year_that_is_meant(self):
        for said, value in {'12/03/2026': '2026-03-12', '5 march': '2026-03-05', '15 january': '2027-01-15', 'tomorrow': '2026-12-25', 'next friday': '2026-12-25'}.items():
            self.assertEqual(str(language.read_date(said, self.today)), value, said)
        self.assertIsNone(language.read_date('31 february', self.today))


class OwnWordsTests(TestCase):
    """A company that calls its work projects, and ships nothing, is spoken to in its own words."""

    # Stage and step names are the company's to rename, so they are not looked for here.
    TRADE = r'(?i)clearing agen|consignment|container|demurrage|vessel|\bjobs?\b|\bJOB-'

    def setUp(self):
        from foundation.packs import forget
        from foundation.roles import MANAGER, seed_roles
        from foundation.test_packs import client_for

        forget()
        self.addCleanup(forget)
        self.addCleanup(seed_roles)
        _, self.person = client_for('manager', MANAGER)
        response = self.person.post('/api/workspace/', {'name': 'A company', 'pack': 'jobs', 'noun': 'project', 'off': ['clearance.container']}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.customer = Contact.objects.create(name='Acme', type='company', is_customer=True)
        response = self.person.post('/api/data/clearance/job/', {'client': self.customer.pk}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.number = response.json()['values']['number']

    def ask(self, text):
        response = self.person.post(URL, {'text': text}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()['turns'][1]

    def read(self, value):
        """Everything in an answer a person sees: not the addresses and model keys the page uses."""
        if isinstance(value, dict):
            return ' | '.join(self.read(v) for k, v in value.items() if k not in ('link', 'model', 'field'))
        return ' | '.join(self.read(v) for v in value) if isinstance(value, list) else str(value)

    def test_what_it_offers_is_in_their_words(self):
        home = self.person.get(URL).json()
        for said in [*home['starters'], *home['phrases'], self.read(self.ask('what can you do'))]:
            if said == 'Disbursements by job':
                continue  # a link's label is the schema's to reword, not Command's
            self.assertNotRegex(said, self.TRADE)

    def test_its_questions_and_examples_are_in_their_words(self):
        for text in ('mark it as wonderful', f'move {self.number}', 'change the description', 'approve', 'projects by month', 'new project', 'banana'):
            self.assertNotRegex(self.read(self.ask(text)), self.TRADE, text)

    def test_their_own_number_is_found(self):
        self.assertTrue(self.number.startswith('PRJ-'))
        for said in (self.number, self.number.lower(), 'project 1', 'PRJ-1'):
            self.assertIn('record', [b['type'] for b in self.ask(said)['body']['blocks']], said)
