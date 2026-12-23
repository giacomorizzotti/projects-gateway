"""The Claude connector: the token check, names, each tool on the demo catalog, the HTTP app."""
import json
import time
from unittest import mock

import requests
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from mcp.client import Client
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.exceptions import ToolError
from rest_framework.test import APIClient
from starlette.testclient import TestClient

from accounts import oidc
from accounts.models import Identity
from backups.models import BackupAgent, BackupJob, BackupTarget
from catalog.models import CatalogChange, Dependency, Environment, Platform, Project, Repository, Technology
from domains.models import Domain
from monitoring.models import UrlCheck
from . import names
from .auth import IntrospectionVerifier
from .server import create_server, http_app

ISSUER = 'https://auth.example/o'
SITE = 'https://gateway.example'
RESOURCE = f'{SITE}/mcp'
CONNECTOR_SETTINGS = dict(
    SITE_URL=SITE, OIDC_ISSUER=ISSUER, MCP_INTROSPECTION_CLIENT_ID='mcp', MCP_INTROSPECTION_CLIENT_SECRET='s3cret',
    MCP_INTROSPECTION_ENDPOINT='', OIDC_USERNAME_CLAIM='preferred_username',
)


class FakeResponse:
    def __init__(self, status=200, data=None):
        self.status_code, self._data = status, data

    def json(self):
        if isinstance(self._data, Exception):
            raise self._data
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


DISCOVERY = {'issuer': ISSUER, 'authorization_endpoint': f'{ISSUER}/authorize/',
             'token_endpoint': f'{ISSUER}/token/', 'userinfo_endpoint': f'{ISSUER}/userinfo/'}
AS_METADATA = {'issuer': ISSUER, 'introspection_endpoint': f'{ISSUER}/introspect/'}


def provider(introspection, userinfo=None, discovery=DISCOVERY):
    """Fake GET/POST for the provider: discovery (no introspection_endpoint, as
    django-oauth-toolkit), RFC 8414 metadata, userinfo, and the introspection answer."""
    userinfo = userinfo or {'sub': 'sub-ann', 'preferred_username': 'ann'}

    def get(url, headers=None, timeout=None):
        if url.endswith('/.well-known/openid-configuration'):
            return FakeResponse(200, discovery)
        if url == 'https://auth.example/.well-known/oauth-authorization-server/o':
            return FakeResponse(200, AS_METADATA)
        if url == f'{ISSUER}/userinfo/':
            return FakeResponse(200, userinfo)
        return FakeResponse(404)

    post = mock.Mock(side_effect=introspection if callable(introspection)
                     else lambda *a, **k: FakeResponse(200, introspection))
    return mock.patch('requests.get', side_effect=get), mock.patch('requests.post', post), post


GOOD = {'active': True, 'scope': 'openid profile email', 'aud': [RESOURCE], 'client_id': 'claude',
        'username': 'ann', 'exp': int(time.time()) + 3600}


@override_settings(**CONNECTOR_SETTINGS)
class VerifierTests(TestCase):
    def setUp(self):
        cache.clear()
        self.ann = User.objects.create(username='ann')

    def verify(self, introspection, token='tok', **kw):
        get, post, calls = provider(introspection, **kw)
        with get, post:
            return IntrospectionVerifier().verify(token), calls

    def test_a_good_token_is_the_bound_user(self):
        access, calls = self.verify(GOOD)
        self.assertEqual(access.claims, {'user_id': self.ann.pk})
        self.assertEqual((access.subject, access.resource), ('sub-ann', RESOURCE))
        # Authenticated as the connector's own client, at the endpoint found in the RFC 8414 metadata.
        self.assertEqual(calls.call_args.args[0], f'{ISSUER}/introspect/')
        self.assertEqual(calls.call_args.kwargs['auth'], ('mcp', 's3cret'))
        # Bound at the first login, like the web app's.
        self.assertTrue(Identity.objects.filter(user=self.ann, issuer=ISSUER, subject='sub-ann').exists())

    def test_refused_tokens(self):
        cases = {
            'inactive': {'active': False},
            'another app': {**GOOD, 'aud': ['https://other.example/mcp']},
            'no audience': {**GOOD, 'aud': None},
            'no openid': {**GOOD, 'scope': 'profile'},
        }
        for label, answer in cases.items():
            with self.subTest(label):
                cache.clear()
                self.assertIsNone(self.verify(answer)[0])

    def test_an_audience_given_as_a_string_counts(self):
        self.assertIsNotNone(self.verify({**GOOD, 'aud': RESOURCE + '/'})[0])

    def test_provider_down_or_confused_is_a_refusal(self):
        def down(*a, **k):
            raise requests.ConnectionError('nope')
        self.assertIsNone(self.verify(down)[0])
        cache.clear()
        self.assertIsNone(self.verify(lambda *a, **k: FakeResponse(500, {}))[0])
        cache.clear()
        self.assertIsNone(self.verify(lambda *a, **k: FakeResponse(200, ValueError('not json')))[0])

    def test_only_users_added_here_get_in(self):
        access, _ = self.verify(GOOD, userinfo={'sub': 'sub-eve', 'preferred_username': 'eve'})
        self.assertIsNone(access)

    def test_answers_are_cached_a_minute_by_the_token(self):
        get, post, calls = provider(GOOD)
        with get, post:
            verifier = IntrospectionVerifier()
            first = verifier.verify('tok')
            self.assertEqual(verifier.verify('tok'), first)
            self.assertEqual(calls.call_count, 1)
            verifier.verify('other')
            self.assertEqual(calls.call_count, 2)

    def test_the_introspection_endpoint_comes_from_the_discovery_document_when_listed(self):
        cache.clear()
        listed = {**DISCOVERY, 'introspection_endpoint': f'{ISSUER}/listed/'}
        get, post, calls = provider(GOOD, discovery=listed)
        with get, post:
            self.assertEqual(oidc.introspection_endpoint(), f'{ISSUER}/listed/')

    @override_settings(MCP_INTROSPECTION_ENDPOINT='https://auth.example/custom/')
    def test_the_setting_wins(self):
        self.assertEqual(oidc.introspection_endpoint(), 'https://auth.example/custom/')

    def test_authorization_server_metadata_url(self):
        self.assertEqual(oidc.authorization_server_metadata_url('https://a.example/o/'),
                         'https://a.example/.well-known/oauth-authorization-server/o')
        self.assertEqual(oidc.authorization_server_metadata_url('https://a.example'),
                         'https://a.example/.well-known/oauth-authorization-server')


