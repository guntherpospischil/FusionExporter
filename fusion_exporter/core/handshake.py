"""The files the supervisor and the add-in talk through (SPEC.md section 10).

A request, written by the supervisor before each launch and consumed by the add-in
at start-up; and a status, written by the add-in as it works and read by the
supervisor. Both live beside the configuration in the user profile, so a status
can be written even when the configuration itself is unusable.

Every status carries the token of the request that caused it, so the supervisor
never mistakes the previous launch's "chunk done" for the current one's.

In core, not beside the add-in code, because the supervisor runs outside Fusion
and must never import anything that imports adsk.
"""

import json
import os
import time

from . import config as config_store
from . import files

REQUEST_FILENAME = 'run-request.json'
STATUS_FILENAME = 'run-status.json'

#: A request older than this is ignored: whoever wrote it is not watching any more.
REQUEST_MAX_AGE_SECONDS = 15 * 60

#: The heartbeat is rewritten at most this often.
HEARTBEAT_INTERVAL_SECONDS = 5


class State:
    LAUNCHING = 'launching'    # written by the supervisor before it launches
    STARTING = 'starting'      # the add-in has taken the request
    RUNNING = 'running'
    CHUNK_DONE = 'chunk_done'  # one chunk finished; more to do
    COMPLETE = 'complete'
    STOPPED = 'stopped'        # cancelled, STOP file, systemic failure
    #: Not this launch, but probably the next: Fusion was not ready or the Hub
    #: not visible in time. Ends the round without ending the supervision.
    RETRY = 'retry'
    BLOCKED = 'blocked'        # the configuration cannot define a run
    ERROR = 'error'


def _folder(config_path):
    return os.path.dirname(config_path or config_store.default_path())


def request_path(config_path=None):
    return os.path.join(_folder(config_path), REQUEST_FILENAME)


def status_path(config_path=None):
    return os.path.join(_folder(config_path), STATUS_FILENAME)


def write_request(path, token, now=time.time, previous=None, config_path=None):
    """``previous`` is how the last launch ended, so an Item that was in flight
    when the watchdog killed Fusion can be blamed with the right explanation.

    ``config_path`` is the configuration the run is to use. The add-in can only
    look for requests in one place -- it has no command line -- so a supervisor
    given another configuration must say which, or the add-in would run its own.
    """
    request = {'token': token, 'written_at': now(), 'previous': previous}
    if config_path:
        request['config_path'] = os.path.abspath(config_path)
    files.write_text_atomically(path, json.dumps(request))


def take_request(path, now=time.time, max_age=REQUEST_MAX_AGE_SECONDS):
    """Read and remove a request. Returns it if fresh, else None.

    Removed either way: a request is honoured at most once, and a stale one must
    not linger to surprise a later start-up.
    """
    if not os.path.isfile(path):
        return None
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            request = json.load(handle)
    except (OSError, ValueError):
        request = None
    try:
        os.unlink(path)
    except OSError:
        pass
    if not isinstance(request, dict) or not request.get('token'):
        return None
    if now() - float(request.get('written_at', 0)) > max_age:
        return None
    return request


def write_status(path, state, token, reason='', now=time.time, **extra):
    data = dict(extra, state=state, token=token, reason=reason, updated_at=now())
    files.write_text_atomically(path, json.dumps(data, indent=2))


def read_status(path):
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


class Heartbeat:
    """Rewrites the status as RUNNING, at most every few seconds."""

    def __init__(self, path, token, now=time.time,
                 interval=HEARTBEAT_INTERVAL_SECONDS):
        self.path, self.token, self.now, self.interval = path, token, now, interval
        self.last = None

    def __call__(self):
        current = self.now()
        if self.last is not None and current - self.last < self.interval:
            return
        self.last = current
        try:
            write_status(self.path, State.RUNNING, self.token, now=self.now)
        except OSError:
            pass  # a missed beat is better than a failed export
