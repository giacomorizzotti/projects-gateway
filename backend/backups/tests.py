import hashlib
import os
import shutil
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from catalog.models import Platform
from monitoring import attention
from . import planning, uploads
from .models import BackupAgent, BackupJob, BackupRun, BackupTarget, JobTarget

ROME = ZoneInfo('Europe/Rome')


def at(*args):
    return datetime(*args, tzinfo=ROME)


class Fixture(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.platform = Platform.objects.create(name='Home server', slug='home-server', kind='home_server')
        cls.other = Platform.objects.create(name='VPS', slug='vps', kind='vps')
        cls.local = BackupTarget.objects.create(platform=cls.platform, name='disk', path='/home/backups')
        cls.share = BackupTarget.objects.create(platform=cls.platform, name='share', path='/media/share/backup',
                                                mount='/media/share')
        cls.job = BackupJob.objects.create(slug='db', name='DB', platform=cls.platform, kind='mysql', source='app',
                                           credentials='app.cnf', folder='app/db', prefix='app',
                                           frequency='daily', hour=0)
        BackupJob.objects.filter(pk=cls.job.pk).update(created_at=at(2026, 11, 1, 12))
        cls.job.refresh_from_db()
        JobTarget.objects.create(job=cls.job, target=cls.local, position=0)
        JobTarget.objects.create(job=cls.job, target=cls.share, position=1)

    def run_at(self, when, status='ok', **kw):
        return BackupRun.objects.create(job=self.job, started_at=when, finished_at=when + timedelta(minutes=1),
                                        status=status, **kw)


class ScheduleTests(Fixture):
    def test_slots(self):
        job = BackupJob(frequency='weekly', hour=0)
        self.assertEqual(planning.last_slot(job, at(2026, 11, 13, 10)), at(2026, 11, 8, 0))     # the Sunday before
        self.assertEqual(planning.next_slot(job, at(2026, 11, 13, 10)), at(2026, 11, 15, 0))
        job.frequency = 'monthly'
        self.assertEqual(planning.last_slot(job, at(2026, 11, 13, 10)), at(2026, 11, 1, 0))
        self.assertEqual(planning.next_slot(job, at(2026, 12, 13, 10)), at(2027, 1, 1, 0))
        job.frequency, job.hour = 'daily', 3
        self.assertEqual(planning.last_slot(job, at(2026, 11, 13, 2)), at(2026, 11, 12, 3))
        job.frequency = 'yearly'
        self.assertEqual(planning.last_slot(job, at(2026, 11, 13, 2)), at(2026, 1, 1, 3))

    def test_due_after_each_scheduled_time_once(self):
        self.assertEqual(planning.is_due(self.job, at(2026, 11, 13, 0, 10)), (True, False))
        self.run_at(at(2026, 11, 13, 0, 10))
        self.assertEqual(planning.is_due(self.job, at(2026, 11, 13, 0, 25)), (False, False))
        self.assertEqual(planning.is_due(self.job, at(2026, 11, 14, 0, 5)), (True, False))

    def test_a_new_job_waits_for_its_first_scheduled_time(self):
        BackupJob.objects.filter(pk=self.job.pk).update(created_at=at(2026, 11, 13, 9))
        self.job.refresh_from_db()
        self.assertEqual(planning.is_due(self.job, at(2026, 11, 13, 10)), (False, False))
        self.assertEqual(planning.is_due(self.job, at(2026, 11, 14, 0, 5)), (True, False))

    def test_back_up_now_even_when_not_scheduled(self):
        self.run_at(at(2026, 11, 13, 0, 10))
        self.job.enabled, self.job.requested_at = False, at(2026, 11, 13, 9)
        self.assertEqual(planning.is_due(self.job, at(2026, 11, 13, 9, 5)), (True, True))
        self.run_at(at(2026, 11, 13, 9, 10))
        self.assertEqual(planning.is_due(self.job, at(2026, 11, 13, 9, 15)), (False, False))

    def test_problems(self):
        self.assertEqual(planning.job_problem(self.job, at(2026, 11, 13, 4))[0], 'danger')           # missed
        self.assertIsNone(planning.job_problem(self.job, at(2026, 11, 13, 2)))                       # within grace
        self.run_at(at(2026, 11, 13, 0, 10), status='failed', error='mysqldump failed')
        self.assertIn('mysqldump failed', planning.job_problem(self.job, at(2026, 11, 13, 4))[1])
        self.run_at(at(2026, 11, 13, 0, 20), status='partial',
                    files=[{'target': 1, 'path': '/x', 'ok': False, 'error': 'not mounted'}])
        self.assertEqual(planning.job_problem(self.job, at(2026, 11, 13, 4)), (
            'warning', 'Made, but not copied everywhere (13 Nov 00:20): not mounted'))
        self.job.enabled = False
        BackupRun.objects.all().delete()
        self.assertIsNone(planning.job_problem(self.job, at(2026, 11, 20)))        # not scheduled: never missed


class AgentApiTests(Fixture):
    def setUp(self):
        self.token = BackupAgent.issue(self.platform)
        self.api = APIClient()
        self.api.credentials(HTTP_AUTHORIZATION=f'Agent {self.token}')

    def test_a_token_is_needed_and_only_its_hash_is_kept(self):
        self.assertEqual(APIClient().post('/api/agent/checkin/', {}, format='json').status_code, 401)
        bad = APIClient()
        bad.credentials(HTTP_AUTHORIZATION='Agent nope')
        self.assertEqual(bad.post('/api/agent/checkin/', {}, format='json').status_code, 401)
        self.assertNotIn(self.token, str(BackupAgent.objects.values_list()))

    def test_checkin_gives_this_platforms_plan_only(self):
        BackupJob.objects.create(slug='vps-db', name='x', platform=self.other, kind='mysql', source='x',
                                 credentials='x.cnf', folder='x', prefix='x')
        plan = self.api.post('/api/agent/checkin/', {'version': '1.0', 'hostname': 'home-server'}, format='json').json()
        self.assertEqual([j['slug'] for j in plan['jobs']], ['db'])
        self.assertEqual(plan['jobs'][0]['targets'], [self.local.id, self.share.id])
        self.assertEqual({t['path'] for t in plan['targets']}, {'/home/backups', '/media/share/backup'})
        self.assertIsNotNone(BackupAgent.objects.get().last_seen_at)

    def test_runs_and_reports(self):
        report = {'job': self.job.id, 'started_at': '2026-11-13T00:00:05+01:00', 'finished_at': '2026-11-13T00:00:07+01:00',
                  'status': 'ok', 'size': 1234, 'sha256': 'a' * 64,
                  'files': [{'target': self.local.id, 'path': '/home/backups/app/db/x.sql.gz', 'ok': True}]}
        self.assertEqual(self.api.post('/api/agent/runs/', report, format='json').status_code, 201)
        other_job = BackupJob.objects.create(slug='vps-db', name='x', platform=self.other, kind='mysql', source='x',
                                             credentials='x.cnf', folder='x', prefix='x')
        self.assertEqual(self.api.post('/api/agent/runs/', {**report, 'job': other_job.id}, format='json').status_code, 404)
        self.assertEqual(self.api.post('/api/agent/report/', {'disk': {str(self.local.id): {'free': 1, 'total': 100}}},
                                       format='json').status_code, 204)
        # A user's login doesn't open the agent API, and an agent token doesn't open the user API.
        user = APIClient()
        user.force_authenticate(User.objects.create(username='me'))
        self.assertEqual(user.post('/api/agent/checkin/', {}, format='json').status_code, 403)
        self.assertEqual(self.api.get('/api/backups/').status_code, 401)


class UserApiTests(Fixture):
    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create(username='me'))

    def create(self, **kw):
        body = {'name': 'Code', 'platform': self.platform.id, 'kind': 'files', 'source': '/home/projects/x',
                'target_ids': [self.local.id], **kw}
        return self.api.post('/api/backup-jobs/', body, format='json')

    def test_create_with_defaults_and_back_up_now(self):
        r = self.create()
        self.assertEqual(r.status_code, 201, r.content)
        data = r.json()
        self.assertEqual((data['slug'], data['folder'], data['prefix']), ('code', 'code', 'code'))
        self.assertIn('*/node_modules/*', data['excludes'])
        self.assertEqual(self.api.post(f'/api/backup-jobs/{data["id"]}/run/').status_code, 202)
        self.assertIsNotNone(BackupJob.objects.get(pk=data['id']).requested_at)
        overview = self.api.get('/api/backups/').json()
        self.assertTrue(next(j for j in overview['jobs'] if j['id'] == data['id'])['waiting'])

    def test_nothing_that_could_become_an_option_or_escape_a_folder(self):
        errors = self.create(kind='mysql', source='--all-databases', credentials='../x.cnf').json()
        self.assertEqual(set(errors), {'source', 'credentials'})
        self.assertIn('folder', self.create(folder='../etc').json())
        self.assertIn('source', self.create(source='/home/projects/../etc').json())
        self.assertIn('excludes', self.create(excludes=['-T']).json())
        self.assertIn('target_ids', self.create(target_ids=[]).json())
        far = BackupTarget.objects.create(platform=self.other, name='vps', path='/backup')
        self.assertIn('target_ids', self.create(target_ids=[far.id]).json())


