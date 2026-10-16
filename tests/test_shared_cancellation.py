import asyncio
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from app.services import download_manager as dm, jobs

class SharedCancellationTests(unittest.IsolatedAsyncioTestCase):
    async def exercise(self, cancel_all):
        started=threading.Event();finish=threading.Event();calls=[];stops=[]
        with tempfile.TemporaryDirectory() as folder:
            output=Path(folder)/'complete.mp4';output.write_bytes(b'fixture')
            def worker(*args):
                calls.append(1);started.set()
                if not finish.wait(5):raise RuntimeError('fixture deadline')
                if stops:raise RuntimeError('cancelled')
                return str(output)
            def stop(key):stops.append(key);finish.set()
            with patch.object(dm,'_run_worker',worker),patch.object(dm,'cancel_download',stop),patch.object(dm,'_cache',{}),patch.object(jobs,'_jobs',{}):
                a=await jobs.create_job('https://public.example/shared','a','720',False)
                b=await jobs.create_job('https://public.example/shared','b','720',False)
                for _ in range(100):
                    if started.is_set() and sum(dm._inflight_waiters.values())==2:break
                    await asyncio.sleep(.01)
                try:
                    await jobs.cancel_job(a['id'])
                    self.assertEqual(stops,[])
                    self.assertEqual(jobs.snapshot(b['id'])['status'],'running')
                    if cancel_all:
                        await jobs.cancel_job(b['id'])
                        self.assertEqual(len(stops),1)
                        self.assertEqual(jobs.snapshot(b['id'])['status'],'cancelled')
                    else:
                        finish.set();await jobs._jobs[b['id']]['task']
                        self.assertEqual(jobs.snapshot(b['id'])['status'],'ready')
                        self.assertEqual(stops,[])
                    self.assertEqual(len(calls),1)
                    self.assertFalse(dm._inflight_waiters)
                finally:finish.set()

    async def test_cancelling_one_window_keeps_other_consumer_alive(self):await self.exercise(False)
    async def test_last_cancelled_consumer_stops_worker_once(self):await self.exercise(True)