class DemoCatalog(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('import_inventory', verbosity=0)
        cls.ann = User.objects.create(username='ann')

    def setUp(self):
        self.server = create_server(lambda: User.objects.get(username='ann'))

    def call(self, name, arguments=None):
        async def run():
            async with Client(self.server) as client:
                return await client.call_tool(name, arguments or {})
        # async_to_sync: the tools' thread-sensitive calls come back to this thread, inside the
        # test's transaction.
        return async_to_sync(run)()

    def ok(self, name, arguments=None):
        result = self.call(name, arguments)
        self.assertFalse(result.is_error, result.content[0].text if result.content else '')
        return result.structured_content

    def refused(self, name, arguments, *fragments):
        result = self.call(name, arguments)
        self.assertTrue(result.is_error)
        for fragment in fragments:
            self.assertIn(fragment, result.content[0].text)
        return result.content[0].text


class NameTests(DemoCatalog):
    def test_a_slug_or_a_name_in_any_case(self):
        self.assertEqual(names.project('rental-shop').slug, 'rental-shop')
        self.assertEqual(names.project('RENTAL SHOP').slug, 'rental-shop')

    def test_a_shared_name_is_refused_with_the_slugs(self):
        Project.objects.create(name='Rental shop', slug='rental-shop-2', group='software')
        with self.assertRaisesMessage(ToolError, 'More than one project is named "Rental shop"'):
            names.project('Rental shop')
        self.assertEqual(names.project('rental-shop-2').slug, 'rental-shop-2')

    def test_an_unknown_name_suggests_close_ones(self):
        with self.assertRaisesMessage(ToolError, 'Did you mean "Rental shop" (rental-shop)'):
            names.project('rental')
        with self.assertRaisesMessage(ToolError, 'Did you mean "Northwind Bakery website" (northwind-site)'):
            names.project('Northwind site')
        with self.assertRaisesMessage(ToolError, 'get_catalog lists them'):
            names.platform('Mars')

    def test_a_repository_by_remote_or_path(self):
        self.assertEqual(names.repository('https://github.com/demo/rental-shop').slug, 'rental-shop')
        self.assertEqual(names.repository('/home/projects/demo/old-blog/').slug, 'old-blog')
        with self.assertRaisesMessage(ToolError, 'No repository in the catalog'):
            names.repository('git@github.com:demo/new-thing.git')


class ToolListTests(DemoCatalog):
    def test_every_tool_says_whether_it_writes(self):
        async def run():
            async with Client(self.server) as client:
                return (await client.list_tools()).tools
        tools = async_to_sync(run)()
        self.assertEqual(len(tools), 13)
        for tool in tools:
            self.assertTrue(tool.title)
            self.assertTrue(tool.annotations.read_only_hint or tool.annotations.destructive_hint is not None, tool.name)
        runtime = next(t for t in tools if t.name == 'set_environment').input_schema['properties']['runtime']
        self.assertIn({'type': 'string', 'maxLength': 100}, runtime['anyOf'])

    def test_a_value_too_long_is_refused_by_its_argument_before_the_call(self):
        self.refused('set_environment', {'project': 'rental-shop', 'environment': 'PROD', 'runtime': 'x' * 101},
                     'runtime', '100 characters')
        self.assertFalse(CatalogChange.objects.exists())

    def test_unknown_arguments_are_refused_and_nothing_is_written(self):
        self.refused('update_project', {'project': 'rental-shop', 'tech': ['Go']}, 'tech', 'add_technologies')
        self.assertFalse(CatalogChange.objects.exists())


class ReadTests(DemoCatalog):
    def test_get_catalog_has_the_vocabulary_and_one_line_per_project(self):
        data = self.ok('get_catalog')
        self.assertIn({'name': 'Websites', 'slug': 'websites'}, data['groups'])
        self.assertIn('Cloud VPS (cloud-vps): VPS', data['platforms'])
        self.assertIn('Django', data['technologies']['Framework'])
        line = next(p for p in data['projects'] if p.startswith('Rental shop'))
        self.assertIn('PROD: https://shop.acme.example/ on Cloud VPS', line)
        line = next(p for p in data['projects'] if p.startswith('Shop API'))
        self.assertIn('TEST (planned): https://test.api.shop.acme.example/', line)
        self.assertNotIn('"id"', json.dumps(data))

    def test_search_by_url_domain_path_and_repository(self):
        def found(query):
            return [p['slug'] for p in self.ok('search', {'query': query})['projects']]
        self.assertEqual(found('https://test.shop.acme.example/booking'), ['rental-shop'])
        self.assertIn('rental-shop', found('acme.example'))
        self.assertEqual(found('/home/projects/demo/old-blog/wp-content/themes'), ['old-blog'])
        self.assertIn('rental-shop', found('git@github.com:demo/rental-shop.git'))
        self.assertEqual(found('develop'), ['rental-shop'])
        self.refused('search', {'query': 'x'}, 'at least 2')

    def test_get_project_names_its_place_in_jpm(self):
        self.assertNotIn('jpm', self.ok('get_project', {'project': 'Rental shop'}))
        Project.objects.filter(slug='rental-shop').update(jpm_kind='chapter', jpm_id=7, jpm_label='Shop / Website')
        self.assertEqual(self.ok('get_project', {'project': 'Rental shop'})['jpm'], 'chapter "Shop / Website"')

    def test_get_project_has_live_status_and_what_needs_attention(self):
        env = Environment.objects.get(project__slug='rental-shop', name='PROD')
        now = timezone.now()
        UrlCheck.objects.create(environment=env, url=env.urls[0], state='down', since=now, checked_at=now,
                                error='Connection refused')
        data = self.ok('get_project', {'project': 'Rental shop'})
        prod = next(e for e in data['environments'] if e['name'] == 'PROD')
        self.assertEqual(prod['live'][0]['state'], 'down')
        self.assertTrue(any('Rental shop' in i['title'] or 'shop.acme.example' in i['title']
                            for i in data['needs_attention']))
        self.assertIn({'project': 'Shop API (shop-api)', 'kind': 'backend', 'via': 'api'}, data['depends_on'])
        self.assertEqual(prod['branch'], 'main')
        self.assertIs(prod['planned'], False)            # always there: a missing key isn't "live"
        api_test = next(e for e in self.ok('get_project', {'project': 'shop-api'})['environments'] if e['name'] == 'TEST')
        self.assertEqual((api_test['planned'], api_test['health_checks']), (True, 'off (planned)'))


class WriteTests(DemoCatalog):
    def test_create_project_creates_what_it_names(self):
        data = self.ok('create_project', {
            'name': 'Booking widget', 'group': 'Software', 'client': 'Globex', 'technologies': ['Python', 'Svelte'],
            'repositories': ['git@github.com:demo/booking-widget.git'], 'services': ['example-cloud'],
        })
        self.assertEqual(data['result'], 'created')
        p = Project.objects.get(name='Booking widget')
        self.assertEqual(p.client.name, 'Globex')
        self.assertEqual(Technology.objects.get(name='Svelte').category, 'other')
        self.assertEqual(Repository.objects.get(name='booking-widget').hosting, 'github')
        change = CatalogChange.objects.get()
        self.assertEqual((change.action, change.target, change.username, change.project), ('created', 'project', 'ann', p))
        self.assertIn({'field': 'technologies', 'before': None, 'after': ['Python', 'Svelte']}, change.fields)
        self.refused('create_project', {'name': 'booking WIDGET', 'group': 'software'}, 'exists already')

    def test_update_project_changes_only_what_is_passed(self):
        data = self.ok('update_project', {'project': 'rental-shop', 'status': 'maintenance',
                                          'add_technologies': ['Redis'], 'remove_technologies': ['MySQL']})
        p = Project.objects.get(slug='rental-shop')
        self.assertEqual(p.status, 'maintenance')
        self.assertEqual(sorted(t.name for t in p.technologies.all()), ['Django', 'Docker', 'Redis', 'Vue'])
        self.assertEqual(p.client.name, 'Acme Rentals')
        fields = {f['field']: f for f in CatalogChange.objects.get().fields}
        self.assertEqual(set(fields), {'status', 'technologies'})
        self.assertEqual(fields['status'], {'field': 'status', 'before': 'active', 'after': 'maintenance'})
        self.assertEqual(data['changed'], CatalogChange.objects.get().fields)

    def test_a_refused_update_writes_nothing(self):
        self.refused('update_project', {'project': 'rental-shop', 'add_technologies': ['Elixir'],
                                        'remove_technologies': ['Rust']}, '"Rust" isn’t one of')
        self.assertFalse(Technology.objects.filter(name__in=['Elixir', 'Rust']).exists())
        self.refused('update_project', {'project': 'rental-shop', 'group': 'nope'}, 'No group is named "nope"')
        self.refused('update_project', {'project': 'rental-shop', 'description': 'x' * 300}, 'description',
                     'at most 255 characters')
        self.assertFalse(CatalogChange.objects.exists())

    def test_an_update_that_changes_nothing_is_not_recorded(self):
        data = self.ok('update_project', {'project': 'rental-shop', 'status': 'active'})
        self.assertEqual(data['result'], 'unchanged')
        self.assertFalse(CatalogChange.objects.exists())

    def test_update_project_fixes_a_slug(self):
        self.ok('update_project', {'project': 'rental-shop', 'slug': 'rental-shop-app'})
        self.assertTrue(Project.objects.filter(slug='rental-shop-app').exists())
        self.assertEqual(CatalogChange.objects.get().fields,
                         [{'field': 'slug', 'before': 'rental-shop', 'after': 'rental-shop-app'}])
        self.refused('update_project', {'project': 'rental-shop-app', 'slug': 'old-blog'}, 'already exists')
        self.refused('update_project', {'project': 'rental-shop-app', 'slug': 'not a slug'}, 'slug')
        self.refused('update_project', {'project': 'rental-shop-app', 'slug': ' '}, 'needs a slug')
        self.assertEqual(CatalogChange.objects.count(), 1)

    def test_update_repository(self):
        data = self.ok('update_repository', {'project': 'old-blog', 'repository': '/home/projects/demo/old-blog',
                                             'local_path': '/home/projects/demo/blog/', 'hosting': 'Bitbucket',
                                             'remote': 'git@bitbucket.org:demo/old-blog.git'})
        repo = Repository.objects.get(slug='old-blog')
        self.assertEqual((repo.local_path, repo.hosting, repo.remote_url),
                         ('/home/projects/demo/blog', 'bitbucket', 'git@bitbucket.org:demo/old-blog.git'))
        change = CatalogChange.objects.get()
        self.assertEqual((change.target, change.label, change.project.slug), ('repository', 'old-blog', 'old-blog'))
        self.assertIn({'field': 'hosting', 'before': 'Local only', 'after': 'Bitbucket'}, change.fields)
        self.assertEqual(data['changed'], change.fields)
        self.assertNotIn('also_in', data)

        Project.objects.get(slug='northwind-site').repositories.add(repo)
        data = self.ok('update_repository', {'project': 'old-blog', 'repository': 'old-blog', 'notes': 'Moved.'})
        self.assertEqual(data['also_in'], ['Northwind Bakery website'])

        data = self.ok('update_repository', {'project': 'old-blog', 'repository': 'old-blog', 'status': 'discontinued'})
        self.assertEqual(data['changed'], [{'field': 'status', 'before': 'archived', 'after': 'discontinued'}])
        self.assertEqual(self.ok('get_project', {'project': 'old-blog'})['repositories'][0]['status'], 'discontinued')

    def test_update_repository_refusals(self):
        self.refused('update_repository', {'project': 'old-blog', 'repository': 'rental-shop', 'notes': 'x'},
                     'No repository of Old blog is named "rental-shop"')
        self.refused('update_repository', {'project': 'old-blog', 'repository': '/somewhere/else', 'notes': 'x'},
                     'None of Old blog’s repositories has the path')
        self.refused('update_repository', {'project': 'old-blog', 'repository': 'old-blog', 'hosting': 'Codeberg'},
                     'No repository hosting is named "Codeberg"')
        self.refused('update_repository', {'project': 'old-blog', 'repository': 'old-blog'}, 'Nothing to update')
        Repository.objects.filter(slug='rental-shop').update(github_id=42)
        self.refused('update_repository', {'project': 'rental-shop', 'repository': 'rental-shop', 'private': False,
                                           'local_path': '/srv/shop'}, 'synced from GitHub', 'private')
        self.assertEqual(Repository.objects.get(slug='rental-shop').local_path, '/home/projects/demo/rental-shop')
        self.ok('update_repository', {'project': 'rental-shop', 'repository': 'rental-shop', 'hosting': 'github'})
        self.assertFalse(CatalogChange.objects.exists())

    def test_set_environment_updates_or_creates(self):
        self.ok('set_environment', {'project': 'rental-shop', 'environment': 'prod',
                                    'add_urls': ['https://www.shop.acme.example/'], 'deploy': './deploy.sh'})
        env = Environment.objects.get(project__slug='rental-shop', name='PROD')
        self.assertEqual(env.urls, ['https://shop.acme.example/', 'https://www.shop.acme.example/'])
        self.assertEqual(env.deploy, './deploy.sh')
        change = CatalogChange.objects.get()
        self.assertEqual((change.target, change.label, change.action), ('environment', 'PROD', 'updated'))

        self.refused('set_environment', {'project': 'rental-shop', 'environment': 'Staging'}, 'pass its kind')
        self.ok('set_environment', {'project': 'rental-shop', 'environment': 'Staging', 'kind': 'test',
                                    'platform': 'home-server', 'add_urls': ['https://staging.shop.acme.example/']})
        staging = Environment.objects.get(project__slug='rental-shop', name='Staging')
        self.assertEqual((staging.kind, staging.platform.slug), ('test', 'home-server'))

    def test_set_environment_branch_and_planned(self):
        self.ok('set_environment', {'project': 'rental-shop', 'environment': 'STAGE', 'kind': 'test',
                                    'branch': 'release', 'planned': True})
        stage = Environment.objects.get(project__slug='rental-shop', name='STAGE')
        self.assertEqual((stage.branch, stage.planned), ('release', True))
        self.ok('set_environment', {'project': 'rental-shop', 'environment': 'STAGE', 'planned': False})
        change = CatalogChange.objects.first()
        self.assertEqual(change.fields, [{'field': 'planned', 'before': True, 'after': False}])

    def test_set_environment_refusals(self):
        self.refused('set_environment', {'project': 'rental-shop', 'environment': 'PROD', 'add_urls': ['ftp://x.example']},
                     'not an http(s) URL')
        self.refused('set_environment', {'project': 'rental-shop', 'environment': 'PROD', 'platform': 'Mars'},
                     'No platform is named "Mars"')
        self.refused('set_environment', {'project': 'rental-shop', 'environment': 'PROD', 'remove_urls': ['https://nope.example/']},
                     'isn’t one of its URLs')
        self.refused('set_environment', {'project': 'rental-shop', 'environment': 'PROD', 'rename': 'TEST'}, 'already')
        self.assertFalse(CatalogChange.objects.exists())

    def test_set_dependency_per_environment(self):
        self.ok('set_dependency', {'project': 'rental-shop', 'depends_on': 'demo-ui', 'environment': 'PROD',
                                   'version': 'v1.5.0'})
        dep = Dependency.objects.get(project__slug='rental-shop', depends_on__slug='demo-ui', environment__name='PROD')
        self.assertEqual((dep.via, dep.version), ('git', 'v1.5.0'))
        change = CatalogChange.objects.get()
        self.assertEqual(change.label, '→ Demo UI kit, PROD')
        self.assertEqual(change.fields, [{'field': 'version', 'before': 'v1.4.0', 'after': 'v1.5.0'}])

        self.ok('set_dependency', {'project': 'old-blog', 'depends_on': 'demo-ui', 'kind': 'ui_library', 'via': 'cdn'})
        self.assertTrue(Dependency.objects.filter(project__slug='old-blog', depends_on__slug='demo-ui',
                                                  environment=None, via='cdn').exists())
        self.refused('set_dependency', {'project': 'old-blog', 'depends_on': 'old-blog'}, 'cannot depend on itself')

    def test_the_change_log_api(self):
        self.ok('update_project', {'project': 'rental-shop', 'status': 'maintenance'})
        self.ok('update_project', {'project': 'old-blog', 'description': 'Read only.'})
        client = APIClient()
        client.force_authenticate(self.ann)
        rows = client.get('/api/changes/').json()
        self.assertEqual([r['project']['slug'] for r in rows], ['old-blog', 'rental-shop'])
        rows = client.get('/api/changes/?project=rental-shop').json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['fields'][0]['after'], 'maintenance')


