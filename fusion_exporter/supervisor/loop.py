"""The supervisor's watch loop (SPEC.md section 10), free of Windows and of Fusion.

Each round: write a fresh run request, launch Fusion, and watch the status file
the add-in writes. The round ends when the add-in reports a chunk done, the whole
run complete, or a stop; or when Fusion exits without reporting; or when nothing
has been heard for too long -- the stall watchdog. Fusion is then killed if it is
still running, and the loop decides whether to go round again.

Killing is the only remedy the supervisor has, and the only one there is: an
export hung inside Fusion cannot be interrupted from inside Fusion (SPEC.md
section 3.7). The Item that was in flight is blamed by the add-in on the next
start, and given up on after a repeated death, so one pathological Design cannot
restart Fusion for ever.

The loop also gives up when launches stop achieving anything -- measured by the
manifest's ``records_written`` -- which is what happens when the add-in is not
installed, Fusion cannot sign in, or something else is wrong that relaunching
cannot fix.

The clock, the sleep and the Fusion process are all handed in, so every path here
is tested without either.
"""

import json
import time
import uuid
from dataclasses import dataclass

from ..core import handshake
from ..core.handshake import State


class Result:
    COMPLETE = 'complete'
    STOPPED = 'stopped'
    BLOCKED = 'blocked'
    ERROR = 'error'
    GAVE_UP = 'gave_up'


@dataclass
class Settings:
    #: Heartbeat silence, once the run has started, before Fusion is killed.
    stall_timeout_seconds: float = 720.0  # RunConfig's 12 minutes
    #: Time from launch to the add-in starting the run: Fusion's own start-up,
    #: signing in, and the Hub becoming visible.
    startup_timeout_seconds: float = 900.0
    poll_seconds: float = 5.0
    #: Launches in a row that record nothing before the supervisor gives up.
    max_fruitless_launches: int = 3
    max_launches: int = 10000
    #: How long a killed Fusion has to actually exit before the next launch.
    kill_timeout_seconds: float = 120.0
    #: After a stall, the next round's allowance doubles, up to this multiple.
    #: No heartbeat is possible during one export, so a very large but healthy
    #: Design looks exactly like a hang; doubling lets it through on the retry,
    #: at the price of a real hang taking longer to give up on.
    max_stall_allowance: int = 4


#: Statuses that end a round, from the add-in.
_ROUND_ENDS = (State.CHUNK_DONE, State.COMPLETE, State.STOPPED, State.BLOCKED,
               State.ERROR, State.RETRY)

#: Round endings that end the whole supervision.
_FINAL = {State.COMPLETE: Result.COMPLETE, State.STOPPED: Result.STOPPED,
          State.BLOCKED: Result.BLOCKED, State.ERROR: Result.ERROR}


def records_written(manifest_path):
    """The manifest's record counter, or None if there is no manifest yet."""
    try:
        with open(manifest_path, 'r', encoding='utf-8') as handle:
            return int(json.load(handle).get('records_written', 0))
    except (OSError, ValueError, AttributeError):
        return None


