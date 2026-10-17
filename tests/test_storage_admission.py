import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from app.services import download_manager as dm
from app.services.storage_admission import WorkerLease, requirement
from app.services.recovery import RecoveryBudget
from app.services.errors import DownloadFailure

class StorageAdmissionTests(unittest.TestCase):
    def test_two_known_small_jobs_fit_default_budget(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(dm,'TEMP_DIR',Path(folder)),patch.object(dm,'_storage_reservations',{}):
            amount=requirement([10*1024*1024,1024*1024],dm.MAX_BYTES)
            dm.reserve_storage('a',amount);dm.reserve_storage('b',amount)
            self.assertEqual(len(dm._storage_reservations),2)
            dm.reserve_storage('a',amount) # resizing does not count itself twice

    def test_request_waits_until_other_owner_releases_budget(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(dm,'TEMP_DIR',Path(folder)),patch.object(dm,'MAX_DISK_BYTES',10000),patch.object(dm,'_storage_reservations',{'other':9000}):
            root=Path(folder);request_id='a'*32
            (root/'queued.storage-request.json').write_text(json.dumps({'id':request_id,'bytes':5000}))
            self.assertIsNone(dm._service_storage_request('queued',None))
            self.assertFalse((root/'queued.storage-grant.json').exists())
            dm.release_storage('other')
            self.assertEqual(dm._service_storage_request('queued',None),request_id)
            self.assertGreaterEqual(dm._storage_reservations['queued'],5000)

    def test_cancel_during_resource_wait_is_observed(self):
        with tempfile.TemporaryDirectory() as folder:
            cancel=threading.Event();budget=RecoveryBudget(cancel=cancel)
            lease=WorkerLease(folder,'queued',budget,lambda *a,**k:cancel.set(),512,enabled=True)
            with self.assertRaises(DownloadFailure) as cm:lease.select({'format_id':'one','filesize':10})
            self.assertEqual(cm.exception.code,'cancelled')

    def test_worker_unblocks_only_after_matching_parent_grant(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(dm,'TEMP_DIR',Path(folder)),patch.object(dm,'_storage_reservations',{}):
            lease=WorkerLease(folder,'fixture',RecoveryBudget(seconds=3),lambda *a,**k:None,512,enabled=True)
            errors=[]
            def work():
                try:lease.select({'format_id':'one','filesize':10})
                except Exception as exc:errors.append(exc)
            thread=threading.Thread(target=work);thread.start()
            try:
                for _ in range(100):
                    if (Path(folder)/'fixture.storage-request.json').exists():break
                    time.sleep(.01)
                dm._service_storage_request('fixture',None)
                thread.join(2)
                self.assertFalse(thread.is_alive());self.assertFalse(errors)
                self.assertGreaterEqual(dm._storage_reservations['fixture'],10)
            finally:thread.join(4)

class RealWorkerAdmissionTests(unittest.TestCase):
    def test_two_small_worker_processes_are_admitted_concurrently(self):
        import concurrent.futures
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as folder,patch.object(dm,'TEMP_DIR',Path(folder)),patch.object(dm,'MAX_DISK_BYTES',1024*1024),patch.object(dm,'_storage_reservations',{}):
            root=Path(folder);fixture=root/'fixture.mp4';gate=root/'gate'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=160x90:d=1','-c:v','mpeg4',str(fixture)],check=True)
            script="""
import io,time
from pathlib import Path
from yt_dlp.networking import Response
from app.services import worker,download_manager as dm,safe_http as net
fixture=Path(FIXTURE);gate=Path(GATE);dm.TEMP_DIR=fixture.parent
media=fixture.read_bytes()
info={'id':'fixture','title':'fixture','duration':1,'formats':[{'format_id':'360','url':'https://cdn.example/v.mp4','filesize':len(media),'width':160,'height':90,'vcodec':'mpeg4','acodec':'none','ext':'mp4'}]}
dm.SecureYoutubeDL.extract_info=lambda *a,**k:info

def serve(handler,request):
    deadline=time.monotonic()+8
    while not gate.exists() and time.monotonic()<deadline:time.sleep(.02)
    return Response(io.BytesIO(media),request.url,{'Content-Length':str(len(media)),'Content-Type':'video/mp4'},status=200)
net.SecureUrllibRH._send=serve
worker.main()
""".replace('FIXTURE',repr(str(fixture))).replace('GATE',repr(str(gate)))
            with patch.object(dm,'worker_command',return_value=[sys.executable,'-c',script]),concurrent.futures.ThreadPoolExecutor(2) as pool:
                futures=[pool.submit(dm._run_worker,'https://public.example/v',str(root/(name+'.%(ext)s')),'360',False,'generic',False) for name in ('a','b')]
                admitted=False
                try:
                    for _ in range(400):
                        with dm._state_lock:admitted=sum(v>0 for v in dm._storage_reservations.values())==2
                        if admitted:break
                        time.sleep(.02)
                    self.assertTrue(admitted,'Both small transfers must receive leases before either completes')
                finally:gate.write_text('go')
                for future in futures:self.assertTrue(Path(future.result(timeout=10)).is_file())
            self.assertFalse(dm._storage_reservations)
            self.assertFalse(list(root.glob('*.storage-*.json')))

class AtomicStorageSnapshotTests(unittest.TestCase):
    def test_transient_windows_reader_lock_does_not_abort_admission(self):
        import os
        from app.services.storage_admission import atomic_json
        original=os.replace;attempts=[]
        def replace(source,target):
            attempts.append(1)
            if len(attempts)==1:raise PermissionError('reader still owns snapshot')
            return original(source,target)
        with tempfile.TemporaryDirectory() as folder,patch('app.services.storage_admission.os.replace',side_effect=replace),patch('app.services.storage_admission.time.sleep'):
            target=Path(folder)/'grant.json'
            atomic_json(target,{'id':'fixture'})
            self.assertEqual(json.loads(target.read_text()),{'id':'fixture'})
            self.assertEqual(len(attempts),2)

class ResourceGrowthTests(unittest.TestCase):
    def test_waiting_growth_releases_unused_allowance_to_avoid_two_job_deadlock(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(dm,'TEMP_DIR',Path(folder)),patch.object(dm,'MAX_DISK_BYTES',1000),patch.object(dm,'_storage_reservations',{'a':400,'b':400}):
            root=Path(folder)
            for name in ('a','b'):
                (root/(name+'.storage-request.json')).write_text(json.dumps({'id':name*32,'bytes':700}))
            self.assertEqual(dm._service_storage_request('a','old-a'),'old-a')
            self.assertLess(dm._storage_reservations['a'],400)
            self.assertEqual(dm._service_storage_request('b','old-b'),'b'*32)
            dm.release_storage('b')
            self.assertEqual(dm._service_storage_request('a','old-a'),'a'*32)