class DomainToolTests(DemoCatalog):
    def domains(self, project):
        return {d['name']: d for d in self.ok('get_project', {'project': project})['domains']}

    def test_set_domain_tracks_a_domain_with_its_services(self):
        data = self.ok('set_domain', {'project': 'rental-shop', 'domain': 'www.acme.example',
                                      'registrar': 'Example Registrar', 'dns': 'example-cloud', 'auto_renew': True})
        self.assertEqual((data['result'], data['domain']), ('created', 'acme.example'))
        self.assertIn('registry is asked', data['note'])
        d = Domain.objects.get(name='acme.example')
        self.assertEqual((d.registrar_service.slug, d.dns_service.slug, d.auto_renew),
                         ('example-registrar', 'example-cloud', True))
        self.assertFalse(d.projects.exists())          # the shop's URLs fall under it: no link needed
        change = CatalogChange.objects.get()
        self.assertEqual((change.target, change.label, change.project.slug), ('domain', 'acme.example', 'rental-shop'))
        self.assertEqual(self.domains('rental-shop')['acme.example'],
                         {'name': 'acme.example', 'auto_renew': True, 'registrar': 'Example Registrar',
                          'dns': 'Example Cloud'})

    def test_set_domain_links_a_redirect_and_shows_a_missing_service(self):
        Domain.objects.create(name='acme-rentals.example', registrar='Example Registrar Ltd')
        data = self.ok('set_domain', {'project': 'rental-shop', 'domain': 'acme-rentals.example',
                                      'notes': 'Redirects to the shop.'})
        self.assertEqual(data['result'], 'updated')
        self.assertIn({'field': 'projects', 'before': [], 'after': ['Rental shop']}, data['changed'])
        self.assertEqual(self.domains('rental-shop')['acme-rentals.example']['registrar'],
                         'Example Registrar Ltd (per the registry; no service linked)')
        self.assertEqual(self.ok('set_domain', {'project': 'rental-shop', 'domain': 'acme-rentals.example',
                                                'registrar': ''})['result'], 'unchanged')

    def test_set_domain_types_an_expiry_the_registry_doesnt_publish(self):
        self.ok('set_domain', {'project': 'rental-shop', 'domain': 'acme.eu', 'expires_on': '2027-03-01'})
        d = Domain.objects.get(name='acme.eu')
        self.assertEqual((d.expires_on.isoformat(), d.expires_by_hand), ('2027-03-01', True))
        self.assertEqual(list(d.projects.values_list('slug', flat=True)), ['rental-shop'])

    def test_set_domain_refusals(self):
        self.refused('set_domain', {'project': 'rental-shop', 'domain': 'shop.acme.example'},
                     'is a host', 'acme.example')
        self.refused('set_domain', {'project': 'rental-shop', 'domain': 'not a domain'}, 'isn’t a domain name')
        self.refused('set_domain', {'project': 'rental-shop', 'domain': 'acme.example', 'registrar': 'Nowhere'},
                     'No service is named "Nowhere"')
        Domain.objects.create(name='acme.example')
        self.refused('set_domain', {'project': 'rental-shop', 'domain': 'acme.example'}, 'Nothing to update')
        self.assertFalse(CatalogChange.objects.exists())
        self.assertFalse(Domain.objects.exclude(name='acme.example').exists())


