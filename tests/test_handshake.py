"""The request and status files between the supervisor and the add-in."""

import os
import tempfile
import unittest

from fusion_exporter.core import handshake
from fusion_exporter.core.handshake import Heartbeat, State


class Clock:
    def __init__(self, at=1000.0):
        self.at = at

    def now(self):
        return self.at


class Requests(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._tmp.name, 'run-request.json')
        self.clock = Clock()

    def tearDown(self):
        self._tmp.cleanup()

    def test_a_fresh_request_is_taken_once(self):
        handshake.write_request(self.path, 'tok', now=self.clock.now)
        self.assertEqual(handshake.take_request(self.path, now=self.clock.now)['token'],
                         'tok')
        self.assertIsNone(handshake.take_request(self.path, now=self.clock.now))

    def test_no_request_means_nothing(self):
        self.assertIsNone(handshake.take_request(self.path, now=self.clock.now))

    def test_a_stale_request_is_ignored_and_removed(self):
        # Whoever wrote it is not watching any more.
        handshake.write_request(self.path, 'tok', now=self.clock.now)
        self.clock.at += handshake.REQUEST_MAX_AGE_SECONDS + 1
        self.assertIsNone(handshake.take_request(self.path, now=self.clock.now))
        self.assertFalse(os.path.exists(self.path))

    def test_a_garbled_request_is_ignored_and_removed(self):
        with open(self.path, 'w') as handle:
            handle.write('{nope')
        self.assertIsNone(handshake.take_request(self.path, now=self.clock.now))
        self.assertFalse(os.path.exists(self.path))


class Statuses(unittest.TestCase):

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'status.json')
            handshake.write_status(path, State.CHUNK_DONE, 'tok', now=lambda: 5.0,
                                   exported=3)
            status = handshake.read_status(path)
            self.assertEqual((status['state'], status['token'], status['exported'],
                              status['updated_at']),
                             (State.CHUNK_DONE, 'tok', 3, 5.0))

    def test_an_unreadable_status_is_none(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(handshake.read_status(os.path.join(folder, 'x')))

    def test_the_heartbeat_is_throttled(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'status.json')
            clock = Clock()
            beat = Heartbeat(path, 'tok', now=clock.now, interval=5)
            beat()
            clock.at += 2
            beat()  # too soon: not written
            self.assertEqual(handshake.read_status(path)['updated_at'], 1000.0)
            clock.at += 4
            beat()
            self.assertEqual(handshake.read_status(path)['updated_at'], 1006.0)
            self.assertEqual(handshake.read_status(path)['state'], State.RUNNING)


if __name__ == '__main__':
    unittest.main()
