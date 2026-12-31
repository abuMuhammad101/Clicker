"""The menu's sections and order, and columns held back until something uses them."""
from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from catalog.models import Product
from core.models import Contact
from schema.engine import is_exposed


class MenuTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('boss', 'boss@example.com', 'x-test-only-1')
        self.client_ = APIClient()
        self.client_.force_login(self.user)

    def menu(self):
        return self.client_.get('/api/registry/').json()['menu']

    def lists(self, key):
        return next([m['model'] for m in s['models']] for s in self.menu() if s['key'] == key)

    def test_sections_follow_the_way_work_moves(self):
        keys = [s['key'] for s in self.menu() if s['key'] != 'workflowlab']
        self.assertEqual(keys, ['contacts', 'products', 'jobs', 'recurring', 'spaces', 'sales', 'money', 'accounting', 'setup'])

    def test_lists_follow_their_declared_order(self):
        self.assertEqual(self.lists('sales'), ['bill', 'payment', 'adjustment'])
        self.assertEqual(self.lists('products'), ['product', 'stocklevel', 'stockmove'])
        self.assertEqual(self.lists('setup'), ['staff', 'branch', 'business', 'taxrate', 'closedmonth'])

    def test_every_listed_model_says_where_it_sits(self):
        unplaced = [
            model._meta.label for model in apps.get_models()
            if model._meta.app_label != 'workflowlab' and is_exposed(model)
            and getattr(model.Schema, 'nav', True) and not getattr(model.Schema, 'menu', None)
        ]
        self.assertEqual(unplaced, [])

    def test_a_fixed_reference_list_is_not_in_the_menu(self):
        self.assertNotIn('country', [m['model'] for s in self.menu() for m in s['models']])

    def test_someone_with_no_grants_has_an_empty_menu(self):
        client = APIClient()
        client.force_login(get_user_model().objects.create_user('nobody', password='x-test-only-1'))
        self.assertEqual(client.get('/api/registry/').json()['menu'], [])


class UnusedColumnTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_superuser('boss', 'boss@example.com', 'x-test-only-1')
        self.client_ = APIClient()
        self.client_.force_login(user)

    def schema(self):
        return self.client_.get('/api/schema/catalog/product/').json()

    def view_groups(self):
        views = self.client_.get('/api/views/catalog/product/').json()['views']
        return [v['state'].get('group_by') for v in views]

    def test_the_supplier_column_appears_with_the_first_supplier(self):
        Product.objects.create(name='Dates', sku='D1')
        schema = self.schema()
        self.assertNotIn('supplier', schema['list']['columns'])
        self.assertIn('supplier', schema['fields'])  # still on the form, and can be switched on
        self.assertNotIn('supplier', self.view_groups())

        supplier = Contact.objects.create(name='Grower', type='company', is_vendor=True)
        Product.objects.create(name='Nuts', sku='N1', supplier=supplier)
        self.assertIn('supplier', self.schema()['list']['columns'])
        self.assertIn('supplier', self.view_groups())
