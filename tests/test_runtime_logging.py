"""Verify bounded file output, exception redaction and handler lifecycle."""
import importlib.util
import logging
from pathlib import Path
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'app/runtime_logging.py'


class RuntimeLoggingTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('isolated_runtime_logging', SOURCE)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.temp = tempfile.TemporaryDirectory()
        self.loggers = [logging.getLogger(name) for name in ('', 'uvicorn', 'uvicorn.error', 'uvicorn.access')]
        self.saved = [(item, item.level, item.propagate, list(item.handlers)) for item in self.loggers]

    def tearDown(self):
        if self.module._handler:
            self.module._handler.close()
        for item, level, propagate, handlers in self.saved:
            item.handlers[:] = handlers
            item.setLevel(level)
            item.propagate = propagate
        self.temp.cleanup()

    def test_redacts_urls_queries_credentials_and_home(self):
        original = 'https://user:pass@example.test/a?private=hello\nGET /a?private=hello HTTP/1.1\nAuthorization: Bearer hidden\nCookie: session=hidden\napi_key=hidden\n' + str(Path.home())
        output = self.module.redact(original)
        for secret in ('user:pass', 'example.test', 'hello', 'hidden', str(Path.home())):
            self.assertNotIn(secret, output)

    def test_exception_is_scrubbed_without_changing_message(self):
        try:
            raise RuntimeError('https://example.test/?private=hidden\npassword=hidden')
        except RuntimeError:
            import sys
            record = logging.LogRecord('test', logging.ERROR, __file__, 1, 'failed %s', ('job-123',), sys.exc_info())
        output = self.module.SafeFormatter('%(message)s').format(record)
        self.assertIn('RuntimeError', output)
        self.assertIn('job-123', output)
        self.assertNotIn('hidden', output)
        self.assertEqual(record.msg, 'failed %s')

    def test_writes_utf8_and_does_not_duplicate_uvicorn_records(self):
        handler = self.module.configure_logging(self.temp.name)
        self.assertIs(handler, self.module.configure_logging(self.temp.name))
        logging.getLogger('uvicorn.error').info('service-ready-中文')
        handler.flush()
        content = (Path(self.temp.name)/'runtime.log').read_text(encoding='utf-8')
        self.assertEqual(content.count('service-ready-中文'), 1)

    def test_rollover_keeps_only_three_backups(self):
        handler = self.module.configure_logging(self.temp.name)
        handler.maxBytes = 200
        for index in range(30):
            logging.getLogger('uvicorn.error').info('event-%s %s', index, 'x' * 90)
        handler.flush()
        files = list(Path(self.temp.name).glob('runtime.log*'))
        self.assertEqual(len(files), 4)
        self.assertIn('event-29', (Path(self.temp.name)/'runtime.log').read_text(encoding='utf-8'))

    def test_invalid_folder_does_not_raise(self):
        path = Path(self.temp.name)/'file'
        path.write_text('occupied', encoding='utf-8')
        self.assertIsNone(self.module.configure_logging(path/'logs'))

    def test_message_size_is_bounded(self):
        self.assertLessEqual(len(self.module.redact('x' * 20000)), 16000)


if __name__ == '__main__':
    unittest.main()
