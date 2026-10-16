import threading
import unittest
from unittest.mock import Mock
from app.services.errors import DownloadFailure
from app.services.recovery import RecoveryBudget, selection_key, verify_identity

class RecoveryTests(unittest.TestCase):
    def test_one_budget_bounds_nested_attempts(self):
        budget=RecoveryBudget(max_attempts=2)
        budget.media_attempt(); budget.media_attempt()
        self.assertFalse(budget.can_retry(DownloadFailure('network')))
        with self.assertRaises(DownloadFailure):budget.media_attempt()
        for code in ('storage','unsafe_url','processing','integrity','login_required','access_denied'):
            self.assertFalse(RecoveryBudget().can_retry(DownloadFailure(code)))

    def test_wait_reports_and_can_be_cancelled(self):
        cancel=threading.Event();report=Mock(side_effect=lambda *a,**k:cancel.set())
        budget=RecoveryBudget(cancel=cancel,report=report)
        with self.assertRaises(DownloadFailure) as cm:budget.wait(DownloadFailure('network'),1)
        self.assertEqual(cm.exception.code,'cancelled')

    def test_total_deadline_includes_waits(self):
        now=[0]
        def sleep(seconds):now[0]+=seconds
        report=Mock();budget=RecoveryBudget(seconds=7,clock=lambda:now[0],sleep=sleep,report=report)
        budget.wait(DownloadFailure('network'),1)
        budget.wait(DownloadFailure('network'),2)
        self.assertAlmostEqual(now[0],3)
        with self.assertRaises(DownloadFailure) as cm:budget.wait(DownloadFailure('rate_limited'),3)
        self.assertEqual(cm.exception.code,'timeout')

    def test_refresh_must_preserve_work_and_selected_tracks(self):
        verify_identity({'id':'a','extractor':'test'},{'id':'a','extractor':'test'})
        for current in ({'id':'b','extractor':'test'},{'id':'a','extractor':'other'}):
            with self.assertRaises(DownloadFailure):verify_identity({'id':'a','extractor':'test'},current)
        first={'format_id':'720','width':1280,'height':720,'url':'https://one'}
        self.assertEqual(selection_key(first),selection_key({**first,'url':'https://two'}))
        self.assertNotEqual(selection_key(first),selection_key({**first,'height':1080}))

if __name__=='__main__':unittest.main()

class RetryAfterTests(unittest.TestCase):
    def test_server_retry_after_is_respected_or_auto_retry_stops(self):
        budget=RecoveryBudget()
        failure=DownloadFailure('rate_limited');failure.retry_after=120
        with self.assertRaises(DownloadFailure) as cm:budget.wait(failure,1)
        self.assertEqual(cm.exception.code,'rate_limited')
        from app.services.errors import classify
        error=RuntimeError('HTTP Error 429');error.headers={'Retry-After':'30'}
        self.assertEqual(classify(error).retry_after,30)

class DownloadRecoveryFlow(unittest.TestCase):
    def run_flow(self, new_id='same', error='HTTP Error 410'):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app.services import download_manager as dm
        class YDL:
            serial=0
            def __init__(self,opts): self.params=opts;self.serial=YDL.serial;YDL.serial+=1
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def extract_info(self,*args,**kwargs):
                return {'id':'same' if self.serial==0 else new_id,'extractor':'fixture','duration':2,
                        'formats':[{'format_id':'720','url':'https://cdn.example/v','width':1280,'height':720,'ext':'mp4','vcodec':'h264','acodec':'aac'}]}
            def process_ie_result(self,info,download):
                list(self.params['format'](info));self.params['orbit_recovery'].media_attempt()
                output=Path(self.params['outtmpl'].replace('%(ext)s','mp4'))
                if self.serial:
                    assert not output.exists(), 'old partial output was reused'
                    output.write_bytes(b'complete')
                else:
                    output.write_bytes(b'partial');raise RuntimeError(error)
        with tempfile.TemporaryDirectory() as folder, patch.object(dm,'TEMP_DIR',Path(folder)), patch.object(dm,'SecureYoutubeDL',YDL), patch.object(dm,'_probe'), patch.object(RecoveryBudget,'wait'):
            return dm._sync_download('https://public.example/v',str(Path(folder)/'test.%(ext)s'),'720')

    def test_expired_media_is_reparsed_and_partial_discarded(self):
        self.run_flow()

    def test_refresh_rejects_changed_work(self):
        with self.assertRaises(DownloadFailure) as cm:self.run_flow(new_id='other')
        self.assertEqual(cm.exception.code,'integrity')

    def test_permanent_failure_does_not_loop(self):
        with self.assertRaises(DownloadFailure) as cm:self.run_flow(error='HTTP Error 403')
        self.assertEqual(cm.exception.code,'access_denied')
