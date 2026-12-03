"""The coding standards: which sections a project gets, what can't be saved, the API, and the
text Claude reads. On the demo's six sections."""
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from catalog.models import Client, Project, Technology
from . import text
from .models import ProjectFacts, Standard, sections_for

# Built from parts: a literal token would trip secret scanners on this public file.
FAKE_GITHUB_TOKEN = 'ghp_' + 'A1b2C3d4' * 5
FAKE_KEY = '-----BEGIN OPENSSH ' + 'PRIVATE KEY-----\nAAAA\n'


def titles(project_slug):
    return [s.title for s in sections_for(ProjectFacts(Project.objects.get(slug=project_slug)))[0]]


class DemoStandards(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('import_inventory', verbosity=0)
        cls.user = User.objects.create(username='ann')

    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(self.user)


class WhichSectionsTests(DemoStandards):
    def test_the_demo_is_imported_in_order_with_its_links(self):
        self.assertEqual([s.slug for s in Standard.objects.all()],
                         ['read-this-first', 'security', 'python-and-django', 'wordpress-sites',
                          'on-the-home-server', 'acme-rentals'])
        django = Standard.objects.get(slug='python-and-django')
        self.assertFalse(django.for_every_project)
        self.assertEqual(sorted(t.name for t in django.technologies.all()), ['Django', 'Python'])

    def test_a_project_gets_the_sections_its_technologies_platforms_and_client_link(self):
        self.assertEqual(titles('rental-shop'),
                         ['Read this first', 'Security', 'Python and Django', 'On the home server', 'Acme Rentals'])
        self.assertEqual(titles('northwind-site'),
                         ['Read this first', 'Security', 'WordPress sites', 'On the home server'])
        self.assertEqual(titles('demo-ui'), ['Read this first', 'Security'])

    def test_a_service_or_the_project_itself_links_it_too(self):
        payments = Standard.objects.get(slug='acme-rentals')
        payments.clients.clear()
        self.assertIn('Acme Rentals', titles('rental-shop'))      # it uses Pay Demo
        self.assertNotIn('Acme Rentals', titles('shop-api'))      # same client, no Pay Demo
        payments.projects.add(Project.objects.get(slug='demo-ui'))
        self.assertIn('Acme Rentals', titles('demo-ui'))

    def test_a_section_that_links_nothing_is_for_no_project(self):
        lost = Standard.objects.get(slug='wordpress-sites')
        lost.technologies.clear()
        self.assertNotIn('WordPress sites', titles('northwind-site'))
        self.assertIn('For no project: it links nothing', text.section(lost))

    def test_links_on_a_section_for_every_project_are_only_what_it_is_about(self):
        security = Standard.objects.get(slug='security')
        security.clients.add(Client.objects.get(name='Northwind Bakery'))
        self.assertIn('Security', titles('demo-ui'))
        self.assertIn('For every project; about client Northwind Bakery', text.section(security))

    def test_a_project_not_in_the_catalog_by_its_technologies(self):
        wordpress = Technology.objects.get(name='WordPress')
        mine, _ = sections_for(ProjectFacts(technologies=[wordpress]))
        self.assertEqual([s.title for s in mine], ['Read this first', 'Security', 'WordPress sites'])


class SavingTests(DemoStandards):
    def test_a_new_section_gets_a_slug_and_goes_last(self):
        django = Technology.objects.get(name='Django')
        response = self.api.post('/api/standards/', {
            'title': ' Testing ', 'summary': 'What every change is tested with.', 'body': '- Run the suite.',
            'for_every_project': False, 'technologies': [django.pk]}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual((response.data['title'], response.data['slug'], response.data['position']), ('Testing', 'testing', 7))
        self.assertEqual(response.data['technologies'], [django.pk])

    def test_secrets_are_refused(self):
        for field, value, what in (('body', f'Token: {FAKE_GITHUB_TOKEN}', 'a GitHub token'),
                                   ('body', FAKE_KEY, 'a private key'),
                                   ('summary', f'Use {FAKE_GITHUB_TOKEN}', 'a GitHub token')):
            response = self.api.patch(f'/api/standards/{Standard.objects.get(slug="security").pk}/',
                                      {field: value}, format='json')
            self.assertEqual(response.status_code, 400)
            self.assertIn(what, str(response.data[field]))
        self.assertNotIn('ghp_', Standard.objects.get(slug='security').body)

    def test_headings_start_at_three_outside_code(self):
        url = f'/api/standards/{Standard.objects.get(slug="security").pk}/'
        response = self.api.patch(url, {'body': 'Intro\n\n## Secrets\n- None here.'}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('Start headings at ###', str(response.data['body']))
        fenced = '### Shell\n```bash\n# a comment, not a heading\n## nor this\n```\n'
        self.assertEqual(self.api.patch(url, {'body': fenced}, format='json').status_code, 200)

    def test_reordering_is_not_an_edit(self):
        sections = list(Standard.objects.all())
        before = {s.pk: s.updated_at for s in sections}
        ids = [s.pk for s in reversed(sections)]
        response = self.api.post('/api/standards/reorder/', {'ids': ids}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual([s['id'] for s in response.data], ids)
        self.assertEqual({s.pk: s.updated_at for s in Standard.objects.all()}, before)
        self.assertEqual(self.api.post('/api/standards/reorder/', {'ids': ids[:2]}, format='json').status_code, 400)

    def test_only_signed_in_users(self):
        self.assertIn(APIClient().get('/api/standards/').status_code, (401, 403))
        self.assertIn(APIClient().get('/api/standards/text/').status_code, (401, 403))


class TextTests(DemoStandards):
    def test_the_list_for_one_project_and_the_whole_text(self):
        response = self.api.get('/api/standards/', {'project': 'northwind-site'})
        self.assertEqual([s['slug'] for s in response.data],
                         ['read-this-first', 'security', 'wordpress-sites', 'on-the-home-server'])
        whole = self.api.get('/api/standards/text/').data['text']
        self.assertTrue(whole.startswith('# Coding standards\n\n## Read this first\n\n_For every project. Updated '))
        self.assertEqual(whole.count('\n## '), 6)
        self.assertIn('_Only for projects with technologies Django, Python. Updated ', whole)
        self.assertIn('_Only for projects with service Pay Demo; client Acme Rentals. Updated ', whole)

    def test_for_a_project_it_names_the_sections_left_out(self):
        doc = text.for_project(Project.objects.get(slug='demo-ui'))
        self.assertTrue(doc.startswith('# Coding standards for Demo UI kit (demo-ui)\n\n2 of the 6 sections are for it.'))
        self.assertIn('Python and Django (`python-and-django`)', doc)
        self.assertNotIn('## Python and Django', doc)

    def test_none_yet(self):
        Standard.objects.all().delete()
        self.assertEqual(text.index(), text.NONE_YET)
        self.assertEqual(text.for_project(Project.objects.get(slug='demo-ui')), text.NONE_YET)
