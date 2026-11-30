"""Real TCP shutdown must not prevent an immediate server restart on Linux."""
import os
import socket
import unittest
import subprocess
import sys
import inspect

from app.launcher import bind_listener


@unittest.skipIf(os.name == 'nt', 'POSIX socket reuse; Windows binding stays unchanged')
class ListenerRestartTests(unittest.TestCase):
    def test_systemd_passed_listener_survives_without_binding_in_child(self):
        with bind_listener('127.0.0.1', 0) as listener:
            port = listener.getsockname()[1]
            code = '''import os,socket,sys,importlib.util
source=int(sys.argv[1]);port=int(sys.argv[2])
if source != 3:os.dup2(source,3)
os.environ.update(LISTEN_PID=str(os.getpid()),LISTEN_FDS='1')
spec=importlib.util.spec_from_file_location('candidate_launcher',sys.argv[3])
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
bind_listener=module.bind_listener
with bind_listener('127.0.0.1',port) as inherited:
 inherited.settimeout(5)
 connection,_=inherited.accept()
 with connection:connection.sendall(b'activated')
'''
            process = subprocess.Popen([sys.executable, '-B', '-c', code, str(listener.fileno()), str(port), inspect.getsourcefile(bind_listener)],
                                       pass_fds=(listener.fileno(),))
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=5) as client:
                    self.assertEqual(client.recv(32), b'activated')
                self.assertEqual(process.wait(timeout=10), 0)
            finally:
                if process.poll() is None:
                    process.kill(); process.wait()

    def test_restart_after_serving_a_connection_and_reject_active_listener(self):
        with bind_listener('127.0.0.1', 0) as listener:
            listener.settimeout(5)
            port = listener.getsockname()[1]
            with socket.create_connection(('127.0.0.1', port), timeout=5) as client:
                connection, _ = listener.accept()
                with connection:
                    connection.sendall(b'response')
                    connection.shutdown(socket.SHUT_RDWR)
                while client.recv(1024):
                    pass
        # The server actively closed the connection, leaving TCP TIME_WAIT.
        with bind_listener('127.0.0.1', port):
            with self.assertRaises(OSError):
                bind_listener('127.0.0.1', port)


if __name__ == '__main__':
    unittest.main()