class BackupToolTests(DemoCatalog):
    def setUp(self):
        super().setUp()
        self.home = Platform.objects.get(slug='home-server')
        BackupTarget.objects.create(platform=self.home, name='nas', path='/media/nas/backups', location='home')
        BackupTarget.objects.create(platform=self.home, name='disk', path='/home/backups')
        BackupAgent.issue(self.home)

    def propose(self, **kw):
        return self.ok('set_backup_job', {'project': 'rental-shop', 'job': 'Shop database', 'kind': 'mysql',
                                          'source': 'shop', 'credentials': 'shop.cnf', 'platform': 'home-server',
                                          'environment': 'TEST', 'hour': 3, **kw})

    def test_a_new_job_is_only_proposed(self):
        data = self.propose(run_now=True)
        self.assertEqual((data['result'], data['job'], data['approved']), ('created', 'Shop database (shop-database)', False))
        self.assertIn('approval', data['next'])
        self.assertIn('shop.cnf', data['next'])                  # the user writes the login file
        job = BackupJob.objects.get(slug='shop-database')
        self.assertFalse(job.approved)
        self.assertEqual([t.name for t in job.ordered_targets()], ['disk', 'nas'])      # the same machine first
        change = CatalogChange.objects.get()
        self.assertEqual((change.target, change.label), ('backup_job', 'Shop database'))
        self.assertIn({'field': 'approved', 'before': None, 'after': False}, change.fields)
        listed = self.ok('get_project', {'project': 'rental-shop'})['backups']
        self.assertEqual(len(listed), 1)
        self.assertIs(listed[0]['approved'], False)
        self.assertEqual((listed[0]['schedule'], listed[0]['last_run'], listed[0]['environment']),
                         ('every day at 03:00', 'never', 'TEST'))
        self.assertIn('approve it', listed[0]['problem'])
        targets = self.ok('get_catalog')['backup_targets']
        self.assertEqual(targets, {'Home server (home-server)': ['disk: /home/backups · Same machine',
                                                                 'nas: /media/nas/backups · Home (another device)']})

    def test_a_proposed_job_changes_freely_an_approved_one_only_in_its_notes(self):
        self.propose()
        changed = self.ok('set_backup_job', {'project': 'rental-shop', 'job': 'shop-database', 'kind': 'files',
                                             'source': '/home/projects/demo/rental-shop', 'targets': ['nas']})
        job = BackupJob.objects.get()
        self.assertEqual((job.kind, job.credentials, job.ordered_targets()[0].name), ('files', '', 'nas'))
        self.assertIn('*/node_modules/*', job.excludes)          # what a files job leaves out by default
        self.assertEqual(changed['result'], 'updated')
        BackupJob.objects.update(approved=True)
        self.refused('set_backup_job', {'project': 'rental-shop', 'job': 'Shop database', 'hour': 4, 'excludes': ['*']},
                     'is approved', 'hour, excludes', 'Nothing was saved')
        self.assertEqual(self.ok('set_backup_job', {'project': 'rental-shop', 'job': 'Shop database',
                                                    'notes': 'Before the redesign.'})['result'], 'updated')
        asked = self.ok('set_backup_job', {'project': 'rental-shop', 'job': 'Shop database', 'run_now': True})
        self.assertEqual(asked['result'], 'backup requested')
        self.assertIsNotNone(BackupJob.objects.get().requested_at)

    def test_refusals(self):
        self.refused('set_backup_job', {'project': 'rental-shop', 'job': 'Shop files', 'kind': 'files',
                                        'source': '/srv/shop', 'platform': 'cloud-vps'}, 'Cloud VPS has no backup agent')
        self.refused('set_backup_job', {'project': 'rental-shop', 'job': 'Shop files', 'source': '/srv/shop',
                                        'platform': 'home-server'}, 'pass its kind, source and platform')
        self.refused('set_backup_job', {'project': 'rental-shop', 'job': 'Shop files', 'kind': 'files',
                                        'source': '/srv/shop', 'platform': 'home-server', 'targets': ['tape']},
                     'No backup target for Home server is named "tape"')
        self.refused('set_backup_job', {'project': 'rental-shop', 'job': 'Shop database', 'kind': 'mysql',
                                        'source': 'shop', 'credentials': 'shop.cnf', 'platform': 'home-server',
                                        'excludes': ['*.log']}, 'files jobs only')
        self.refused('set_backup_job', {'project': 'rental-shop', 'job': 'Shop database', 'kind': 'mysql',
                                        'source': '--all-databases', 'credentials': '../x.cnf', 'platform': 'home-server'},
                     'Nothing was saved', 'source', 'credentials')
        self.assertFalse(BackupJob.objects.exists())
        self.assertFalse(CatalogChange.objects.exists())
        other = BackupJob.objects.create(slug='blog-files', name='Blog files', platform=self.home, kind='files',
                                         source='/srv/blog', folder='blog', prefix='blog')
        self.refused('set_backup_job', {'project': 'rental-shop', 'job': 'blog-files', 'notes': 'x'},
                     'belongs to no project')
        self.assertEqual(other.notes, '')


