"""The backup agent (deploy/backup_agent.py): what it picks, and that it never uploads unencrypted."""
import importlib.util
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from unittest import TestCase, mock

AGENT_PATH = Path(__file__).resolve().parents[2] / 'deploy' / 'backup_agent.py'
spec = importlib.util.spec_from_file_location('backup_agent', AGENT_PATH)
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)

RECIPIENT = 'age1' + 'q' * 58


class Folder(TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def file(self, name, age_seconds, folder=None):
        path = (folder or self.dir) / name
        path.write_bytes(b'dump')
        then = time.time() - age_seconds
        os.utime(path, (then, then))
        return path


class NewestFileTests(Folder):
    def test_the_newest_finished_file_of_its_kind_only(self):
        self.file('shop_2026-12-10.sql.gz', 2 * 86400)
        expected = self.file('shop_2026-12-11.sql.gz', 3600)
        self.file('backup.log', 3000)                             # the dump script's log, written after the dump
        self.file('shop_2026-12-12.sql.gz', 60)                   # still being written, maybe
        self.file('shop_2026-12-12.sql.gz.part', 3600 - 1)
        self.file('.hidden.sql.gz', 1800)
        (self.dir / 'link.sql.gz').symlink_to('/etc/hostname')
        self.assertEqual(agent.pick_newest(self.dir, '*.sql.gz', 36), expected)
        self.assertEqual(agent.file_suffix(expected), '.sql.gz')

    def test_too_old_means_the_dumps_have_stopped(self):
        self.file('shop_2026-12-01.sql.gz', 10 * 86400)
        self.file('backup.log', 3600)                             # a log still written doesn't count
        with self.assertRaisesRegex(agent.JobError, 'still running'):
            agent.pick_newest(self.dir, '*.sql.gz', 36)
        empty = self.dir / 'empty'
        empty.mkdir()
        with self.assertRaisesRegex(agent.JobError, 'no finished file matching'):
            agent.pick_newest(empty, '*.sql.gz', 36)

    def test_the_source_names_which_files_count(self):
        self.assertEqual(agent.split_newest('/backup/shop/*.sql.gz'), ('/backup/shop', '*.sql.gz'))
        self.assertEqual(agent.split_newest('/backup/shop/shop_????-??-??.dump'), ('/backup/shop', 'shop_????-??-??.dump'))
        for bad in ('/backup/shop', '/backup/shop/', '/*.sql.gz', '/backup/*/x.sql.gz', '/backup/shop/[ab].sql',
                    '/backup/shop/-*.sql', 'backup/*.gz'):
            with self.assertRaises(agent.JobError, msg=bad):
                agent.split_newest(bad)


class UploadTests(Folder):
    def setUp(self):
        super().setUp()
        self.source = self.dir / 'backup'
        self.source.mkdir()
        self.file('shop_2026-12-11.sql.gz', 3600, folder=self.source)
        self.cfg = {'gateway': 'https://gateway.example', 'token': 't', 'source_roots': [self.dir.resolve()],
                    'target_roots': [self.dir.resolve()], 'credentials_dir': str(self.dir), 'work_dir': str(self.dir),
                    'upload_recipients': [RECIPIENT]}
        self.targets = {7: {'id': 7, 'name': 'offsite', 'stored_by': 'gateway'}}
        self.job = {'id': 1, 'slug': 'shop-db', 'kind': 'newest', 'source': f'{self.source}/*.sql.gz', 'credentials': '',
                    'excludes': [], 'folder': 'shop', 'prefix': 'shop', 'targets': [7], 'max_age_hours': 36,
                    'uploads': [{'target': 7, 'ticket': 'one-time'}]}

    def test_recipients_are_required_and_must_be_age_keys(self):
        self.assertEqual(agent.upload_recipients(self.cfg), [RECIPIENT])
        post_quantum = 'age1pq1' + 'q' * 1952
        self.assertEqual(agent.upload_recipients({**self.cfg, 'upload_recipients': [post_quantum]}), [post_quantum])
        for bad in ([], ['ssh-ed25519 AAAA…'], ['age1short'], ['age1pq1short'], ['age1pq1' + 'b' * 1952]):
            with self.assertRaises(agent.JobError):
                agent.upload_recipients({**self.cfg, 'upload_recipients': bad})

    def test_without_recipients_nothing_is_made_or_sent(self):
        with mock.patch.object(agent, 'send') as send:
            report = agent.run_job(self.job, self.targets, {**self.cfg, 'upload_recipients': []}, lambda m: None)
        self.assertEqual(report['status'], 'failed')
        self.assertIn('unencrypted', report['error'])
        send.assert_not_called()

    def test_an_upload_only_job_encrypts_sends_with_its_ticket_and_leaves_nothing(self):
        sent = {}

        def fake_encrypt(cfg, src, out):
            out.write_bytes(b'age-encryption.org/v1\n' + src.read_bytes())

        def fake_urlopen(request, timeout):
            sent.update(url=request.full_url, headers=dict(request.header_items()), body=request.data.read())
            response = mock.MagicMock()
            response.__enter__.return_value.read.return_value = json.dumps({'path': '/uploads/x.age'}).encode()
            return response

        with mock.patch.object(agent, 'encrypt', fake_encrypt), \
                mock.patch.object(agent.urllib.request, 'urlopen', fake_urlopen):
            report = agent.run_job(self.job, self.targets, self.cfg, lambda m: None)
        self.assertEqual(report['status'], 'ok', report)
        self.assertIn('job=1&target=7&suffix=.sql.gz', sent['url'])
        self.assertEqual(sent['headers']['X-upload-ticket'], 'one-time')
        self.assertTrue(sent['body'].startswith(b'age-encryption.org/v1\n'))
        self.assertEqual(int(sent['headers']['Content-length']), len(sent['body']))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ['backup'])     # no scratch left

    def test_no_ticket_no_upload(self):
        report = agent.run_job({**self.job, 'uploads': []}, self.targets, self.cfg, lambda m: None)
        self.assertEqual(report['status'], 'failed')
        self.assertIn('no upload ticket', report['error'])
