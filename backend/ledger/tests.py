"""Every posted document writes a balanced journal, and the statements read true from it."""
from decimal import Decimal

from django.db import DatabaseError, transaction
from django.db.models import Sum
from django.test import TestCase

from billing.testing import PAYMENTS
from core.models import TaxRate
from foundation.workflow import transitioned
from finance.tests import MoneyWorld

from . import posting
from .models import Account, JournalEntry, JournalLine

API = '/api/data/ledger/'


def balance(key):
    found = JournalLine.objects.filter(account__system_key=key, entry__state='posted').aggregate(d=Sum('debit'), c=Sum('credit'))
    return (found['d'] or Decimal('0')) - (found['c'] or Decimal('0'))


class LedgerTests(MoneyWorld, TestCase):
    def setUp(self):
        self.build_money()

    def assert_balanced(self):
        total = JournalLine.objects.filter(entry__state='posted').aggregate(d=Sum('debit'), c=Sum('credit'))
        self.assertEqual(total['d'], total['c'])

    def book_of(self, **link):
        account = Account.objects.get(**link)
        found = account.lines.filter(entry__state='posted').aggregate(d=Sum('debit'), c=Sum('credit'))
        return found['d'] - found['c']

    def report(self, kind, client=None, **values):
        client = client or self.clerk_client
        response = client.post(f'{API}report/', {'kind': kind, 'date_to': '2026-11-30', 'date_from': '2026-09-01', **values}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        sheet = client.get(f'{API}report/{response.json()["id"]}/document/')
        self.assertEqual(sheet.status_code, 200, sheet.content)
        return sheet.json()

    def totals(self, sheet):
        return {t['label']: Decimal(t['value']) for t in sheet['totals']}

    def month(self):
        """A sale part paid with tax withheld and part credited, a supplier bill paid, and an expense."""
        rate = TaxRate.objects.create(name='10%', percent=Decimal('10'), kind='goods')
        self.buyer = self.customer()
        bill = self.make_bill(self.buyer, '1000.00', issue='2026-09-01', post=False)
        line = bill.lines.get()
        line.tax_rate = rate
        line.save()
        bill.recalculate(self.ctx())
        self.assertEqual(self.officer_client.post(f'/api/data/billing/bill/{bill.pk}/transitions/post/').status_code, 200)
        bill.refresh_from_db()
        payment = self.make_payment(self.buyer, '800.00', 'IN-1', date='2026-10-05', post=False)
        self.cashier_client.patch(f'{PAYMENTS}{payment.pk}/', {'tax_withheld': '50.00'}, format='json')
        self.assertEqual(self.cashier_client.post(f'{PAYMENTS}{payment.pk}/transitions/post/').status_code, 200)
        note = self.make_adjustment(bill, '110.00', kind='credit')
        self.assertEqual(self.transition(self.manager_client, '/api/data/billing/adjustment/', note, 'approve').status_code, 200)
        supplied = self.approved('supplierbill', self.supplier_bill())
        self.approved('supplierpayment', self.pay(supplied, '1100.00', '50.00'))
        self.approved('expense', {'expense_type': self.rent, 'paid_from': self.bank.pk, 'expense_date': '2026-10-10', 'amount': '200.00'})
        return bill

    def ctx(self):
        from foundation import actions

        return actions.Context(self.manager)

    def test_each_document_writes_its_balanced_entry(self):
        self.month()
        self.assert_balanced()
        self.assertEqual(balance('receivable'), Decimal('140.00'))  # 1100 − 850 − 110
        self.assertEqual(balance('sales'), Decimal('-1000.00'))
        self.assertEqual(balance('sales_tax'), Decimal('-90.00'))
        self.assertEqual(balance('payable'), Decimal('0.00'))
        self.assertEqual(balance('tax_withheld'), Decimal('-50.00'))
        self.assertEqual(balance('input_tax'), Decimal('150.00'))
        # The ledger's bank agrees with the account's own balance.
        self.assertEqual(self.book_of(money_account=self.bank), self.balance())
        before = JournalEntry.objects.count()
        self.assertEqual(posting.backfill(), 0)
        self.assertEqual(JournalEntry.objects.count(), before)

    def test_the_statements_agree_with_each_other(self):
        self.month()
        trial = self.totals(self.report('trial_balance'))
        self.assertEqual(trial['Total debits'], trial['Total credits'])
        profit = self.totals(self.report('profit_loss'))
        self.assertEqual((profit['Income'], profit['Expenses'], profit['Profit']),
                         (Decimal('900.00'), Decimal('1200.00'), Decimal('-300.00')))
        sheet = self.totals(self.report('balance_sheet'))
        self.assertEqual(sheet['Total you have'], sheet['Owed plus equity'])
        tax = self.report('tax_summary')
        self.assertEqual(self.totals(tax)['Sales tax charged less paid'], Decimal('-60.00'))
        mine = self.report('customer_statement', contact=self.buyer.pk)
        self.assertEqual(self.totals(mine)['Balance owed'], Decimal('140.00'))
        self.assertEqual(mine['to']['name'], self.buyer.name)

    def test_cancelling_writes_the_reversal_and_a_posted_entry_is_locked(self):
        expense = self.approved('expense', {
            'expense_type': self.rent, 'paid_from': self.bank.pk, 'expense_date': '2026-10-10', 'amount': '200.00'
        })
        entry = JournalEntry.objects.get(source='finance.expense', source_id=expense)
        with self.assertRaises(DatabaseError), transaction.atomic():
            JournalEntry.objects.filter(pk=entry.pk).update(memo='x')
        with self.assertRaises(DatabaseError), transaction.atomic():
            entry.lines.update(debit=Decimal('1'))
        self.step('expense', expense, 'reverse', client=self.clerk2_client, reason='Twice')
        self.assertEqual(self.book_of(expense_type=self.rent), Decimal('0.00'))
        self.assertEqual(self.book_of(money_account=self.bank), Decimal('10000.00'))

    def test_history_is_posted_once(self):
        transitioned.disconnect(dispatch_uid='ledger_post')
        self.addCleanup(transitioned.connect, posting.on_transition, dispatch_uid='ledger_post')
        self.month()
        self.assertEqual(balance('receivable'), Decimal('0'))
        self.assertEqual(posting.backfill(), 6)  # the opening balance was already there
        self.assertEqual(posting.backfill(), 0)
        self.assertEqual(balance('receivable'), Decimal('140.00'))
        self.assert_balanced()

    def test_a_journal_by_hand_must_balance_and_be_posted_by_someone_else(self):
        cash = self.clerk_client.post(f'{API}account/', {'code': '9001', 'name': 'A', 'kind': 'asset'}, format='json').json()['id']
        other = self.clerk_client.post(f'{API}account/', {'code': '9002', 'name': 'B', 'kind': 'equity'}, format='json').json()['id']
        entry = self.clerk_client.post(f'{API}journalentry/', {'memo': 'Capital', 'entry_date': '2026-10-10'}, format='json').json()['id']
        line = lambda **v: self.clerk_client.post(f'{API}journalline/', {'entry': entry, **v}, format='json')
        self.assertEqual(line(account=cash, debit='500.00').status_code, 201)
        self.step_entry(entry, 'submit', 409)
        self.assertEqual(line(account=other, credit='500.00').status_code, 201)
        self.step_entry(entry, 'submit', 200)
        self.step_entry(entry, 'approve', 403)
        self.step_entry(entry, 'approve', 200, self.clerk2_client)
        self.assertNotEqual(line(account=other, credit='1.00').status_code, 201)
        self.step_entry(entry, 'reverse', 200, self.clerk2_client, 'Wrong')
        self.step_entry(entry, 'reverse', 409, self.clerk2_client, 'Again')
        self.assert_balanced()

    def step_entry(self, pk, name, expect, client=None, reason=None):
        response = (client or self.clerk_client).post(
            f'{API}journalentry/{pk}/transitions/{name}/', {'reason': reason} if reason else {}, format='json'
        )
        self.assertEqual(response.status_code, expect, response.content)

    def test_others_cannot_read_the_books(self):
        for client in (self.cashier_client, self.officer_client, self.recovery_client):
            for model in ('account', 'journalentry', 'report'):
                self.assertEqual(client.get(f'{API}{model}/').status_code, 404)
