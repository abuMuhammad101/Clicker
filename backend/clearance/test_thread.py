"""
The golden thread: the ways a job's money used to be able to leave the chain
between the cost and the closed job, each refused. When nothing is wrong a step
is one request with no reason.
"""
import datetime
from decimal import Decimal

from django.test import TestCase, override_settings

from billing.models import Bill, BillLine, ClosedMonth
from core.models import Contact
from foundation.models import AuditEntry, Workspace
from foundation.packs import forget

from .models import Disbursement
from .testing import BILLS, DISBURSEMENTS, JOBS, ClearanceWorld

LINES = '/api/data/billing/billline/'
PAYMENTS = '/api/data/billing/payment/'
MONTHS = '/api/data/billing/closedmonth/'


class ThreadTests(ClearanceWorld, TestCase):
    def setUp(self):
        self.build_world()

    # ---- helpers

    def billed(self, **values):
        job = self.make_job(**values)
        cost = self.make_disbursement(job, approve_by=self.accounts_client)
        self.advance(job, 'gate_out')
        return job, cost, Bill.objects.get(pk=job.invoice_id)

    def do(self, client, url, obj, name, reason=None):
        body = {'reason': reason} if reason else None
        return client.post(f'{url}{obj.pk}/transitions/{name}/', body, format='json')

    def refused(self, response, words, status=409):
        self.assertEqual(response.status_code, status, response.content)
        self.assertIn(words, str(response.json()))

    def gates(self, client, url, obj):
        return client.get(f'{url}{obj.pk}/').json()['workflow']['gates']

    def clean_job(self):
        """A job with every piece of paper in place."""
        job = self.make_job()
        self.make_disbursement(job, approve_by=self.accounts_client)
        for name in ('documents_in', 'file_gd', 'assess', 'pay_duty', 'examine', 'release', 'gate_out'):
            response = self.move(self.owner_client, job, name)
            self.assertEqual(response.status_code, 200, (name, response.content))
        job.refresh_from_db()
        return job

    def test_a_job_with_its_paperwork_runs_to_closed_in_one_click_a_step(self):
        job = self.clean_job()
        bill = Bill.objects.get(pk=job.invoice_id)
        self.assertEqual(self.gates(self.accounts_client, BILLS, bill), {})
        self.assertEqual(self.do(self.accounts_client, BILLS, bill, 'post').status_code, 200)
        self.assertEqual(self.move(self.owner_client, job, 'close').status_code, 200)

    # ---- 1. lines and posted invoices

    def test_a_line_cannot_be_moved_off_a_posted_invoice(self):
        _, _, bill = self.billed()
        self.do(self.accounts_client, BILLS, bill, 'post', 'no duty proof needed')
        line = bill.lines.first()
        draft = self.accounts_client.post(BILLS, {'customer': self.client_contact.pk}, format='json').json()['id']
        self.refused(self.accounts_client.patch(f'{LINES}{line.pk}/', {'bill': draft}, format='json'), 'moved', 400)
        self.assertEqual(BillLine.objects.get(pk=line.pk).bill_id, bill.pk)

    # ---- 2. cancelling

    def test_whoever_posted_an_invoice_cannot_cancel_it_and_anyone_else_must_say_why(self):
        job, _, bill = self.billed()
        self.do(self.accounts_client, BILLS, bill, 'post')
        self.refused(self.do(self.accounts_client, BILLS, bill, 'cancel', 'changed my mind'), 'poster', 403)
        self.refused(self.do(self.accounts2_client, BILLS, bill, 'cancel'), 'reason')
        self.assertEqual(self.do(self.accounts2_client, BILLS, bill, 'cancel', 'Wrong client').status_code, 200)
        trail = AuditEntry.objects.filter(record_id=str(bill.pk), content_type__model='bill').first()
        self.assertIn('Wrong client', trail.summary)

    def test_a_job_whose_invoice_was_cancelled_can_be_billed_again_and_closed(self):
        job, cost, bill = self.billed()
        self.do(self.accounts_client, BILLS, bill, 'post')
        self.do(self.accounts2_client, BILLS, bill, 'cancel', 'Wrong fee')
        self.refused(self.move(self.owner_client, job, 'close'), 'was cancelled')
        response = self.move(self.coordinator_client, job, 'bill_again')
        self.assertEqual(response.status_code, 200, response.content)
        job.refresh_from_db()
        self.assertNotEqual(job.invoice_id, bill.pk)
        new = Bill.objects.get(pk=job.invoice_id)
        self.assertEqual(new.amount_total, bill.amount_total)
        self.do(self.accounts_client, BILLS, new, 'post')
        self.assertEqual(self.move(self.owner_client, job, 'close').status_code, 200)

    def test_whoever_posted_a_payment_cannot_cancel_it(self):
        made = self.owner_client.post(PAYMENTS, {'customer': self.client_contact.pk, 'amount': '10', 'reference': 'R1'}, format='json')
        url = f'{PAYMENTS}{made.json()["id"]}/transitions/'
        self.owner_client.post(f'{url}post/', format='json')
        self.refused(self.owner_client.post(f'{url}cancel/', {'reason': 'Bounced'}, format='json'), 'poster', 403)
        self.assertEqual(self.accounts_client.post(f'{url}cancel/', {'reason': 'Bounced'}, format='json').status_code, 200)

    # ---- 3. approved costs

    def test_a_cost_billed_above_what_was_approved_needs_the_owner_and_a_reason(self):
        _, _, bill = self.billed()
        line = bill.lines.get(pass_through=True)
        self.accounts_client.patch(f'{LINES}{line.pk}/', {'unit_price': '900000'}, format='json')
        gate = self.gates(self.accounts_client, BILLS, bill)['post']
        self.assertFalse(gate['allowed'])
        self.assertIn('was approved', gate['problems'][0]['text'])
        self.assertEqual(gate['problems'][0]['record'], {'app_label': 'billing', 'model': 'billline', 'id': line.pk})
        self.refused(self.do(self.accounts_client, BILLS, bill, 'post', 'trust me'), 'exception')
        self.refused(self.do(self.owner_client, BILLS, bill, 'post'), 'was approved')
        self.assertEqual(self.do(self.owner_client, BILLS, bill, 'post', 'Penalty agreed by phone').status_code, 200)

    def test_a_cost_typed_onto_an_invoice_with_no_approval_is_caught(self):
        _, _, bill = self.billed()
        self.accounts_client.post(LINES, {'bill': bill.pk, 'description': 'Speed money', 'unit_price': '5', 'pass_through': True}, format='json')
        self.refused(self.do(self.accounts_client, BILLS, bill, 'post'), 'no approved cost')

    # ---- 4. approving a cost

    def test_a_cost_with_no_receipt_is_not_approved_in_one_click(self):
        job = self.make_job()
        cost = self.make_disbursement(job, receipt='', client=self.coordinator_client)
        self.refused(self.do(self.accounts_client, DISBURSEMENTS, cost, 'approve'), 'receipt')
        self.assertEqual(self.do(self.owner_client, DISBURSEMENTS, cost, 'approve', 'Cash at the gate').status_code, 200)

    def test_whoever_changed_the_amount_cannot_approve_it(self):
        job = self.make_job()
        cost = self.make_disbursement(job, client=self.coordinator_client)
        self.owner_client.patch(f'{DISBURSEMENTS}{cost.pk}/', {'amount': '999999'}, format='json')
        self.refused(self.do(self.owner_client, DISBURSEMENTS, cost, 'approve'), 'change the amount', 403)
        self.assertEqual(self.do(self.accounts_client, DISBURSEMENTS, cost, 'approve').status_code, 200)

    # ---- 5. closing

    def test_a_job_does_not_close_over_an_unbilled_cost_and_the_draft_can_take_it(self):
        job, _, bill = self.billed()
        late = self.make_disbursement(job, '700.00', 'other', 'LATE', client=self.coordinator_client, approve_by=self.accounts_client)
        self.assertEqual(self.move(self.coordinator_client, job, 'bill_again').status_code, 200)
        late.refresh_from_db()
        self.assertEqual(late.state, 'billed')
        self.do(self.accounts_client, BILLS, bill, 'post')
        later = self.make_disbursement(job, '50.00', 'other', 'LATER', client=self.coordinator_client, approve_by=self.accounts_client)
        self.refused(self.move(self.coordinator_client, job, 'close'), 'not on the invoice')
        gate = self.gates(self.owner_client, JOBS, job)['close']
        self.assertEqual(gate['problems'][0]['record']['id'], later.pk)

    def test_a_closed_job_takes_no_more_costs(self):
        job = self.clean_job()
        self.do(self.accounts_client, BILLS, Bill.objects.get(pk=job.invoice_id), 'post')
        self.move(self.owner_client, job, 'close')
        response = self.owner_client.post(DISBURSEMENTS, {'job': job.pk, 'kind': 'other', 'amount': '5'}, format='json')
        self.refused(response, 'Closed', 400)

    # ---- 6. dates

    def test_dates_that_have_not_come_or_are_long_gone_or_closed(self):
        def dated(day):
            made = self.accounts_client.post(BILLS, {'customer': self.client_contact.pk, 'issue_date': day}, format='json').json()['id']
            self.accounts_client.post(LINES, {'bill': made, 'description': 'x', 'unit_price': '10'}, format='json')
            return Bill.objects.get(pk=made)

        self.refused(self.do(self.owner_client, BILLS, dated('2031-01-01'), 'post', 'please'), 'hasn’t come')
        old = dated('2019-01-01')
        self.refused(self.do(self.accounts_client, BILLS, old, 'post'), 'more than a year')
        september = dated('2026-09-15')
        made = self.owner_client.post(MONTHS, {'month': '2026-09-01'}, format='json')
        self.assertEqual(made.status_code, 201, made.content)
        self.refused(self.do(self.owner_client, BILLS, september, 'post', 'please'), 'closed up to 30 Sep 2026')
        self.owner_client.patch(f'{MONTHS}{made.json()["id"]}/', {'active': False}, format='json')
        self.assertEqual(self.do(self.accounts_client, BILLS, september, 'post').status_code, 200)

    def test_only_the_owner_closes_months_and_only_finished_ones(self):
        self.assertEqual(self.accounts_client.post(MONTHS, {'month': '2026-09-01'}, format='json').status_code, 403)
        self.refused(self.owner_client.post(MONTHS, {'month': '2026-11-01'}, format='json'), 'has ended', 400)
        self.assertFalse(ClosedMonth.objects.exists())

    # ---- 7. the printed invoice

    def test_a_posted_invoice_keeps_the_name_it_was_issued_to(self):
        _, _, bill = self.billed()
        self.do(self.accounts_client, BILLS, bill, 'post')
        issued = self.owner_client.get(f'{BILLS}{bill.pk}/document/').json()['to']
        Contact.objects.filter(pk=self.client_contact.pk).update(name='Someone Else Ltd', tax_id='999')
        self.assertEqual(self.owner_client.get(f'{BILLS}{bill.pk}/document/').json()['to'], issued)

    # ---- 8. proof at a stage

    def test_a_stage_asks_for_its_proof(self):
        job = self.make_job(bl_number='')
        self.move(self.coordinator_client, job, 'documents_in')
        self.refused(self.move(self.coordinator_client, job, 'file_gd'), 'bill of lading')
        self.owner_client.patch(f'{JOBS}{job.pk}/', {'bl_number': 'MAEU9'}, format='json')
        self.assertEqual(self.move(self.coordinator_client, job, 'file_gd').status_code, 200)
        self.move(self.coordinator_client, job, 'assess')
        self.refused(self.move(self.coordinator_client, job, 'pay_duty'), 'customs duty')

    def test_a_company_without_containers_is_not_asked_for_shipping_papers(self):
        Workspace.objects.create(name='A workshop', pack='jobs', words={'off': ['clearance.container']})
        forget()
        self.addCleanup(forget)
        job = self.make_job(bl_number='')
        for name in ('documents_in', 'file_gd', 'assess', 'pay_duty'):
            response = self.move(self.owner_client, job, name)
            self.assertEqual(response.status_code, 200, (name, response.content))