class AttentionTests(Fixture):
    def test_agent_and_space_problems(self):
        keys = lambda: {i['key']: i['severity'] for i in attention.items(at(2026, 11, 13, 4))}
        self.assertEqual(keys()['agent:home-server'], 'warning')                    # never checked in
        BackupAgent.issue(self.platform)
        BackupAgent.objects.update(last_seen_at=at(2026, 11, 13, 1),
                                   disk={str(self.local.id): {'free': 1024 ** 3, 'total': 100 * 1024 ** 3},
                                         str(self.share.id): {'error': '/media/share is not mounted'}})
        found = keys()
        self.assertEqual(found['agent:home-server'], 'danger')                      # silent for 3 hours
        self.assertEqual(found[f'target:{self.local.id}'], 'warning')              # 1 GB free
        self.assertEqual(found[f'target:{self.share.id}'], 'warning')
        self.assertEqual(found[f'backup-job:{self.job.id}'], 'danger')            # missed


class ApprovalTests(Fixture):
    """A job proposed through the Claude connector: nothing runs it until it's approved here."""

    def setUp(self):
        BackupJob.objects.filter(pk=self.job.pk).update(approved=False, requested_at=at(2026, 11, 13, 1))
        self.job.refresh_from_db()
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create(username='me'))

    def test_never_due_never_told_to_the_agent_and_shown_as_waiting(self):
        now = at(2026, 11, 13, 4)
        self.assertEqual(planning.is_due(self.job, now), (False, False))       # not even its "back up now"
        items = {i['key']: i['severity'] for i in attention.items(now)}
        self.assertEqual(items[f'backup-job:{self.job.id}'], 'warning')
        self.assertNotIn('agent:home-server', items)          # an unapproved job doesn't call for an agent
        agent = APIClient()
        agent.credentials(HTTP_AUTHORIZATION=f'Agent {BackupAgent.issue(self.platform)}')
        self.assertEqual(agent.post('/api/agent/checkin/', {}, format='json').json()['jobs'], [])
        self.assertIsNone(next(j for j in self.api.get('/api/backups/').json()['jobs'])['next_at'])

    def test_only_the_approve_action_approves(self):
        self.api.patch(f'/api/backup-jobs/{self.job.id}/', {'approved': True, 'notes': 'x'}, format='json')
        self.job.refresh_from_db()
        self.assertFalse(self.job.approved)
        r = self.api.post(f'/api/backup-jobs/{self.job.id}/approve/')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()['approved'])
        self.job.refresh_from_db()
        # Approved: the "back up now" asked for while it waited goes through.
        self.assertEqual(planning.is_due(self.job, at(2026, 11, 13, 4)), (True, True))

    def test_a_job_made_in_the_web_app_is_approved(self):
        body = {'name': 'Code', 'platform': self.platform.id, 'kind': 'files', 'source': '/home/projects/x',
                'target_ids': [self.local.id], 'approved': False}
        self.assertTrue(self.api.post('/api/backup-jobs/', body, format='json').json()['approved'])