def supervise(controller, config_path, manifest_path, settings, log,
              now=time.time, sleep=time.sleep, new_token=lambda: uuid.uuid4().hex,
              on_event=None, channel_path=None):
    """Run the export to completion. Returns ``(result, reason, rounds)``.

    ``controller`` has ``launch()``, ``is_running()`` and ``kill()``.
    ``rounds`` lists, per launch, how it ended -- for the supervisor's log.
    ``on_event(event)`` receives a ``start`` event, one ``round`` event as each
    launch ends, and a ``finished`` event: the journal M7's tuning reads. Times
    are the supervisor's clock, in seconds.

    ``channel_path`` places the request and status files: beside it, which must
    be where the add-in looks -- beside the default configuration. It defaults to
    ``config_path``; the command line always passes the default, so that a
    ``--config`` elsewhere still reaches the add-in, named inside the request.
    """
    request_file = handshake.request_path(channel_path or config_path)
    status_file = handshake.status_path(channel_path or config_path)
    rounds = []
    fruitless = 0
    allowance = 1
    previous = None

    def emit(event):
        if on_event is not None:
            try:
                on_event(event)
            except Exception:
                pass  # a broken journal must never stop the export

    def finish(result, reason):
        emit({'event': 'finished', 'at': now(), 'result': result,
              'reason': reason, 'launches': len(rounds)})
        return result, reason, rounds

    emit({'event': 'start', 'at': now(),
          'stall_timeout_seconds': settings.stall_timeout_seconds,
          'startup_timeout_seconds': settings.startup_timeout_seconds,
          'max_stall_allowance': settings.max_stall_allowance,
          'max_fruitless_launches': settings.max_fruitless_launches})

    while True:
        if len(rounds) >= settings.max_launches:
            return finish(Result.GAVE_UP, 'reached {} launches'.format(len(rounds)))

        token = new_token()
        handshake.write_status(status_file, State.LAUNCHING, token, now=now)
        handshake.write_request(request_file, token, now=now, previous=previous,
                                config_path=config_path)
        before = records_written(manifest_path)

        stall_timeout = settings.stall_timeout_seconds * allowance
        log('launch {}: starting Fusion{}'.format(
            len(rounds) + 1, '' if allowance == 1 else
            ' (allowing {:.0f} minutes of silence after a stall)'.format(
                stall_timeout / 60)))
        launched_at = now()
        controller.launch()
        ended, reason, startup_seconds = _watch(
            controller, status_file, token, launched_at, settings, stall_timeout,
            now, sleep)
        ended_at = now()
        killed = controller.is_running()
        exited = not killed or _kill_and_wait(controller, settings, now, sleep)
        rounds.append((ended, reason, killed))
        after = records_written(manifest_path)
        emit({'event': 'round', 'launch': len(rounds), 'launched_at': launched_at,
              'ended_at': ended_at, 'ended': ended, 'reason': reason,
              'killed': killed, 'exited': exited,
              'exit_seconds': now() - ended_at if killed else 0.0,
              'stall_timeout_seconds': stall_timeout,
              'startup_seconds': startup_seconds,
              'records_before': before, 'records_after': after})
        if not exited:
            return finish(Result.ERROR, 'Fusion did not exit within {:.0f} seconds '
                          'of being killed; not launching another on top of it'
                          .format(settings.kill_timeout_seconds))
        previous = ended
        log('launch {}: {}{}{}'.format(
            len(rounds), ended.replace('_', ' '),
            ' ({})'.format(reason) if reason else '',
            '; Fusion closed' if killed else ''))

        if ended in _FINAL:
            return finish(_FINAL[ended], reason)

        progressed = after is not None and after != before
        fruitless = 0 if progressed else fruitless + 1
        if ended == 'stalled':
            allowance = min(allowance * 2, settings.max_stall_allowance)
        elif progressed:
            allowance = 1
        if fruitless >= settings.max_fruitless_launches:
            return finish(Result.GAVE_UP,
                          'no progress in {} launches in a row; the last ended '
                          'with: {}'.format(fruitless,
                                            reason or ended.replace('_', ' ')))


def _kill_and_wait(controller, settings, now, sleep):
    """Kill Fusion and wait until it has really gone. Returns whether it did.

    A Fusion still dying when the next launch starts can take that launch over:
    the launcher hands off to the old instance, and no add-in ever sees the new
    request.
    """
    deadline = now() + settings.kill_timeout_seconds
    controller.kill()
    while controller.is_running():
        if now() >= deadline:
            return False
        sleep(1)
        controller.kill()
    return True


def _watch(controller, status_file, token, launched_at, settings, stall_timeout,
           now, sleep):
    """Watch one launch until it ends. Returns ``(how, reason, startup_seconds)``.

    ``startup_seconds`` is how long Fusion took to start, sign in and begin the
    run, as first seen at a poll -- so late by up to one poll -- or None if the run
    never began. Part of what every chunk costs, and so of what chunk_size trades.
    """
    startup_seconds = None
    while True:
        sleep(settings.poll_seconds)
        status = handshake.read_status(status_file)
        mine = status if status and status.get('token') == token else None
        state = mine.get('state') if mine else None
        begun = state not in (None, State.LAUNCHING, State.STARTING, State.RETRY,
                              State.BLOCKED, State.ERROR)
        if begun and startup_seconds is None:
            startup_seconds = now() - launched_at

        if state in _ROUND_ENDS:
            return state, mine.get('reason', ''), startup_seconds
        if not controller.is_running():
            return 'died', 'Fusion exited without reporting', startup_seconds

        if state in (None, State.LAUNCHING, State.STARTING):
            if now() - launched_at > settings.startup_timeout_seconds:
                return 'startup_timeout', (
                    'Fusion started but the export did not begin within {:.0f} '
                    'minutes -- is the add-in installed and set to run at '
                    'start-up, and is Fusion signed in?'.format(
                        settings.startup_timeout_seconds / 60)), None
            continue

        silent = now() - float(mine.get('updated_at', launched_at))
        if silent > stall_timeout:
            return 'stalled', 'no sign of progress for {:.0f} minutes'.format(
                silent / 60), startup_seconds