class DocToolTests(DemoCatalog):
    def test_write_list_read_and_replace(self):
        data = self.ok('set_project_doc', {'project': 'rental-shop', 'doc': 'Deploy runbook', 'body': '1. Pull\n2. Build'})
        self.assertEqual((data['result'], data['doc']), ('created', 'Deploy runbook (deploy-runbook)'))
        change = CatalogChange.objects.get()
        self.assertEqual((change.target, change.label), ('doc', 'Deploy runbook'))
        self.assertTrue(self.ok('get_project', {'project': 'rental-shop'})['docs'][0].startswith('Deploy runbook (deploy-runbook)'))
        text = self.call('get_project_doc', {'project': 'rental-shop', 'doc': 'deploy-runbook'}).content[0].text
        self.assertIn('a doc of the project Rental shop (rental-shop)', text)
        self.assertIn('1. Pull\n2. Build', text)
        long = 'x' * 1000
        replaced = self.ok('set_project_doc', {'project': 'rental-shop', 'doc': 'Deploy runbook', 'body': long,
                                               'rename': 'Deploying'})
        self.assertEqual((replaced['result'], replaced['doc']), ('updated', 'Deploying (deploy-runbook)'))
        body = next(f for f in replaced['changed'] if f['field'] == 'body')
        self.assertTrue(body['after'].endswith('(1000 characters)'))              # cut short in the answer…
        self.assertEqual(CatalogChange.objects.latest('at').fields[-1]['after'], long)  # …kept whole in the log
        self.assertEqual(self.ok('set_project_doc', {'project': 'rental-shop', 'doc': 'Deploying',
                                                     'body': long})['result'], 'unchanged')

    def test_a_platform_doc(self):
        data = self.ok('set_project_doc', {'platform': 'Cloud VPS', 'doc': 'Server setup', 'body': '- Debian 12'})
        self.assertEqual((data['result'], data['platform'], data['doc']),
                         ('created', 'Cloud VPS (cloud-vps)', 'Server setup (server-setup)'))
        self.assertNotIn('project', data)
        change = CatalogChange.objects.get()
        self.assertEqual((change.project, change.platform.slug, change.project_name, change.label),
                         (None, 'cloud-vps', 'Cloud VPS', 'Server setup'))
        text = self.call('get_project_doc', {'platform': 'cloud-vps', 'doc': 'server-setup'}).content[0].text
        self.assertIn('a doc of the platform Cloud VPS (cloud-vps)', text)
        self.assertIn('- Debian 12', text)
        self.assertIn('Cloud VPS (cloud-vps): VPS · docs: Server setup (server-setup)', self.ok('get_catalog')['platforms'])
        shop = self.ok('get_project', {'project': 'rental-shop'})            # runs on the VPS: sees its docs
        self.assertTrue(shop['platform_docs']['Cloud VPS (cloud-vps)'][0].startswith('Server setup (server-setup)'))
        self.assertNotIn('docs', shop)                                        # its own: none
        self.assertEqual(self.ok('set_project_doc', {'platform': 'cloud-vps', 'doc': 'Server setup',
                                                     'body': '- Debian 12'})['result'], 'unchanged')
        # A project's doc may share the title: each owner has its own.
        self.assertEqual(self.ok('set_project_doc', {'project': 'rental-shop', 'doc': 'Server setup',
                                                     'body': 'x'})['result'], 'created')

    def test_refusals(self):
        self.refused('get_project_doc', {'project': 'rental-shop', 'doc': 'Nope'}, 'has no doc named "Nope"')
        self.refused('get_project_doc', {'platform': 'cloud-vps', 'doc': 'Nope'}, 'Cloud VPS has no doc named "Nope"')
        self.refused('set_project_doc', {'project': 'rental-shop', 'doc': 'Keys',
                                         'body': 'gh' + 'p_' + 'a1B2c3D4e5' * 4}, 'Nothing was saved')
        self.refused('set_project_doc', {'doc': 'Lost', 'body': 'x'}, 'Name a project or a platform')
        self.refused('set_project_doc', {'project': 'rental-shop', 'platform': 'cloud-vps', 'doc': 'Both',
                                         'body': 'x'}, 'Name a project or a platform')
        self.assertFalse(CatalogChange.objects.exists())