class UploadTests(Fixture):
    """Another platform's agent uploads its runs, encrypted, to a target the gateway stores."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / uploads.MARKER).touch()
        self.enterContext(override_settings(BACKUP_UPLOAD_ROOT=str(self.root)))
        self.offsite = BackupTarget.objects.create(platform=self.platform, name='offsite', path=str(self.root / 'vps'),
                                                   stored_by='gateway', keep=2, keep_days=30)
        self.vps_job = BackupJob.objects.create(slug='shop-db', name='Shop DB', platform=self.other, kind='newest',
                                                source='/backup/shop/*.sql.gz', folder='shop', prefix='shop')
        JobTarget.objects.create(job=self.vps_job, target=self.offsite, position=0)
        self.token = BackupAgent.issue(self.other)
        self.web = APIClient()
        self.web.force_authenticate(User.objects.create(username='me'))

    def put(self, body, ticket=None, sha=None, job=None, target=None, token=None, suffix='.sql.gz'):
        job, target = job or self.vps_job, target or self.offsite
        if ticket is None:
            ticket = uploads.issue_tickets(job, [target])[0]['ticket']
        return Client().generic(
            'POST', f'/api/agent/upload/?job={job.id}&target={target.id}&suffix={suffix}', data=body,
            content_type='application/octet-stream', HTTP_AUTHORIZATION=f'Agent {token or self.token}',
            HTTP_X_UPLOAD_TICKET=ticket, HTTP_X_CONTENT_SHA256=sha or hashlib.sha256(body).hexdigest())

    def stored(self):
        return sorted(p.name for p in (self.root / 'vps' / 'shop').glob('*')) if (self.root / 'vps' / 'shop').exists() else []

    def test_an_encrypted_run_with_its_ticket_is_stored_under_a_name_the_gateway_gives(self):
        body = uploads.AGE_HEADER + b'x' * 100
        ticket = uploads.issue_tickets(self.vps_job, [self.offsite])[0]['ticket']
        r = self.put(body, ticket=ticket)
        self.assertEqual(r.status_code, 201, r.content)
        [name] = self.stored()
        self.assertRegex(name, r'^shop_UP_\d{14}\.sql\.gz\.age$')
        self.assertEqual((self.root / 'vps' / 'shop' / name).read_bytes(), body)
        self.assertEqual(self.put(body, ticket=ticket).status_code, 403)           # a ticket works once

    def test_what_is_refused_stores_nothing(self):
        body = uploads.AGE_HEADER + b'x' * 100
        self.assertEqual(self.put(body, ticket='made-up').status_code, 403)
        self.assertEqual(self.put(b'plain text, not encrypted' * 10).status_code, 400)
        self.assertEqual(self.put(body, sha='0' * 64).status_code, 400)
        self.assertEqual(self.put(body, suffix='/../../etc').status_code, 400)
        self.assertEqual(self.put(body, token=BackupAgent.issue(self.platform)).status_code, 404)  # not its job
        BackupJob.objects.filter(pk=self.vps_job.pk).update(approved=False)
        self.assertEqual(self.put(body).status_code, 404)                          # awaiting approval
        BackupJob.objects.filter(pk=self.vps_job.pk).update(approved=True)
        (self.root / uploads.MARKER).unlink()                                      # the share dropped
        self.assertEqual(self.put(body).status_code, 503)
        self.assertEqual(self.stored(), [])

    def test_checkin_gives_tickets_only_to_a_due_run_and_never_the_gateways_paths(self):
        agent = APIClient()
        agent.credentials(HTTP_AUTHORIZATION=f'Agent {self.token}')
        plan = agent.post('/api/agent/checkin/', {}, format='json').json()
        job = plan['jobs'][0]
        self.assertEqual((job['due'], job['uploads']), (False, []))
        self.assertEqual(plan['targets'], [{'id': self.offsite.id, 'name': 'offsite', 'stored_by': 'gateway'}])
        BackupJob.objects.filter(pk=self.vps_job.pk).update(requested_at=timezone.now())
        job = agent.post('/api/agent/checkin/', {}, format='json').json()['jobs'][0]
        self.assertTrue(job['due'])
        self.assertEqual([u['target'] for u in job['uploads']], [self.offsite.id])
        self.assertEqual(job['max_age_hours'], 36)

    def test_pruned_by_age_never_below_the_newest(self):
        folder = self.root / 'vps' / 'shop'
        folder.mkdir(parents=True)
        now = time.time()
        for i, days in enumerate([40, 35, 31, 2]):
            path = folder / f'shop_UP_2026010{i}000000.sql.gz.age'
            path.write_bytes(b'x')
            os.utime(path, (now - days * 86400, now - days * 86400))
        gone = uploads.prune(self.vps_job, self.offsite, folder)
        self.assertEqual(len(gone), 2)                 # 40 and 35 days old; at 31 it's one of the newest 2
        self.assertEqual(len(self.stored()), 2)
        # A flood of fresh uploads doesn't remove anything younger than keep_days.
        for i in range(5):
            (folder / f'shop_UP_2026020{i}000000.sql.gz.age').write_bytes(b'x')
        uploads.prune(self.vps_job, self.offsite, folder)
        self.assertIn('shop_UP_20260103000000.sql.gz.age', self.stored())

    def test_targets_and_jobs_in_the_web_app(self):
        make = lambda **kw: self.web.post('/api/backup-targets/', {'platform': self.platform.id, 'name': 'x', **kw},
                                          format='json')
        self.assertIn('path', make(path='/elsewhere', stored_by='gateway').json())
        self.assertIn('keep', make(path=str(self.root / 'a'), stored_by='gateway', keep_days=7).json())
        self.assertIn('mount', make(path=str(self.root / 'a'), stored_by='gateway', mount='/media/x').json())
        self.assertIn('keep_days', make(path='/home/backups/x', keep_days=7).json())
        self.assertEqual(make(path=str(self.root / 'a'), stored_by='gateway', keep=1, keep_days=7).status_code, 201)
        r = self.web.patch(f'/api/backup-targets/{self.offsite.id}/', {'stored_by': 'agent'}, format='json')
        self.assertIn('stored_by', r.json())                                       # jobs use it
        newest = lambda source: self.web.post('/api/backup-jobs/', {
            'name': 'VPS files', 'platform': self.other.id, 'kind': 'newest', 'source': source,
            'target_ids': [self.offsite.id]}, format='json')
        for bad in ('/backup/files', '/backup/files/', '/backup/*/x.tar.gz', '/backup/files/-*.tar.gz'):
            self.assertIn('source', newest(bad).json(), bad)                      # which files count, always
        job = newest('/backup/files/*.tar.gz')
        self.assertEqual(job.status_code, 201, job.content)                       # another platform's job may use it
        with override_settings(BACKUP_UPLOAD_ROOT=''):
            self.assertIn('stored_by', make(path=str(self.root / 'b'), stored_by='gateway').json())

    def test_the_page_and_attention_measure_the_gateways_own_targets(self):
        self.put(uploads.AGE_HEADER + b'x' * 100)
        overview = self.web.get('/api/backups/').json()
        target = next(t for t in overview['targets'] if t['id'] == self.offsite.id)
        self.assertIn('free', target['disk'])
        job = next(j for j in overview['jobs'] if j['id'] == self.vps_job.id)
        self.assertEqual(job['usage'][str(self.offsite.id)]['count'], 1)
        (self.root / uploads.MARKER).unlink()
        keys = {i['key'] for i in attention.items()}
        self.assertIn(f'target:{self.offsite.id}', keys)
