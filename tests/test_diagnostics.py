import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import diagnostics as d
from app.main import app
from app.services.errors import DownloadFailure


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {'FREDDEAZY_DATA_DIR': self.temp.name, 'FREDDEAZY_MODE':'local', 'ORBIT_API_KEY':''})
        self.env.start()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.env.stop)

    def test_report_contains_stack_version_and_no_sensitive_url(self):
        try:
            raise RuntimeError('request https://user:pass@example.com/file?token=secret failed\nCookie: abc=secret\nAuthorization: Bearer secret')
        except Exception as exc:
            identifier = d.record_error(exc, phase='validating', context={'task_id':'job1','url':'secret'})
        content = d.report_path(identifier).read_text(encoding='utf-8')
        self.assertNotIn('secret', content)
        self.assertNotIn('user:pass', content)
        report = json.loads(content)
        self.assertEqual(report['phase'], 'validating')
        self.assertEqual(report['context'], {'task_id':'job1'})
        self.assertEqual(report['exceptions'][0]['frames'][-1]['function'], 'test_report_contains_stack_version_and_no_sensitive_url')
        self.assertIn('revision', report['build'])

    def test_rotation_and_duplicate(self):
        with patch.object(d, 'MAX_REPORTS', 3):
            for _ in range(8): d.record_error(RuntimeError('failure'))
        self.assertEqual(len(list(d.reports_dir().glob('*.json'))), 3)
        exc = RuntimeError('once')
        self.assertEqual(d.record_error(exc), d.record_error(exc))

    def test_old_reports_removed_on_next_error_and_recent_only_current_session(self):
        identifier = d.record_error(RuntimeError('old'))
        os.utime(d.report_path(identifier), (0, 0))
        new_id = d.record_error(RuntimeError('new'))
        self.assertIsNone(d.report_path(identifier))
        self.assertEqual(TestClient(app).get('/api/diagnostics/recent').json()['report_ids'], [new_id])

    def test_frontend_size_and_rate_limit(self):
        from app.diagnostic_api import _recent
        _recent.clear()
        client = TestClient(app)
        self.assertEqual(client.post('/api/diagnostics/frontend', content='a'*8193).status_code,413)
        self.assertEqual(client.post('/api/diagnostics/frontend', json=[]).status_code,422)
        try:
            for _ in range(10):
                self.assertEqual(client.post('/api/diagnostics/frontend',json={'message':'fixture'}).status_code,200)
            self.assertEqual(client.post('/api/diagnostics/frontend',json={'message':'fixture'}).status_code,429)
        finally:
            _recent.clear()

    def test_recent_ignores_reports_from_other_processes_even_with_new_mtime(self):
        identifier=d.record_error(RuntimeError('current service'))
        foreign='f'*32
        content=json.loads(d.report_path(identifier).read_text(encoding='utf-8'))
        content['report_id']=foreign
        (d.reports_dir()/('error-'+foreign+'.json')).write_text(json.dumps(content),encoding='utf-8')
        self.assertEqual(TestClient(app).get('/api/diagnostics/recent').json()['report_ids'],[identifier])

    def test_expected_upgrade_rejection_does_not_create_error_report(self):
        response=TestClient(app).post('/api/system/update')
        self.assertEqual(response.status_code,409)
        self.assertNotIn('report_id',response.json())
        self.assertEqual(list(d.reports_dir().glob('error-*.json')),[])

    def test_write_failure_keeps_original_failure(self):
        with patch.object(Path, 'mkdir', side_effect=PermissionError()):
            failure = d.record_failure(DownloadFailure('integrity'))
        self.assertEqual(failure.code, 'integrity')
        self.assertNotIn('report_id', failure.public())

    def test_worker_id_survives_protocol_and_does_not_duplicate(self):
        failure = d.record_failure(RuntimeError('ffmpeg not found'))
        copied = DownloadFailure.from_public(failure.public())
        self.assertEqual(d.record_failure(copied).report_id, failure.report_id)
        self.assertEqual(len(list(d.reports_dir().glob('*.json'))), 1)

    def test_cancel_is_not_error_report(self):
        self.assertFalse(getattr(d.record_failure(DownloadFailure('cancelled')), 'report_id', None))

    def test_download_and_open_security(self):
        identifier = d.record_error(RuntimeError('test'))
        client = TestClient(app)
        self.assertEqual(client.get('/api/diagnostics/' + identifier).status_code, 200)
        with patch('app.diagnostic_api.reveal_report') as reveal:
            self.assertEqual(client.post('/api/diagnostics/' + identifier + '/open-folder').status_code, 403)
            self.assertEqual(client.post('/api/diagnostics/' + identifier + '/open-folder', headers={'Origin':'http://evil.test'}).status_code, 403)
            self.assertEqual(client.post('/api/diagnostics/' + identifier + '/open-folder', headers={'Origin':'http://testserver'}).status_code, 200)
            reveal.assert_called_once_with(identifier)
        self.assertIsNone(d.report_path('../anything'))
        with patch.dict(os.environ, {'FREDDEAZY_MODE':'server','ORBIT_API_KEY':'test-key'}):
            response = client.post('/api/diagnostics/' + identifier + '/open-folder', headers={'Origin':'http://testserver','X-API-Key':'test-key'})
            self.assertEqual(response.status_code,403)

    def test_frontend_and_parse_error_auto_report(self):
        from app.extractors.base import ParsedResult
        client = TestClient(app)
        response = client.post('/api/diagnostics/frontend', json={'message':'bad https://example.com/?secret=xyz','stack':'line 1'})
        self.assertEqual(response.status_code,200)
        self.assertNotIn('xyz', d.report_path(response.json()['report_id']).read_text())
        with patch('app.main.route_and_parse', return_value=ParsedResult(status='error',platform='generic',platform_name='test',error='network timed out')):
            result = client.post('/api/parse',json={'url':'https://example.com'}).json()
        self.assertIsNotNone(d.report_path(result['error_info']['report_id']))

    def test_native_reveal_uses_fixed_report_path_no_shell(self):
        identifier = d.record_error(RuntimeError('test'))
        with patch.object(sys,'platform','win32'), patch('subprocess.Popen') as launch:
            d.reveal_report(identifier)
        self.assertEqual(launch.call_args.args[0], ['explorer.exe','/select,' + str(d.report_path(identifier))])
        self.assertNotIn('shell', launch.call_args.kwargs)

    def test_startup_failure_is_saved_in_source_and_desktop(self):
        from app.launcher import main
        for mode in ('local','desktop'):
            with patch('app.launcher._main',side_effect=OSError('port unavailable')), patch('app.diagnostics.startup_prompt') as prompt:
                self.assertEqual(main(default_mode=mode),1)
                self.assertIsNotNone(d.report_path(prompt.call_args.args[0]))

class AsyncDiagnosticTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_job_keeps_report_after_restartable_state(self):
        from app.services import jobs
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'FREDDEAZY_DATA_DIR':folder}), patch.object(jobs.dm,'prepare_download', side_effect=RuntimeError('ffmpeg not found')):
            job = await jobs.create_job('https://example.com/v','test','720',False)
            await jobs._jobs[job['id']]['task']
            result = jobs.snapshot(job['id'])
            self.assertEqual(result['status'],'error')
            identifier = result['error_info']['report_id']
            self.assertIsNotNone(d.report_path(identifier))
            self.assertEqual(json.loads(d.report_path(identifier).read_text())['context']['task_id'],job['id'])
            jobs._jobs.pop(job['id'])
            self.assertIsNotNone(d.report_path(identifier))


if __name__ == '__main__': unittest.main()
