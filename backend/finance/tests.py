"""Money going out, the accounts it moves, and a month reconciled to zero."""
from decimal import Decimal

from django.db import DatabaseError, transaction
from django.test import TestCase

from billing.models import Payment
from billing.testing import BillingWorld, PAYMENTS
from core.models import Contact
from foundation.test_roles import member_of

from .models import MoneyAccount, Reconciliation, StatementLine, SupplierBill

API = '/api/data/finance/'
D = '2026-10-10'


class MoneyWorld(BillingWorld):
    def build_money(self):
        self.build_world()
        self.clerk, self.clerk_client = member_of('Accounts', 'accounts')
        self.clerk2, self.clerk2_client = member_of('Accounts', 'accounts-2')
        self.bank = MoneyAccount.objects.create(name='Bank', opening_balance=Decimal('10000'), opening_date='2026-10-01')
        self.supplier = Contact.objects.create(name='Supplier (test)', type='company', is_vendor=True)
        self.rent = self.new('expensetype', {'name': 'Rent'})

    def new(self, model, data, client=None, expect=201):
        response = (client or self.clerk_client).post(f'{API}{model}/', data, format='json')
        self.assertEqual(response.status_code, expect, response.content)
        return response.json().get('id')

    def step(self, model, pk, name, client=None, expect=200, reason=None):
        body = {'reason': reason} if reason else {}
        response = (client or self.clerk_client).post(f'{API}{model}/{pk}/transitions/{name}/', body, format='json')
        self.assertEqual(response.status_code, expect, response.content)
        return response

    def approved(self, model, data):
        pk = self.new(model, data)
        self.step(model, pk, 'submit')
        self.step(model, pk, 'approve', client=self.clerk2_client)
        return pk

    def supplier_bill(self, ref='INV-1', **values):
        return {
            'supplier': self.supplier.pk, 'supplier_reference': ref, 'expense_type': self.rent, 'bill_date': D,
            'amount': '1000.00', 'sales_tax': '150.00', **values,
        }

    def pay(self, bill, amount, withheld='0', ref='T1'):
        return {
            'supplier_bill': bill, 'paid_from': self.bank.pk, 'payment_date': D, 'amount': amount,
            'tax_withheld': withheld, 'reference': ref,
        }

    def balance(self):
        return Decimal(self.manager_client.get(f'{API}moneyaccount/{self.bank.pk}/').json()['values']['balance'])


class SupplierTests(MoneyWorld, TestCase):
    def setUp(self):
        self.build_money()

    def test_whoever_records_a_bill_cannot_approve_it(self):
        pk = self.new('supplierbill', self.supplier_bill())
        self.step('supplierbill', pk, 'submit')
        refused = self.step('supplierbill', pk, 'approve', expect=403)
        self.assertContains(refused, 'someone else', status_code=403)
        self.step('supplierbill', pk, 'approve', client=self.clerk2_client)
        self.assertEqual(SupplierBill.objects.get(pk=pk).amount_total, Decimal('1150.00'))

    def test_paying_with_tax_withheld_settles_the_bill_and_only_the_money_leaves_the_bank(self):
        bill = self.approved('supplierbill', self.supplier_bill())
        payment = self.approved('supplierpayment', self.pay(bill, '1100.00', '50.00'))
        record = SupplierBill.objects.get(pk=bill)
        self.assertEqual((record.amount_paid, record.amount_withheld, record.balance_value),
                         (Decimal('1100.00'), Decimal('50.00'), Decimal('0.00')))
        self.assertEqual(self.balance(), Decimal('8900.00'))
        # Whoever recorded it can't undo it alone.
        self.step('supplierpayment', payment, 'reverse', expect=403, reason='Wrong account')
        self.step('supplierpayment', payment, 'reverse', client=self.clerk2_client, reason='Wrong account')
        self.assertEqual(SupplierBill.objects.get(pk=bill).balance_value, Decimal('1150.00'))
        self.assertEqual(self.balance(), Decimal('10000.00'))

    def test_a_bill_is_not_paid_beyond_what_it_asks_nor_cancelled_while_paid(self):
        bill = self.approved('supplierbill', self.supplier_bill())
        over = self.new('supplierpayment', self.pay(bill, '1200.00'))
        self.step('supplierpayment', over, 'submit', expect=409)
        self.approved('supplierpayment', self.pay(bill, '100.00', ref='T2'))
        self.step('supplierbill', bill, 'reverse', client=self.clerk2_client, expect=409, reason='x')

    def test_their_invoice_number_is_recorded_once_and_approved_documents_are_locked(self):
        bill = self.approved('supplierbill', self.supplier_bill())
        self.new('supplierbill', self.supplier_bill(), expect=400)
        with self.assertRaises(DatabaseError), transaction.atomic():
            SupplierBill.objects.filter(pk=bill).update(amount=Decimal('1'))

    def test_others_cannot_see_or_record_money_going_out(self):
        for client in (self.officer_client, self.recovery_client):
            # What a role has no grant on isn't there for it at all.
            self.assertEqual(client.get(f'{API}supplierbill/').status_code, 404)
            self.assertEqual(client.post(f'{API}expense/', {}, format='json').status_code, 404)
        # A cashier names the account money went into, without reading what it holds.
        self.assertEqual(self.cashier_client.get(f'{API}supplierbill/').status_code, 200)
        row = self.cashier_client.get(f'{API}moneyaccount/{self.bank.pk}/').json()['values']
        self.assertNotIn('balance', row)
        self.assertNotIn('opening_balance', row)


