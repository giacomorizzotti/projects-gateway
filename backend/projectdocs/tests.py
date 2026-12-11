"""Docs: a project's or a platform's Markdown documents, by the web app's API (the connector's
tools are tested in connector/tests.py)."""
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from catalog.models import CatalogChange, Platform, Project
from .models import Doc

# Built from parts, so the public repository trips no secret scanner.
FAKE_GITHUB_TOKEN = 'gh' + 'p_' + 'a1B2c3D4e5' * 4


class DocTests(TestCase):
    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create(username='me'))
        self.shop = Project.objects.create(name='Shop', slug='shop', group='software')
        self.blog = Project.objects.create(name='Blog', slug='blog', group='software')
        self.vps = Platform.objects.create(name='VPS', slug='vps', kind='vps')

    def make(self, project=None, **kw):
        body = {'project': (project or self.shop).id, 'title': 'Deploy runbook', 'body': '# Deploy\n\n1. Pull', **kw}
        return self.api.post('/api/docs/', body, format='json')

    def make_on_platform(self, **kw):
        body = {'platform': self.vps.id, 'title': 'Server setup', 'body': '# Setup', **kw}
        return self.api.post('/api/docs/', body, format='json')

    def test_a_doc_goes_last_under_a_slug_from_its_title(self):
        first = self.make().json()
        second = self.make(title='Architecture').json()
        self.assertEqual((first['slug'], first['position'], second['position']), ('deploy-runbook', 1, 2))
        self.make(project=self.blog, title='Ideas')
        self.assertEqual(len(self.api.get('/api/docs/?project=shop').json()), 2)
        [one] = self.api.get('/api/docs/?project=shop&slug=deploy-runbook').json()
        self.assertEqual(one['body'], '# Deploy\n\n1. Pull')
        self.assertEqual((one['project_detail']['slug'], one['project_detail']['name']), ('shop', 'Shop'))
        self.assertIsNone(one['platform_detail'])

    def test_titles_are_unique_within_a_project(self):
        self.make()
        self.assertIn('title', self.make(title='deploy RUNBOOK').json())
        self.assertEqual(self.make(project=self.blog).status_code, 201)       # another project's may share it

    def test_a_rename_keeps_the_address_and_a_doc_stays_in_its_project(self):
        doc = self.make().json()
        renamed = self.api.patch(f'/api/docs/{doc["id"]}/', {'title': 'Deploying'}, format='json').json()
        self.assertEqual((renamed['title'], renamed['slug']), ('Deploying', 'deploy-runbook'))
        moved = self.api.patch(f'/api/docs/{doc["id"]}/', {'project': self.blog.id}, format='json')
        self.assertIn('project', moved.json())
        to_platform = self.api.patch(f'/api/docs/{doc["id"]}/', {'platform': self.vps.id}, format='json')
        self.assertIn('platform', to_platform.json())

    def test_a_platform_has_docs_of_its_own(self):
        made = self.make_on_platform().json()
        self.assertEqual((made['slug'], made['position'], made['platform_detail']['slug']), ('server-setup', 1, 'vps'))
        self.assertEqual(self.make(title='Server setup').status_code, 201)    # a project's may share the title
        self.assertIn('title', self.make_on_platform(title='server SETUP').json())
        self.assertEqual(self.make_on_platform(title='Restore').json()['position'], 2)
        [one] = self.api.get('/api/docs/?platform=vps&slug=server-setup').json()
        self.assertEqual((one['body'], one['project']), ('# Setup', None))
        self.assertEqual(len(self.api.get('/api/docs/?platform=vps').json()), 2)
        self.assertEqual(len(self.api.get('/api/docs/').json()), 3)            # the search palette reads them all

    def test_a_doc_has_exactly_one_owner(self):
        none = self.api.post('/api/docs/', {'title': 'Lost', 'body': ''}, format='json')
        both = self.make(platform=self.vps.id)
        self.assertEqual((none.status_code, both.status_code), (400, 400))
        self.assertFalse(Doc.objects.exists())
        with self.assertRaises(IntegrityError), transaction.atomic():
            Doc.objects.create(title='Lost', slug='lost')

    def test_no_secrets(self):
        r = self.make(body=f'The token is {FAKE_GITHUB_TOKEN}')
        self.assertEqual(r.status_code, 400)
        self.assertIn('body', r.json())
        self.assertFalse(Doc.objects.exists())

    def test_deleted_with_its_owner(self):
        self.make()
        self.make_on_platform()
        self.shop.delete()
        self.vps.delete()
        self.assertFalse(Doc.objects.exists())

    def test_the_change_log_names_a_platform(self):
        CatalogChange.objects.create(action='updated', target='doc', platform=self.vps, project_name='VPS',
                                     label='Server setup', fields=[])
        [change] = self.api.get('/api/changes/').json()
        self.assertEqual((change['project'], change['platform']), (None, {'slug': 'vps', 'name': 'VPS'}))
