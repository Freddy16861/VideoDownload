"""Real TCP shutdown must not prevent an immediate server restart on Linux."""
import os
import socket
import unittest

from app.launcher import bind_listener


@unittest.skipIf(os.name == 'nt', 'POSIX socket reuse; Windows binding stays unchanged')
class ListenerRestartTests(unittest.TestCase):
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
