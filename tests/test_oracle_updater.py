"""Failure-path checks without touching SSH, GitHub or the real VPS."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('oracle_updater',Path(__file__).resolve().parents[1]/'deploy/oracle/updater.py')
updater=importlib.util.module_from_spec(spec);spec.loader.exec_module(updater)


class UpdateTransactionTests(unittest.TestCase):
    def test_system_scope_uses_fixed_sudo_unit_only(self):
        updater.atomic(self.root/'config.json', {'url':'https://example.com','branch':'feat/oracle-server','serviceScope':'system'})
        with patch.object(updater,'run') as run:
            updater.service('start')
            run.assert_called_once_with('sudo','-n','systemctl','start',updater.UNIT)

    def test_unknown_service_scope_is_rejected(self):
        updater.atomic(self.root/'config.json', {'url':'https://example.com','branch':'feat/oracle-server','serviceScope':'other'})
        with patch.object(updater,'run') as run:
            with self.assertRaisesRegex(RuntimeError,'scope'):updater.service('start')
            run.assert_not_called()

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        (self.root/'shared/data').mkdir(parents=True)
        (self.root/'releases').mkdir()
        self.old=self.root/'releases'/('a'*40);self.old.mkdir()
        self.new=self.root/'releases'/('b'*40);self.new.mkdir()
        self.pointer=self.old
        self.links=[]
        patcher=patch.object(updater,'ROOT',self.root);patcher.start();self.addCleanup(patcher.stop)

    def fake_link(self,name,target):
        self.links.append((name,target))
        if name=='current':self.pointer=target

    def test_busy_service_is_never_stopped(self):
        with patch.object(updater,'release_path',return_value=self.old),patch.object(updater,'verify_service'),patch.object(updater,'deployment',return_value={'busy':True}),patch.object(updater,'run') as run:
            with self.assertRaisesRegex(RuntimeError,'active'):updater.activate(self.new,{'url':'https://example.com'})
            run.assert_not_called()
        self.assertFalse((self.root/'shared/data/.maintenance').exists())

    def test_failed_new_health_recovers_old_code_without_touching_data(self):
        data=self.root/'shared/data/keep.bin';data.write_bytes(b'keep')
        checks=[]
        def health(sha,url):
            checks.append(sha)
            if sha==self.new.name:raise RuntimeError('new health failed')
        with patch.object(updater,'release_path',return_value=self.old),patch.object(updater,'verify_service'),patch.object(updater,'deployment',return_value={'busy':False}),patch.object(updater,'run'),patch.object(updater,'link',side_effect=self.fake_link),patch.object(updater,'health',side_effect=health),patch.object(updater,'config',return_value={'url':'https://example.com'}):
            with self.assertRaisesRegex(RuntimeError,'new health'):updater.activate(self.new,{'url':'https://example.com'})
        self.assertEqual(self.pointer,self.old);self.assertEqual(checks,[self.new.name,self.old.name])
        self.assertFalse((self.root/'transaction.json').exists())
        self.assertEqual(data.read_bytes(),b'keep')

    def test_success_records_previous_and_removes_maintenance(self):
        with patch.object(updater,'release_path',return_value=self.old),patch.object(updater,'verify_service'),patch.object(updater,'deployment',return_value={'busy':False}),patch.object(updater,'run'),patch.object(updater,'link',side_effect=self.fake_link),patch.object(updater,'health'):
            updater.activate(self.new,{'url':'https://example.com'})
        self.assertEqual(self.links,[('current',self.new),('previous',self.old)])
        self.assertFalse((self.root/'transaction.json').exists())
        self.assertFalse((self.root/'shared/data/.maintenance').exists())

    def test_same_revision_checks_health_without_restart(self):
        with patch.object(updater,'release_path',return_value=self.old),patch.object(updater,'run') as run,patch.object(updater,'health') as health:
            updater.activate(self.old,{'url':'https://example.com'})
            run.assert_not_called();health.assert_called_once()

    def test_dirty_repository_prevents_fetch_or_install(self):
        with patch.object(updater,'run',return_value=SimpleNamespace(stdout=' M app/main.py')) as run:
            with self.assertRaisesRegex(RuntimeError,'local changes'):updater.prepare({'branch':'main'})
            self.assertEqual(run.call_count,1)

    def test_corrupt_recovery_target_is_rejected(self):
        updater.atomic(self.root/'transaction.json',{'old':str(self.root.parent/'other-project')})
        with patch.object(updater,'run') as run:
            with self.assertRaisesRegex(RuntimeError,'Invalid recovery'):updater.recover()
            run.assert_not_called()

    def test_repeated_stop_is_safe(self):
        with patch.object(updater,'verify_service'),patch.object(updater,'release_path',return_value=self.old),patch.object(updater,'run',return_value=SimpleNamespace(stdout='inactive\n')) as run,patch.object(updater,'deployment') as deployment:
            updater.control('stop');updater.control('stop')
            deployment.assert_not_called();self.assertEqual(run.call_count,2)

    def test_release_cleanup_retains_current_previous_and_one_more(self):
        third=self.root/'releases'/('c'*40);third.mkdir()
        fourth=self.root/'releases'/('d'*40);fourth.mkdir()
        unrelated=self.root/'releases'/'operator-notes';unrelated.mkdir()
        with patch.object(updater,'release_path',side_effect=lambda name:self.new if name=='current' else self.old):
            updater.prune_releases()
        self.assertTrue(self.old.exists());self.assertTrue(self.new.exists());self.assertTrue(unrelated.exists())
        self.assertEqual(sum(p.exists() for p in (third,fourth)),1)
