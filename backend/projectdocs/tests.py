"""Project docs: one project's Markdown documents, by the web app's API (the connector's tools
are tested in connector/tests.py)."""
from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from catalog.models import Project
from .models import ProjectDoc

# Built from parts, so the public repository trips no secret scanner.
FAKE_GITHUB_TOKEN = 'gh' + 'p_' + 'a1B2c3D4e5' * 4


class DocTests(TestCase):
    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create(username='me'))
        self.shop = Project.objects.create(name='Shop', slug='shop', group='software')
        self.blog = Project.objects.create(name='Blog', slug='blog', group='software')

    def make(self, project=None, **kw):
        body = {'project': (project or self.shop).id, 'title': 'Deploy runbook', 'body': '# Deploy\n\n1. Pull', **kw}
        return self.api.post('/api/project-docs/', body, format='json')

    def test_a_doc_goes_last_under_a_slug_from_its_title(self):
        first = self.make().json()
        second = self.make(title='Architecture').json()
        self.assertEqual((first['slug'], first['position'], second['position']), ('deploy-runbook', 1, 2))
        self.make(project=self.blog, title='Ideas')
        self.assertEqual(len(self.api.get('/api/project-docs/?project=shop').json()), 2)
        [one] = self.api.get('/api/project-docs/?project=shop&slug=deploy-runbook').json()
        self.assertEqual(one['body'], '# Deploy\n\n1. Pull')
        self.assertEqual((one['project_detail']['slug'], one['project_detail']['name']), ('shop', 'Shop'))

    def test_titles_are_unique_within_a_project(self):
        self.make()
        self.assertIn('title', self.make(title='deploy RUNBOOK').json())
        self.assertEqual(self.make(project=self.blog).status_code, 201)       # another project's may share it

    def test_a_rename_keeps_the_address_and_a_doc_stays_in_its_project(self):
        doc = self.make().json()
        renamed = self.api.patch(f'/api/project-docs/{doc["id"]}/', {'title': 'Deploying'}, format='json').json()
        self.assertEqual((renamed['title'], renamed['slug']), ('Deploying', 'deploy-runbook'))
        moved = self.api.patch(f'/api/project-docs/{doc["id"]}/', {'project': self.blog.id}, format='json')
        self.assertIn('project', moved.json())

    def test_no_secrets(self):
        r = self.make(body=f'The token is {FAKE_GITHUB_TOKEN}')
        self.assertEqual(r.status_code, 400)
        self.assertIn('body', r.json())
        self.assertFalse(ProjectDoc.objects.exists())

    def test_deleted_with_its_project(self):
        self.make()
        self.shop.delete()
        self.assertFalse(ProjectDoc.objects.exists())