class FakeVerifier:
    async def verify_token(self, token):
        if token != 'good':
            return None
        user = await User.objects.aget(username='ann')
        return AccessToken(token=token, client_id='claude', scopes=['openid', 'profile', 'email'],
                           resource=RESOURCE, claims={'user_id': user.pk})


MCP_HEADERS = {'Accept': 'application/json, text/event-stream'}
CATALOG_CALL = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'get_catalog', 'arguments': {}}}


@override_settings(**CONNECTOR_SETTINGS)
class HttpTests(TransactionTestCase):
    """Over HTTP, as Claude calls it. The app runs in another thread, so the data must be
    committed (TransactionTestCase)."""

    def setUp(self):
        User.objects.create(username='ann')

    def http(self, host=SITE):
        return TestClient(http_app(token_verifier=FakeVerifier()), base_url=host)

    def test_no_token_is_a_401_pointing_at_the_metadata(self):
        with self.http() as c:
            response = c.post('/mcp', json=CATALOG_CALL, headers=MCP_HEADERS)
            self.assertEqual(response.status_code, 401)
            self.assertIn(f'resource_metadata="{SITE}/.well-known/oauth-protected-resource/mcp"',
                          response.headers['www-authenticate'])
            metadata = c.get('/.well-known/oauth-protected-resource/mcp').json()
        self.assertEqual(metadata['resource'], RESOURCE)
        self.assertEqual(metadata['authorization_servers'], [ISSUER])

    def test_a_good_token_calls_the_tool(self):
        with self.http() as c:
            response = c.post('/mcp', json=CATALOG_CALL, headers={**MCP_HEADERS, 'Authorization': 'Bearer good'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['result']['isError'])

    def test_a_bad_token_is_refused(self):
        with self.http() as c:
            response = c.post('/mcp', json=CATALOG_CALL, headers={**MCP_HEADERS, 'Authorization': 'Bearer bad'})
        self.assertEqual(response.status_code, 401)

    def test_another_host_name_is_refused(self):
        with self.http(host='https://evil.example') as c:
            response = c.post('/mcp', json=CATALOG_CALL, headers={**MCP_HEADERS, 'Authorization': 'Bearer good'})
        self.assertIn(response.status_code, (400, 421))


class CommandTests(TestCase):
    @override_settings(DEBUG=False)
    def test_dev_user_needs_debug(self):
        with self.assertRaisesMessage(CommandError, 'development only'):
            call_command('mcp_serve', dev_user='ann')

    @override_settings(**{**CONNECTOR_SETTINGS, 'MCP_INTROSPECTION_CLIENT_SECRET': ''})
    def test_refuses_to_start_half_configured(self):
        with self.assertRaisesMessage(CommandError, 'MCP_INTROSPECTION_CLIENT_SECRET'):
            call_command('mcp_serve')


class StandardsToolTests(DemoCatalog):
    def text(self, arguments=None):
        result = self.call('get_standards', arguments)
        self.assertFalse(result.is_error, result.content[0].text if result.content else '')
        self.assertIsNone(result.structured_content)       # Markdown to read, not JSON
        return result.content[0].text

    def test_the_list_of_sections(self):
        doc = self.text()
        self.assertTrue(doc.startswith('# Coding standards\n\nThe user’s own rules for their projects, in 6 sections.'))
        self.assertIn('- **Python and Django** (`python-and-django`): Settings, tests and migrations in the Django '
                      'projects. _Only for projects with technologies Django, Python._', doc)

    def test_the_sections_for_a_project(self):
        doc = self.text({'project': 'Rental shop'})
        self.assertTrue(doc.startswith('# Coding standards for Rental shop (rental-shop)\n\n5 of the 6 sections are for it.'))
        for title in ('Read this first', 'Security', 'Python and Django', 'On the home server', 'Acme Rentals'):
            self.assertIn(f'\n## {title}\n', doc)
        self.assertNotIn('## WordPress sites', doc)
        self.assertIn('WordPress sites (`wordpress-sites`)', doc)
        self.assertEqual(self.ok('get_project', {'project': 'rental-shop'})['standards'],
                         ['Read this first', 'Security', 'Python and Django', 'On the home server', 'Acme Rentals'])

    def test_a_project_not_in_the_catalog_yet_by_its_technologies(self):
        doc = self.text({'technologies': ['wordpress', 'Rust']})
        self.assertTrue(doc.startswith('# Coding standards for a project using WordPress, Rust\n\n3 of the 6'))
        self.assertIn('No section is about Rust: not in the catalog.', doc)
        self.assertIn('## WordPress sites', doc)
        self.assertFalse(Technology.objects.filter(name='Rust').exists())     # reading creates nothing

    def test_one_section(self):
        self.assertTrue(self.text({'section': 'SECURITY'}).startswith('## Security\n\n_For every project. Updated '))
        self.assertIn('## Python and Django', self.text({'section': 'python-and-django'}))
        self.refused('get_standards', {'section': 'secur'}, 'No section of the standards is named "secur"',
                     'Did you mean "Security" (security)')
        self.refused('get_standards', {'section': 'Payments'}, 'get_standards lists them')
        self.refused('get_standards', {'section': 'security', 'project': 'rental-shop'}, 'Pass section alone')

    def test_it_only_reads(self):
        self.text({'project': 'rental-shop'})
        self.assertFalse(CatalogChange.objects.exists())
