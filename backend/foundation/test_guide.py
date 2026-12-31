from django.apps import apps
from django.test import TestCase

from billing.models import Bill
from catalog.models import Product
from core.models import Branch, Contact

from .guide import BILL_PARTS, declaration
from .packs import PACKS, forget
from .test_packs import client_for


class GuideTests(TestCase):
    def setUp(self):
        forget()
        self.addCleanup(forget)
        self.owner, self.client_ = client_for('owner', 'Manager')

    def set_up(self, **data):
        response = self.client_.post('/api/workspace/', {'name': 'Kernel & Co', **data}, format='json')
        self.assertEqual(response.status_code, 201, response.content)

    def steps(self, client=None):
        return {f"{s['app_label']}.{s['model']}": s for s in (client or self.client_).get('/api/guide/').json()['steps']}

    def test_there_is_no_guide_before_there_is_a_company(self):
        self.assertEqual(self.client_.get('/api/guide/').json(), {'company': '', 'steps': []})

    def test_a_shop_is_walked_from_its_branches_to_its_first_bill_with_nothing_filled_in(self):
        self.set_up(pack='trading')
        steps = self.steps()
        self.assertEqual(
            list(steps),
            ['core.branch', 'core.business', 'catalog.product', 'stock.stockmove', 'core.staff', 'core.contact', 'billing.bill'],
        )
        self.assertFalse(any(step['done'] or step['count'] or step['named'] for step in steps.values()))
        self.assertEqual(steps['core.branch']['ask'], 'Where does Kernel & Co work from?')

    def test_a_step_is_done_by_its_records_and_only_the_ones_that_count(self):
        self.set_up(pack='trading')
        Branch.objects.create(name='Saddar')
        Product.objects.create(name='Pine nuts', unit='kg')
        customer = Contact.objects.create(name='Supplier only')
        steps = self.steps()
        self.assertEqual((steps['core.branch']['done'], steps['core.branch']['named']), (True, ['Saddar']))
        self.assertEqual(steps['stock.stockmove']['each']['rows'][0]['hint'], 'kilogram')
        self.assertEqual(steps['stock.stockmove']['per']['rows'][0]['display'], 'Saddar')
        self.assertFalse(steps['core.contact']['done'])
        customer.is_customer = True
        customer.save()
        Bill.objects.create(customer=customer)
        steps = self.steps()
        self.assertTrue(steps['core.contact']['done'])
        self.assertFalse(steps['billing.bill']['done'])  # a draft is not a first bill

    def test_a_warehouse_that_rents_space_gets_recurring_steps_and_can_add_stock(self):
        self.set_up(pack='recurring', noun='account')
        steps = self.steps()
        self.assertEqual(steps['recurring.subscription']['title'], 'Open your first account')
        self.assertIn('recurring.plan', steps)
        self.assertNotIn('stock.stockmove', steps)
        self.assertEqual(self.client_.patch('/api/workspace/', {'also': ['trading']}, format='json').status_code, 200)
        self.assertIn('stock.stockmove', self.steps())
        self.assertIn('recurring.subscription', self.steps())

    def test_every_answer_goes_on_the_example_bill_as_a_field_that_was_asked_for(self):
        for pack in PACKS.values():
            for label in pack.get('guide', ()):
                spec = declaration(apps.get_model(label))
                if not spec.get('ask'):
                    continue
                bill = dict(spec['bill'])
                self.assertIn(bill.pop('part'), BILL_PARTS, label)
                self.assertLessEqual(set(bill.values()), set(spec['quick']), label)
        self.set_up(pack='trading')
        steps = self.steps()
        self.assertEqual(steps['catalog.product']['bill']['price'], 'sales_price')
        self.assertIsNone(steps['billing.bill']['bill'])

    def test_what_was_taken_back_off_a_step_no_longer_counts(self):
        self.set_up(pack='trading')
        branch = Branch.objects.create(name='Saddar')
        product = Product.objects.create(name='Pine nuts', unit='kg')
        for record, url in ((branch, 'core/branch'), (product, 'catalog/product')):
            response = self.client_.patch(f'/api/data/{url}/{record.pk}/', {'active': False}, format='json')
            self.assertEqual(response.status_code, 200, response.content)
        steps = self.steps()
        self.assertFalse(steps['core.branch']['done'])
        self.assertEqual(steps['catalog.product']['named'], [])
        self.assertEqual(steps['stock.stockmove']['each']['rows'], [])
        self.assertEqual(steps['stock.stockmove']['per']['rows'], [])
        self.assertEqual(steps['core.contact']['tab'], 'Customers')

    def test_only_someone_who_may_set_the_company_up_is_guided(self):
        self.set_up(pack='trading')
        _, seller = client_for('seller', 'Salesperson')
        self.assertEqual(self.steps(seller), {})
