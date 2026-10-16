"""One budget shared by extraction, download retries and official mirrors."""
import time
from app.services.errors import DownloadFailure

class RecoveryBudget:
    def __init__(self, seconds=600, cancel=None, report=None, cleanup=None,
                 max_attempts=6, clock=time.monotonic, sleep=time.sleep):
        self.clock, self.sleep = clock, sleep
        self.deadline = clock()+seconds
        self.cancel, self.report, self.cleanup = cancel, report, cleanup
        self.max_attempts, self.attempts = max_attempts, 0
        self.last_failure = DownloadFailure('network')

    def check(self):
        if self.cancel is not None and self.cancel.is_set():
            raise DownloadFailure('cancelled')
        if self.clock() >= self.deadline:
            raise DownloadFailure('timeout')

    def remaining(self):
        self.check()
        return max(0.01,self.deadline-self.clock())

    def wait(self, failure, number, phase='retrying'):
        self.check()
        delay = min(8,2**max(0,number-1))
        if failure.code == 'rate_limited':
            delay = max(5,delay,failure.retry_after or 0)
            if delay>60:
                raise failure
        if delay >= self.remaining():
            raise DownloadFailure('timeout')
        if self.report:
            self.report(phase,attempt=self.attempts+1,max_attempts=self.max_attempts,
                        retry_in_seconds=delay,reason=failure.code)
        end=self.clock()+delay
        while self.clock()<end:
            self.check()
            step=min(0.1,end-self.clock())
            if self.cancel is not None:
                self.cancel.wait(step)
            else:
                self.sleep(step)
        self.check()

    def media_attempt(self):
        self.check()
        if self.attempts >= self.max_attempts:
            raise self.last_failure
        if self.attempts and self.cleanup:
            self.cleanup()
        self.attempts += 1

    def can_retry(self, failure):
        self.last_failure = failure
        return self.attempts<self.max_attempts and failure.code in (
            'network','rate_limited','source_expired')


def selection_key(selected):
    nodes=selected.get('requested_formats') or [selected]
    return tuple(tuple(node.get(key) for key in (
        'format_id','width','height','vcodec','acodec','language')) for node in nodes)


def verify_identity(previous, current):
    if previous is None:
        return
    # Some domestic adapters expose a synthetic ID, but verify the requested
    # post in their parser. The same original URL remains their identity.
    key=lambda info:(info.get('id'),info.get('extractor_key') or info.get('extractor'))
    if not key(previous)[0] or key(previous)!=key(current):
        raise DownloadFailure('integrity','extracting')