class ReconciliationTests(MoneyWorld, TestCase):
    def setUp(self):
        self.build_money()

    def test_a_months_statement_reconciles_to_zero_and_is_then_final(self):
        customer = self.customer()
        self.make_bill(customer, '1000.00', issue='2026-09-01')
        received = self.make_payment(customer, '900.00', 'IN-1', date=D, post=False)
        response = self.cashier_client.patch(f'{PAYMENTS}{received.pk}/', {'tax_withheld': '100.00'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.cashier_client.post(f'{PAYMENTS}{received.pk}/transitions/post/').status_code, 200)
        self.assertEqual(Payment.objects.get(pk=received.pk).received_in, self.bank)
        self.approved('expense', {
            'expense_type': self.rent, 'paid_from': self.bank.pk, 'expense_date': D, 'amount': '400.00', 'reference': 'CHQ-9'
        })
        self.assertEqual(self.balance(), Decimal('10500.00'))

        for line in [
            {'line_date': '2026-10-11', 'description': 'Deposit', 'money_in': '900.00'},
            {'line_date': '2026-10-12', 'description': 'Cheque', 'money_out': '400.00'},
            {'line_date': '2026-10-31', 'description': 'Bank charges', 'money_out': '25.00'},
        ]:
            self.new('statementline', {'account': self.bank.pk, **line})
        check = self.new('reconciliation', {'account': self.bank.pk, 'statement_date': '2026-10-31', 'statement_balance': '10475.00'})
        self.step('reconciliation', check, 'match')
        record = Reconciliation.objects.get(pk=check)
        self.assertEqual((record.unmatched_lines, record.difference), (1, Decimal('-25.00')))
        self.step('reconciliation', check, 'finish', expect=409)

        charges = self.approved('expense', {
            'expense_type': self.rent, 'paid_from': self.bank.pk, 'expense_date': '2026-10-31', 'amount': '25.00'
        })
        self.step('reconciliation', check, 'match')
        self.step('reconciliation', check, 'finish')
        record.refresh_from_db()
        self.assertEqual((record.state, record.difference), ('done', Decimal('0.00')))

        line = StatementLine.objects.get(expense=charges)
        self.assertEqual(self.clerk_client.patch(f'{API}statementline/{line.pk}/', {'expense': None}, format='json').status_code, 400)
        self.step('expense', charges, 'reverse', client=self.clerk2_client, expect=409, reason='x')
        refused = self.manager_client.post(f'{PAYMENTS}{received.pk}/transitions/cancel/', {'reason': 'x'}, format='json')
        self.assertEqual(refused.status_code, 409, refused.content)

    def test_a_line_takes_only_an_entry_of_the_same_amount(self):
        expense = self.approved('expense', {
            'expense_type': self.rent, 'paid_from': self.bank.pk, 'expense_date': D, 'amount': '400.00'
        })
        self.new('statementline', {
            'account': self.bank.pk, 'line_date': D, 'description': 'x', 'money_out': '300.00', 'expense': expense
        }, expect=400)

    def test_a_statement_can_be_imported_from_a_sheet(self):
        response = self.clerk_client.post(f'{API}statementline/import/', {
            'columns': ['Account', 'Date', 'Description', 'Money in', 'Money out'],
            'rows': [['Bank', '2026-10-05', 'Deposit', '500', ''], ['Bank', '2026-10-06', 'Fee', '', '20']],
            'commit': True,
        }, format='json')
        self.assertEqual(response.status_code, 201, response.json().get('results', response.content))
        self.assertEqual(StatementLine.objects.count(), 2, response.content)
