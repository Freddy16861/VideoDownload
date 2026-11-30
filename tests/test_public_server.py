import asyncio
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.main import app
from app import public_policy as policy
from app.services import download_manager as dm, jobs, stream_proxy
from app.extractors.base import ParsedResult, GalleryItem


class PublicServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {'FREDDEAZY_MODE':'server', 'FREDDEAZY_PUBLIC':'1',
            'ORBIT_API_KEY':'test-admin-key', 'FREDDEAZY_DATA_DIR':str(self.root), 'FREDDEAZY_MIN_FREE_BYTES':'0'})
        self.env.start(); self.addCleanup(self.env.stop)
        for name in ('_pending','_readers','_parsing','_requests'):
            value = {} if name == '_pending' else set()
            p=patch.object(policy,name,value);p.start();self.addCleanup(p.stop)
        p=patch.object(dm,'TEMP_DIR',self.root);p.start();self.addCleanup(p.stop)
        p=patch('app.main.TEMP_DIR',self.root);p.start();self.addCleanup(p.stop)

    def client(self, ip='203.0.113.21'):
        return TestClient(app,client=(ip,1234))

    def bootstrap(self, client):
        response=client.get('/')
        self.assertEqual(response.status_code,200)
        self.assertIn('HttpOnly',response.headers['set-cookie'])

    def test_anonymous_access_admin_protection_and_legacy_bypass(self):
        client=self.client();self.bootstrap(client)
        self.assertEqual(client.get('/api/health').json()['mode'],'public')
        self.assertEqual(client.get('/api/public-policy').json()['max_file_bytes'],1_000_000_000)
        for path in ('/api/prepare','/api/download','/api/json','/api/diagnostics/recent','/api/system/version','/docs'):
            self.assertEqual(client.get(path).status_code,403,path)
        self.assertEqual(client.post('/',json={}).status_code,403)
        self.assertEqual(client.get('/api/internal/deployment').status_code,403)
        self.assertEqual(client.get('/api/internal/deployment',headers={'X-API-Key':'test-admin-key'}).status_code,200)
        self.assertNotIn('setInterval',client.get('/diagnostics.js').text)

    def test_foreign_and_tampered_visitor_cannot_read_or_cancel_job_or_file(self):
        a,b=self.client(),self.client('203.0.113.22');self.bootstrap(a);self.bootstrap(b)
        token=a.cookies.get(policy.COOKIE);owner=token.split('.')[0]
        path=self.root/'private.mp4';path.write_bytes(b'private fixture')
        ctx=policy.visitor.set((owner,'ip'))
        try:policy.grant('file',path.name)
        finally:policy.visitor.reset(ctx)
        job_id='a'*32
        with patch.dict(jobs._jobs,{job_id:{'id':job_id,'owner':owner,'status':'ready','path':str(path),'created':time.time(),'key':'test','download_url':'/api/file/private.mp4'}}):
            self.assertEqual(a.get('/api/jobs/'+job_id).status_code,200)
            self.assertEqual(b.get('/api/jobs/'+job_id).status_code,404)
            self.assertEqual(b.delete('/api/jobs/'+job_id).status_code,404)
            self.assertEqual(a.get('/api/file/private.mp4').content,b'private fixture')
            self.assertEqual(b.get('/api/file/private.mp4').status_code,404)
            a.cookies.clear();a.cookies.set(policy.COOKIE,token+'tampered')
            self.assertEqual(a.get('/api/file/private.mp4').status_code,403)

    def test_quota_survives_cookie_change_and_database_reopen(self):
        first=('visitor-a',policy.digest('ip:test'));second=('visitor-b',first[1])
        with patch.dict(os.environ,{'FREDDEAZY_DAILY_DOWNLOADS':'1'}):
            ctx=policy.visitor.set(first)
            try:
                owner=policy.admit();policy.release(owner)
            finally:policy.visitor.reset(ctx)
            ctx=policy.visitor.set(second)
            try:
                with self.assertRaisesRegex(Exception,'使用次数'):policy.admit()
            finally:policy.visitor.reset(ctx)
        self.assertEqual(policy.busy()['pending'],0)

    def test_public_gallery_requires_parse_authorization_and_rejects_large_source(self):
        client=self.client();self.bootstrap(client)
        url='https://public.example/image.jpg'
        self.assertEqual(client.get('/api/stream',params={'url':url}).status_code,404)
        parsed=ParsedResult(platform='generic',platform_name='test',gallery=[GalleryItem(url=url)])
        with patch('app.main.route_and_parse',return_value=parsed):
            self.assertEqual(client.post('/api/parse',json={'url':'https://public.example/post'}).status_code,200)
        upstream=SimpleNamespace(status_code=200,headers={'Content-Length':'1000000001'},close=lambda:None)
        with patch.object(stream_proxy,'MAX_BYTES',1_000_000_000),patch.object(stream_proxy,'safe_get',return_value=upstream):
            response=client.get('/api/stream',params={'url':url,'filename':'image.jpg'})
        self.assertEqual(response.status_code,413)
        self.assertEqual(policy.busy()['pending'],0)

    def test_maintenance_and_cross_site_reject_new_work(self):
        client=self.client();self.bootstrap(client)
        self.assertEqual(client.post('/api/jobs',json={},headers={'Origin':'https://evil.example'}).status_code,403)
        (self.root/'.maintenance').touch()
        self.assertEqual(client.post('/api/jobs',json={}).status_code,503)
        self.assertEqual(client.get('/api/file/any.mp4').status_code,503)
        self.assertEqual(client.get('/api/health').status_code,200)

    def test_cleanup_keeps_active_and_recent_files_and_other_directories(self):
        old=self.root/'old.mp4';active=self.root/'active.mp4';new=self.root/'new.mp4'
        for path in (old,active,new):path.write_bytes(b'fixture')
        for path in (old,active):os.utime(path,(time.time()-7200,)*2)
        other=self.root/'cookies';other.mkdir();(other/'keep.txt').write_text('keep')
        dm.acquire_file_lease(active)
        try:dm.purge_expired_temp_files()
        finally:dm.release_file_lease(active)
        self.assertFalse(old.exists());self.assertTrue(active.exists());self.assertTrue(new.exists())
        self.assertTrue((other/'keep.txt').exists())

    def test_disk_floor_rejects_before_worker_starts(self):
        with patch.dict(os.environ,{'FREDDEAZY_MIN_FREE_BYTES':'20000000000'}),patch.object(dm.shutil,'disk_usage',return_value=SimpleNamespace(free=19999999999)):
            with self.assertRaisesRegex(Exception,'临时存储'):dm.reserve_storage('fixture',100)

    def test_public_cleaner_waits_one_hour(self):
        waits=[]
        stop=SimpleNamespace(clear=lambda:None, wait=lambda seconds:waits.append(seconds) or True)
        def thread(**kwargs):
            return SimpleNamespace(start=kwargs['target'],is_alive=lambda:False)
        with patch.object(dm,'_cleaner',None),patch.object(dm,'_cleaner_stop',stop),patch.object(dm.threading,'Thread',side_effect=thread),patch.object(dm,'purge_expired_temp_files') as purge:
            dm.start_temp_cleaner()
            self.assertEqual(waits,[3600]);purge.assert_called_once()


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_bounded_processing_and_queued_cancellation_releases_visitor(self):
        with tempfile.TemporaryDirectory() as temp,patch.dict(os.environ,{'FREDDEAZY_MODE':'server','FREDDEAZY_PUBLIC':'1','ORBIT_API_KEY':'test','FREDDEAZY_DATA_DIR':temp,'FREDDEAZY_MIN_FREE_BYTES':'0','FREDDEAZY_CONCURRENT_JOBS':'1','FREDDEAZY_QUEUE_LIMIT':'1'}),patch.object(policy,'_pending',{}),patch.object(jobs,'_jobs',{}):
            gate=asyncio.Event();entered=[]
            async def download(*args,**kwargs):
                entered.append(args[0]);await gate.wait()
                path=Path(temp)/'result.mp4';path.write_bytes(b'fixture');return str(path)
            with patch.object(dm,'prepare_download',side_effect=download):
                ctx=policy.visitor.set(('one','net-one'))
                first=await jobs.create_job('https://example.com/one','one','720',False)
                policy.visitor.reset(ctx)
                await asyncio.sleep(.02)
                ctx=policy.visitor.set(('two','net-two'))
                second=await jobs.create_job('https://example.com/two','two','720',False)
                await asyncio.sleep(.02)
                self.assertEqual(len(entered),1)
                third=policy.visitor.set(('three','net-three'))
                try:
                    with self.assertRaisesRegex(Exception,'队列已满'):policy.admit()
                finally:policy.visitor.reset(third)
                await jobs.cancel_job(second['id']);self.assertNotIn('two',policy._pending)
                policy.visitor.reset(ctx)
                gate.set();await jobs._jobs[first['id']]['task']
                self.assertEqual(policy.busy()['pending'],0)


if __name__=='__main__':unittest.main()
