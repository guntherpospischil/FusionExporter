"""The supervisor's record of one supervised export (SPEC.md sections 10 and 11.3).

Two files per supervision, beside the Run Reports, named by when it started:

- ``supervisor-YYYYMMDD-HHMMSS.txt``, the log a person reads, and
- ``supervisor-YYYYMMDD-HHMMSS.jsonl``, one JSON event per line: ``start``, one
  ``round`` per launch of Fusion, and ``finished``. This is what
  ``python -m fusion_exporter.tune`` reads for restart costs, stalls and the
  verdict on the whole export.

Both are appended to as things happen, not written at the end. A supervision runs
for hours; one that is itself killed, or whose machine restarts, must still leave
the record of everything up to that point. That is also why a truncated last line
is tolerated when reading.

Supervisions accumulate, like Run Reports. An earlier draft overwrote one
``supervisor-log.txt``, which lost the history of exactly the run that built most
of an archive.
"""

import json
import os
from datetime import datetime

PREFIX = 'supervisor-'


def paths(metadata_dir, started_at, exists=os.path.exists):
    """``(text_path, events_path)`` for a supervision started at ``started_at``,
    never an existing pair's."""
    base = '{}{:%Y%m%d-%H%M%S}'.format(PREFIX, started_at)
    suffix = ''
    counter = 1
    while True:
        text = os.path.join(metadata_dir, base + suffix + '.txt')
        events = os.path.join(metadata_dir, base + suffix + '.jsonl')
        if not exists(text) and not exists(events):
            return text, events
        counter += 1
        suffix = '_{:02d}'.format(counter)


class Journal:
    """Appends to the pair. Never raises: losing the log must not stop an export.

    Lines given before ``open()`` -- the preflight findings, written before it is
    known that there is anywhere to put them -- are kept and written on opening.
    """

    def __init__(self):
        self.text_path = None
        self.events_path = None
        self._pending_lines = []
        self._pending_events = []
        self.problem = None

    def open(self, metadata_dir, started_at):
        try:
            os.makedirs(metadata_dir, exist_ok=True)
            self.text_path, self.events_path = paths(metadata_dir, started_at)
        except OSError as error:
            self.problem = str(error)
            return False
        lines, self._pending_lines = self._pending_lines, []
        events, self._pending_events = self._pending_events, []
        for line in lines:
            self.line(line)
        for event in events:
            self.event(event)
        return self.problem is None

    def line(self, text):
        if self.text_path is None:
            self._pending_lines.append(text)
            return
        self._append(self.text_path, text)

    def event(self, event):
        if self.events_path is None:
            self._pending_events.append(event)
            return
        self._append(self.events_path, json.dumps(event, ensure_ascii=False,
                                                   sort_keys=True))

    def _append(self, path, text):
        try:
            with open(path, 'a', encoding='utf-8') as handle:
                handle.write(text + '\n')
                handle.flush()
        except OSError as error:
            self.problem = str(error)


def read_events(path):
    """The events in one journal. A line that does not parse -- the last one, cut
    short by a crash -- is skipped rather than failing the read."""
    events = []
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    events.append(event)
    except OSError:
        return []
    return events


def timestamp(seconds):
    """An event time as ISO text, from the supervisor's clock."""
    return datetime.fromtimestamp(seconds).replace(microsecond=0).isoformat()
