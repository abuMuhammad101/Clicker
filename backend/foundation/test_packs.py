"""
Choosing a pack: once, by someone who may run everything, and after that the
other packs' apps are not here at all. Each test proves a denial.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from foundation.models import AuditEntry, Workspace
from foundation.packs import forget, running_pack
from foundation.roles import CLERK, MANAGER, seed_roles

User = get_user_model()


def client_for(username, *roles, superuser=False):
    maker = User.objects.create_superuser if superuser else User.objects.create_user
    user = maker(username, password='not-a-real-password-1')
    for role in roles:
        user.groups.add(Group.objects.get_or_create(name=role)[0])
    client = APIClient()
    client.force_login(user)
    return user, client


class PackSetupTests(TestCase):
    def setUp(self):
        forget()
        # Another test's chosen pack must never outlive its rolled-back transaction.
        self.addCleanup(forget)
        self.addCleanup(seed_roles)
        self.manager, self.manager_client = client_for('manager', MANAGER)

    def choose(self, client=None, **data):
        return (client or self.manager_client).post('/api/workspace/', data, format='json')

    def test_a_fresh_company_needs_setting_up_and_lists_the_packs(self):
        body = self.manager_client.get('/api/workspace/').json()
        self.assertTrue(body['needs_setup'])
        self.assertTrue(body['can_set_up'])
        self.assertEqual([p['key'] for p in body['packs']], ['jobs', 'recurring', 'general', 'trading', 'spaces', 'spend'])
        self.assertNotIn('journey', body['packs'][0])

    def test_the_preview_names_only_the_packs_own_lists_home_first(self):
        jobs = self.manager_client.get('/api/workspace/').json()['packs'][0]
        models = [part['model'] for part in jobs['parts']]
        self.assertEqual(models[0], 'clearance.job')
        self.assertTrue(all(model.startswith('clearance.') for model in models))
        self.assertIn('Owner', jobs['roles'])
        self.assertNotIn('parts', self.manager_client.get('/api/workspace/').json()['packs'][5])

    def test_choosing_a_pack_sets_the_company_up_and_audits_it(self):
        response = self.choose(name='Harbour Gate', pack='jobs')
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual((body['name'], body['pack'], body['needs_setup']), ('Harbour Gate', 'jobs', False))
        self.assertEqual(body['home'], '/clearance/job')
        self.assertEqual(running_pack(), 'jobs')
        entry = AuditEntry.objects.get(record_id='1', summary='Set up as Jobs and projects')
        self.assertEqual(entry.actor, self.manager)
        # The person who chose it holds the pack's top role.
        self.assertTrue(self.manager.groups.filter(name='Owner').exists())

    def test_after_choosing_another_packs_models_are_not_here(self):
        self.choose(name='Harbour Gate', pack='jobs')
        self.assertEqual(self.manager_client.get('/api/schema/water/connection/').status_code, 404)
        self.assertEqual(self.manager_client.get('/api/data/water/recoverycase/').status_code, 404)
        apps = {entry['app_label'] for entry in self.manager_client.get('/api/registry/').json()['apps']}
        self.assertIn('clearance', apps)
        self.assertNotIn('water', apps)

    def test_a_shared_record_does_not_mention_another_packs_models(self):
        self.choose(name='Harbour Gate', pack='jobs')
        _, admin = client_for('root', superuser=True)
        fields = admin.get('/api/schema/core/contact/').json()['fields']
        self.assertNotIn('open_recovery_cases', fields)
        schema = admin.get('/api/schema/core/contact/').json()
        related = [entry['target']['model'] for entry in schema['related_lists']]
        self.assertIn('bill', related)
        self.assertNotIn('Open recovery cases', [s['label'] for s in schema['list']['summaries']])
        self.assertNotIn('Open recovery cases', [s['label'] for s in schema['record_summaries']])
        self.assertNotIn('recoverycase', related)

    def test_a_pack_is_chosen_only_once(self):
        self.choose(name='Harbour Gate', pack='jobs')
        response = self.choose(name='Other', pack='recurring')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Workspace.objects.get().pack, 'jobs')

    def test_someone_without_a_top_role_cannot_set_the_company_up(self):
        _, clerk = client_for('clerk', CLERK)
        self.assertFalse(clerk.get('/api/workspace/').json()['can_set_up'])
        self.assertEqual(self.choose(clerk, name='Mine', pack='jobs').status_code, 403)
        self.assertFalse(Workspace.objects.exists())

    def test_a_pack_that_is_not_ready_is_refused(self):
        response = self.choose(name='Shop', pack='spend')
        self.assertEqual(response.status_code, 400)
        self.assertIn('pack', response.json())
        self.assertEqual(self.choose(name='Shop', pack='nonsense').status_code, 400)

    def test_a_name_is_needed_and_nothing_else_is_accepted(self):
        self.assertIn('name', self.choose(name='  ', pack='jobs').json())
        response = self.choose(name='Shop', pack='jobs', chosen_by=1)
        self.assertEqual(response.status_code, 400)
        self.assertIn('chosen_by', response.json())
        self.assertFalse(Workspace.objects.exists())

    @override_settings(CLICKER_JOURNEY='water')
    def test_a_pack_fixed_by_the_server_cannot_be_chosen_here(self):
        body = self.manager_client.get('/api/workspace/').json()
        self.assertEqual(body['pack'], 'recurring')
        self.assertFalse(body['can_set_up'])
        self.assertEqual(self.choose(name='Board', pack='jobs').status_code, 409)

    def test_signed_out_is_401(self):
        self.assertEqual(APIClient().get('/api/workspace/').status_code, 401)
        self.assertEqual(APIClient().post('/api/workspace/', {}, format='json').status_code, 401)


class OwnWordsTests(TestCase):
    """The company's own words reach every name a person reads; only the pack's options are accepted."""

    def setUp(self):
        forget()
        self.addCleanup(forget)
        self.addCleanup(seed_roles)
        self.manager, self.client_ = client_for('manager', MANAGER)

    def setup(self, **extra):
        return self.client_.post('/api/workspace/', {'name': 'Harbour Gate', 'pack': 'jobs', **extra}, format='json')

    def test_the_chosen_noun_renames_the_model_everywhere(self):
        self.assertEqual(self.setup(noun='project').status_code, 201)
        registry = self.client_.get('/api/registry/').json()['apps']
        clearance = next(app for app in registry if app['app_label'] == 'clearance')
        self.assertEqual(clearance['label'], 'Operations')
        job = next(m for m in clearance['models'] if m['model'] == 'job')
        self.assertEqual((job['label'], job['label_singular']), ('Projects', 'Project'))
        schema = self.client_.get('/api/schema/clearance/job/').json()
        self.assertEqual((schema['verbose_name'], schema['verbose_name_plural']), ('project', 'projects'))
        labels = [t['label'] for t in schema['workflow']['transitions']]
        self.assertIn('Close project', labels)
        self.assertNotIn('Close job', labels)
        self.assertIn('Open projects', [s['label'] for s in schema['list']['summaries']])
        views = [v['label'] for v in self.client_.get('/api/views/clearance/job/').json()['views']]
        self.assertIn('Projects by stage', views)

    def test_steps_can_be_renamed_and_read_back_everywhere(self):
        self.setup()
        response = self.client_.patch('/api/workspace/', {'states': {'booked': 'Received'}}, format='json')
        self.assertEqual(response.status_code, 200)
        schema = self.client_.get('/api/schema/clearance/job/').json()
        self.assertIn('Received', [s['label'] for s in schema['workflow']['states']])
        self.assertIn('Received', [c['label'] for c in schema['fields']['state']['choices']])
        self.assertTrue(AuditEntry.objects.filter(summary='Changed the company’s words').exists())

    def test_a_part_switched_off_is_not_here(self):
        self.setup(off=['clearance.container'])
        self.assertEqual(self.client_.get('/api/schema/clearance/container/').status_code, 404)
        self.assertEqual(self.client_.get('/api/schema/clearance/job/').status_code, 200)
        self.client_.patch('/api/workspace/', {'off': []}, format='json')
        self.assertEqual(self.client_.get('/api/schema/clearance/container/').status_code, 200)

    def test_a_pack_reads_neutral_once_its_industry_parts_are_off(self):
        from django.db import transaction

        from clearance.models import Job
        from foundation.numbering import next_number

        self.setup(noun='project', off=['clearance.container'])
        schema = self.client_.get('/api/schema/clearance/job/').json()
        self.assertNotIn('The consignment', [g['label'] for g in schema['groups']])
        self.assertNotIn('bl_number', schema['fields'])
        self.assertNotIn('bl_number', schema['list']['search_fields'])
        self.assertEqual(schema['fields']['goods']['label'], 'Description')
        views = [v['label'] for v in self.client_.get('/api/views/clearance/job/').json()['views']]
        self.assertNotIn('Demurrage at risk', views)
        self.assertIn('Projects by stage', views)
        registry = self.client_.get('/api/registry/').json()['apps']
        job = next(m for app in registry for m in app['models'] if m['model'] == 'job')
        self.assertEqual(job['icon'], 'briefcase')
        with transaction.atomic():
            self.assertTrue(next_number(Job).startswith('PRJ-'))

    def test_roles_read_neutral_with_containers_off_and_keep_their_keys(self):
        self.setup(off=['clearance.container'])
        choices = self.client_.get('/api/schema/core/staff/').json()['fields']['role']['choices']
        self.assertIn({'value': 'Field agent', 'label': 'Field staff'}, [{k: c[k] for k in ('value', 'label')} for c in choices])
        self.client_.patch('/api/workspace/', {'off': []}, format='json')
        choices = self.client_.get('/api/schema/core/staff/').json()['fields']['role']['choices']
        self.assertIn('Field agent', [c['label'] for c in choices])

    def test_the_whole_pack_speaks_generically_with_containers_off(self):
        self.setup(noun='project', off=['clearance.container'], states={'booked': 'New'})
        schema = self.client_.get('/api/schema/clearance/job/').json()
        states = {s['value']: s['label'] for s in schema['workflow']['states']}
        self.assertEqual((states['booked'], states['gd_filed'], states['gate_out']), ('New', 'Planned', 'Delivered'))
        actions = [t['label'] for t in schema['workflow']['transitions']]
        self.assertIn('Plan', actions)
        self.assertNotIn('File GD', actions)
        phrases = ' '.join(t.get('phrase') or '' for t in schema['workflow']['transitions'])
        self.assertNotIn('GD', phrases)
        self.assertIn('Costs', [r['label'] for r in schema['related_lists']])
        kinds = self.client_.get('/api/schema/clearance/disbursement/').json()['fields']['kind']['choices']
        self.assertIn('Government fees', [c['label'] for c in kinds])
        registry = self.client_.get('/api/registry/').json()['apps']
        self.assertIn('Costs', [m['label'] for app in registry for m in app['models']])
        cost = self.client_.get('/api/schema/clearance/disbursement/').json()
        self.assertEqual(cost['fields']['job']['label'], 'Project')

    def test_with_containers_on_the_clearing_words_stay(self):
        self.setup(noun='job')
        schema = self.client_.get('/api/schema/clearance/job/').json()
        self.assertIn('File GD', [t['label'] for t in schema['workflow']['transitions']])
        self.assertIn('GD filed', [s['label'] for s in schema['workflow']['states']])

    def test_with_containers_on_the_consignment_stays(self):
        self.setup(noun='job')
        schema = self.client_.get('/api/schema/clearance/job/').json()
        self.assertIn('The consignment', [g['label'] for g in schema['groups']])
        views = [v['label'] for v in self.client_.get('/api/views/clearance/job/').json()['views']]
        self.assertIn('Demurrage at risk', views)

    def test_only_the_packs_own_options_are_accepted(self):
        self.assertIn('noun', self.setup(noun='widget').json())
        self.assertIn('off', self.setup(off=['clearance.job']).json())
        self.assertFalse(Workspace.objects.exists())
        self.setup()
        self.assertIn('states', self.client_.patch('/api/workspace/', {'states': {'nope': 'X'}}, format='json').json())
        self.assertIn('states', self.client_.patch('/api/workspace/', {'states': {'booked': ''}}, format='json').json())
        self.assertIn('pack', self.client_.patch('/api/workspace/', {'pack': 'recurring'}, format='json').json())

    def test_someone_without_a_top_role_cannot_change_the_words(self):
        self.setup()
        _, clerk = client_for('clerk', CLERK)
        self.assertEqual(clerk.patch('/api/workspace/', {'noun': 'case'}, format='json').status_code, 403)

    def test_words_cannot_be_changed_before_setup(self):
        self.assertEqual(self.client_.patch('/api/workspace/', {'noun': 'case'}, format='json').status_code, 409)


def _read_by_a_person(node):
    """The labels and sentences in a schema, leaving out keys and field names."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ('label', 'help_text', 'description'):
                yield str(value)
            elif isinstance(value, (dict, list)):
                yield from _read_by_a_person(value)
    elif isinstance(node, list):
        for value in node:
            yield from _read_by_a_person(value)


