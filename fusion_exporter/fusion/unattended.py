"""Running with no one at the keyboard: the in-Fusion half (SPEC.md 10, PLAN.md M6).

The supervisor, a separate program, starts Fusion. When the add-in loads it calls
``start``, which does nothing at all unless it finds a fresh run request from the
supervisor. Starting Fusion for ordinary work therefore never begins an export
(SPEC.md section 10.2) -- not even when an earlier interactive run was left in
progress, which the manifest's in-progress flag alone could not tell apart.

With a request, it waits for Fusion to be ready, runs one chunk of the configured
export with no dialogs of any kind, and reports through a status file:

* the request and the status file live beside the configuration, in the user
  profile, so a status can be written even when the configuration is unusable;
* every status carries the token from the request that caused it, so the
  supervisor never mistakes the last launch's "chunk done" for this one's;
* while the run works, the status file is rewritten as a heartbeat, at most every
  few seconds -- including while walking, which can take minutes.

Nothing here shows UI. A modal dialog in an unattended run is a stall.
"""

import os
import time
import traceback

from ..core import config as config_store
from ..core import files
from ..core.handshake import (
    Heartbeat, State, request_path, status_path, take_request, write_status)
from ..core.paths import OutputLayout
from . import runner, traversal
from .responsiveness import yield_to_ui

#: How long the Hub's project list must stay unchanged, while still lacking some
#: selected project, before those projects count as really gone.
PROJECTS_SETTLE_SECONDS = 60


def wait_until_ready(app, hub_id, timeout, now=time.monotonic, sleep=time.sleep,
                     project_ids=(), settle_seconds=PROJECTS_SETTLE_SECONDS):
    """Wait for Fusion to finish starting, the Hub to be visible, and its Fusion
    Projects to be listed.

    An add-in loads before Fusion has finished starting, and before a sign-in has
    completed the Hub list may be empty. ``isStartupComplete`` exists on Fusion
    2707.1.23 (probed, SPEC.md section 14.10), but not necessarily on every
    version, so its absence still counts as ready and the Hub check backs it up.

    Neither is enough on its own. Observed 2026-12-06: some 24 s after an
    unattended start, with startup complete and the Hub visible, the Hub listed
    none of its 38 Fusion Projects, so every selected one looked deleted. Ready
    therefore also means every selected project (``project_ids``) is listed --
    or, should some really be gone, a non-empty list that has stayed the same for
    ``settle_seconds``.
    """
    deadline = now() + timeout
    wanted = frozenset(project_ids)
    last_seen, steady_since = None, None
    while True:
        try:
            started = getattr(app, 'isStartupComplete', True)
            hub = next((h for h in traversal.list_hubs(app) if h.id == hub_id),
                       None) if started else None
            if hub is not None:
                seen = frozenset(p.id for p in traversal.list_projects(hub))
                if seen and wanted <= seen:
                    return True
                if seen != last_seen:
                    last_seen, steady_since = seen, now()
                elif seen and now() - steady_since >= settle_seconds:
                    return True
        except Exception:
            pass
        if now() >= deadline:
            return False
        yield_to_ui()
        sleep(1)


def start(app, config_path=None, now=time.time, sleep=time.sleep,
          monotonic=time.monotonic, ready_timeout=300):
    """Run one chunk if, and only if, the supervisor asked for it.

    Returns the final state, or None when there was no fresh request.

    ``config_path`` says where to look for the request -- beside the default
    configuration unless a test says otherwise. The configuration the run uses is
    the one the request names, so the supervisor's ``--config`` is honoured; a
    request that names none means the configuration beside it.
    """
    channel = config_path or config_store.default_path()
    request = take_request(request_path(channel), now=now)
    if request is None:
        return None
    token = request['token']
    status = status_path(channel)
    config_path = request.get('config_path') or channel
    write_status(status, State.STARTING, token, now=now)

    try:
        config = config_store.load(config_path).validated()
    except config_store.ConfigError as error:
        write_status(status, State.BLOCKED, token,
                     reason='; '.join(error.problems), now=now)
        return State.BLOCKED

    if not wait_until_ready(app, config.hub_id, ready_timeout,
                            now=monotonic, sleep=sleep,
                            project_ids=[p.id for p in config.projects]):
        # Retryable, not final: a slow sign-in or a moment without network on
        # one relaunch must not end a whole overnight export. The supervisor's
        # limit on fruitless launches stops it if this keeps happening.
        write_status(status, State.RETRY, token, now=now, reason=(
            'Fusion did not become ready, or the Hub {!r} or its Fusion Projects '
            'are not visible to it. Is Fusion signed in?'.format(config.hub_name)))
        return State.RETRY

    lines = []
    try:
        limits = getattr(app.data, 'personalUseLimits', None)
        if limits is not None:
            lines.append('warning: this account has personal-use limits, which '
                         'may make part of the selection unexportable (SPEC.md 12)')
    except Exception:
        pass

    def started():
        if config.full_reexport:
            try:
                config_store.consume_full_reexport(config_path)
            except Exception:
                lines.append('could not clear the full re-export request: '
                             + traceback.format_exc())

    try:
        _results, summary = runner.run(
            app, config.replace(show_progress_dialog=False), log=lines.append,
            heartbeat=Heartbeat(status, token, now=now), on_started=started,
            chunk_size=config.chunk_size, previous_ending=request.get('previous'))
    except traversal.FolderUnreadable as error:
        # Retryable, like a Fusion that never became ready: a fresh Fusion may
        # well read it, and the supervisor's limit on fruitless launches stops a
        # folder that never can be read from relaunching it all night.
        lines.append(traceback.format_exc())
        _write_log(config, lines)
        write_status(status, State.RETRY, token, reason=str(error), now=now)
        return State.RETRY
    except Exception as error:
        lines.append(traceback.format_exc())
        _write_log(config, lines)
        write_status(status, State.ERROR, token, reason=str(error), now=now)
        return State.ERROR

    _write_log(config, lines)
    if summary.get('stopped'):
        state, reason = State.STOPPED, summary['stopped']
    elif summary.get('chunk_done'):
        state, reason = State.CHUNK_DONE, ''
    else:
        state, reason = State.COMPLETE, ''
    write_status(status, state, token, reason=reason, now=now,
                 report=summary.get('report'), exported=summary.get('exported', 0),
                 orphans=summary.get('orphans', 0))
    return state


def _write_log(config, lines):
    try:
        path = os.path.join(OutputLayout(config.export_target).metadata_dir(),
                            'last-run-log.txt')
        files.write_text_atomically(path, '\n'.join(lines) + '\n')
    except Exception:
        pass