class AnyBusinessTests(TestCase):
    """A business that fits no industry pack, one that fits a pack born elsewhere, and one that needs two."""

    def setUp(self):
        forget()
        self.addCleanup(forget)
        self.addCleanup(seed_roles)
        self.manager, self.client_ = client_for('manager', MANAGER)

    def setup(self, **data):
        return self.client_.post('/api/workspace/', {'name': 'Bright Academy', **data}, format='json')

    def schema(self, path):
        return self.client_.get(f'/api/schema/{path}/')

    def listed_apps(self):
        return {app['app_label'] for app in self.client_.get('/api/registry/').json()['apps']}

    def test_the_general_pack_runs_the_shared_core_and_no_industry_app(self):
        response = self.setup(pack='general')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['home'], '/core/contact')
        self.assertTrue({'core', 'catalog', 'billing'} <= self.listed_apps())
        self.assertFalse({'water', 'clearance'} & self.listed_apps())
        self.assertEqual(self.schema('water/connection').status_code, 404)
        self.assertEqual(self.schema('clearance/job').status_code, 404)
        self.assertTrue(self.manager.groups.filter(name='Owner').exists())

    def test_recurring_billing_has_no_utility_in_it(self):
        self.setup(pack='recurring', noun='student')
        schema = self.schema('recurring/subscription').json()
        self.assertEqual(schema['verbose_name'], 'student')
        self.assertEqual(self.schema('water/connection').status_code, 404)
        words_read = ' '.join(_read_by_a_person([schema['fields'], schema['groups'], schema['list']])).lower()
        for utility in ('gallon', 'district', 'sewerage', 'consumer', 'connection'):
            self.assertNotIn(utility, words_read)

    def test_a_gym_can_bill_its_members_with_its_own_numbers(self):
        self.setup(pack='recurring', noun='member')

        def make(path, **data):
            response = self.client_.post(f'/api/data/{path}/', data, format='json')
            self.assertEqual(response.status_code, 201, response.content)
            return response.json()

        person = make('core/contact', name='Sana', type='person', is_customer=True)
        plan = make('recurring/plan', name='Monthly membership', price='3000')
        make('recurring/subscription', customer=person['id'], plan=plan['id'], first_bill_on='2026-12-01')
        run = make('recurring/run', issue_date='2026-12-01')
        response = self.client_.post(f'/api/data/recurring/run/{run["id"]}/transitions/generate/', {}, format='json')
        self.assertEqual(response.status_code, 200, response.content)

        from billing.models import BillLine

        self.assertEqual(
            [line.description for line in BillLine.objects.all()], ['Monthly membership, from 01 Dec 2026']
        )

    def test_two_packs_run_side_by_side(self):
        response = self.setup(pack='jobs', also=['recurring'])
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue({'clearance', 'recurring'} <= self.listed_apps())
        self.assertEqual(response.json()['pack_label'], 'Jobs and projects + Recurring billing and collections')
        roles = set(Group.objects.values_list('name', flat=True))
        self.assertTrue({'Owner', 'Coordinator', 'Cashier'} <= roles)
        self.assertEqual(self.schema('recurring/subscription').json()['verbose_name'], 'account')

    def test_jobs_added_to_billing_arrives_in_plain_words(self):
        self.setup(pack='recurring', noun='member', also=['jobs'])
        self.assertEqual(self.schema('clearance/container').status_code, 404)
        schema = self.schema('clearance/job').json()
        self.assertNotIn('bl_number', schema['fields'])
        self.assertEqual(schema['fields']['goods']['label'], 'Description')
        self.assertEqual(self.schema('recurring/subscription').json()['verbose_name'], 'member')
        self.assertTrue(self.manager.groups.filter(name='Manager').exists())

    def test_a_pack_can_be_added_later_and_the_first_packs_words_stay(self):
        self.setup(pack='jobs', noun='project')
        self.assertEqual(self.schema('recurring/subscription').status_code, 404)
        response = self.client_.patch('/api/workspace/', {'also': ['recurring']}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.schema('recurring/subscription').status_code, 200)
        self.assertEqual(self.schema('clearance/job').json()['verbose_name'], 'project')
        self.assertEqual(self.schema('clearance/container').status_code, 200)
        self.client_.patch('/api/workspace/', {'noun': 'case'}, format='json')
        self.assertEqual(self.schema('clearance/job').json()['verbose_name'], 'case')

    def test_adding_jobs_as_projects_changes_nothing_the_company_already_reads(self):
        self.setup(pack='trading', also=['recurring'])
        # A company set up before recurring billing was its own app: its stored words know nothing of it.
        row = Workspace.objects.get()
        row.words = {'off': [], 'apps': {'water': 'Accounts'}, 'models': {'water.connection': {'singular': 'account', 'plural': 'accounts'}}}
        row.save()
        forget()
        before = self.schema('recurring/subscription').json()['verbose_name']

        response = self.client_.patch(
            '/api/workspace/', {'also': ['jobs'], 'also_nouns': {'jobs': 'project'}}, format='json'
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.schema('clearance/job').json()['verbose_name'], 'project')
        self.assertEqual(self.schema('clearance/container').status_code, 404)
        self.assertEqual(self.schema('recurring/subscription').json()['verbose_name'], before)
        words = Workspace.objects.get().words
        self.assertEqual(words['apps'], {'water': 'Accounts', 'clearance': 'Operations'})
        self.assertEqual(words['models']['water.connection']['singular'], 'account')
        self.assertEqual(words['look']['clearance.job']['prefix'], 'PRJ')

    def test_only_an_added_packs_own_names_can_be_used(self):
        self.setup(pack='trading')
        for nouns in ({'jobs': 'banana'}, {'recurring': 'member'}, ['project']):
            response = self.client_.patch('/api/workspace/', {'also': ['jobs'], 'also_nouns': nouns}, format='json')
            self.assertIn('also_nouns', response.json())
        self.assertEqual(Workspace.objects.get().also, [])

    def test_only_ready_packs_can_be_added(self):
        for also in (['spend'], ['general'], ['jobs'], ['nonsense'], 'recurring'):
            self.assertIn('also', self.setup(pack='jobs', also=also).json())
        self.assertFalse(Workspace.objects.exists())

    def test_someone_without_a_top_role_cannot_add_a_pack(self):
        self.setup(pack='jobs')
        _, clerk = client_for('clerk', CLERK)
        self.assertEqual(clerk.patch('/api/workspace/', {'also': ['recurring']}, format='json').status_code, 403)
        self.assertEqual(Workspace.objects.get().also, [])


class PermissionsForANewPackTests(TestCase):
    """
    A pack's apps may have been hidden when the database was last migrated, so
    their field and workflow permissions don't exist yet. Choosing the pack
    makes them, instead of failing on a missing one.
    """

    def setUp(self):
        forget()
        self.addCleanup(forget)
        self.addCleanup(seed_roles)
        self.owner = User.objects.create_superuser('owner', 'o@example.com', 'x-test-only-123')
        self.client_ = APIClient()
        self.client_.force_authenticate(self.owner)

    def test_setup_creates_the_permissions_the_pack_needs(self):
        # What a database migrated with the clearance app hidden looks like.
        missing = Permission.objects.filter(content_type__app_label='clearance').exclude(
            codename__regex=r'^(add|change|delete|view)_(job|disbursement)$'
        )
        self.assertTrue(missing.exists())
        missing.delete()

        response = self.client_.post('/api/workspace/', {'name': 'Harbour Gate', 'pack': 'jobs'}, format='json')

        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(Permission.objects.filter(codename='view_job_service_fee').exists())
