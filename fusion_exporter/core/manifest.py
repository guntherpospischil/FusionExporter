"""The manifest: the state of one Export Target, carried between runs (SPEC.md 9).

Three jobs ride on this file. It decides what a re-run may skip (section 9.2). It
remembers what is on disk, so that files a Design no longer produces -- because
it was deleted, renamed or moved in Fusion -- are reported as orphans rather than
forgotten (section 9.3). And its progress writes are the heartbeat the supervisor
watches to decide whether Fusion has hung (section 10.3), which is why it is
saved atomically: a half-written manifest would read as a stall.

It lives inside the Export Target and every path in it is relative to that, so the
tree can be moved or copied and its manifest still describes it (section 9.1).

An entry holds the Item's whole last result. An unchanged Item that a run skips is
therefore carried forward exactly as it was last exported, warnings and all, and
the links-only notes and the Run Report treat it like any other.
"""

import enum
import json
import os
from collections import namedtuple
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple

from . import files
from .linknotes import ChildReference
from .outcomes import Failure, ItemResult, Outcome, WrittenFile

SCHEMA_VERSION = 1

#: How many times Fusion may die while exporting one version of one Item before
#: the tool stops trying it (SPEC.md section 10.3). One death can be bad luck; two
#: on the same version is a pattern, and without a limit a Design that reliably
#: hangs Fusion would restart it for ever.
DEATHS_BEFORE_GIVING_UP = 2


class ManifestVersionError(Exception):
    """The manifest was written by a newer version of the tool."""


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


_PHASE_NAMES = {'f3d': 'in the Fusion Archive export', 'step': 'in the STEP export',
                'other': 'while opening, inspecting or closing it'}


def phase_text(phase):
    return _PHASE_NAMES.get(phase, 'in the {} export'.format(phase))


def _phases_text(phases):
    """'each time in the STEP export', or each death's in turn."""
    if len(set(phases)) == 1:
        return 'each time {}'.format(phase_text(phases[0]))
    return ', then '.join(phase_text(phase) for phase in phases)


def relative_to(path, root):
    """``path`` relative to ``root``; unchanged if it already is, or cannot be."""
    if not root or not os.path.isabs(path):
        return path
    try:
        return os.path.relpath(path, root)
    except ValueError:  # another drive
        return path


def absolute_in(path, root):
    """The inverse of relative_to."""
    if not root or os.path.isabs(path):
        return path
    return os.path.join(root, path)


class OrphanReason:
    """Why a file no Design claims any more is still on disk (SPEC.md 9.3)."""

    DELETED = 'deleted_in_fusion'
    RELOCATED = 'renamed_or_moved'


@dataclass(frozen=True)
class Orphan:
    """A file in the Export Target that no current Item claims. Never deleted."""

    path: str  # relative to the Export Target
    item_id: str
    name: str
    reason: str
    since: str

    def to_dict(self):
        return {'path': self.path, 'item_id': self.item_id, 'name': self.name,
                'reason': self.reason, 'since': self.since}

    @classmethod
    def from_dict(cls, data):
        return cls(path=data['path'], item_id=data.get('item_id', ''),
                   name=data.get('name', ''), reason=data.get('reason', ''),
                   since=data.get('since', ''))


@dataclass
class ManifestEntry:
    """Everything known about one Item after its last run.

    ``result`` is the last result, with file paths relative to the Export Target.
    ``on_disk`` is every file believed to be on disk for this Item -- usually the
    result's files, but it keeps the last good copy when a later export fails at
    the same path, so that copy is reported as an orphan if the Item is later
    deleted. ``export_options`` are the options that change what an export
    contains; a change forces a re-export (SPEC.md 9.2). ``children`` holds a
    Linked Design's references, None when they could not be listed.
    """

    result: ItemResult
    on_disk: Tuple[str, ...] = field(default_factory=tuple)
    export_options: Dict[str, object] = field(default_factory=dict)
    children: Optional[Tuple[ChildReference, ...]] = None
    recorded_at: str = ''
    #: The full re-export generation this entry was recorded in. An entry from an
    #: earlier generation predates the latest full re-export request.
    generation: int = 0

    @property
    def item_id(self):
        return self.result.item_id

    @property
    def name(self):
        return self.result.name

    @property
    def fusion_path(self):
        return self.result.fusion_path

    @property
    def location_ids(self):
        return self.result.location_ids

    @property
    def version_number(self):
        return self.result.version_number

    @property
    def outcome(self):
        return self.result.outcome

    @property
    def kind(self):
        return self.result.kind

    @property
    def export_succeeded(self):
        """Whether the last export produced its files, warnings or not.

        Warnings are properties of the Design version -- references-only archive,
        mesh-only, hidden components -- and re-exporting the same version
        reproduces them. So a warned export is as settled as a clean one; only a
        failure or a skip is worth retrying without a new version (SPEC.md 9.2).
        """
        return self.outcome in (Outcome.EXPORTED, Outcome.EXPORTED_WITH_WARNING)

    def result_in(self, export_target):
        """The stored result with absolute file paths, for use within a run."""
        return self.result.with_files(
            WrittenFile(absolute_in(f.path, export_target), f.size)
            for f in self.result.files)

    def to_dict(self):
        return {
            'result': self.result.to_dict(),
            'on_disk': list(self.on_disk),
            'export_options': dict(self.export_options),
            'children': (None if self.children is None else
                         [{'item_id': c.item_id, 'name': c.name}
                          for c in self.children]),
            'recorded_at': self.recorded_at,
            'generation': self.generation,
        }

    @classmethod
    def from_dict(cls, data):
        children = data.get('children')
        return cls(
            result=ItemResult.from_dict(data['result']),
            on_disk=tuple(data.get('on_disk', ())),
            export_options=dict(data.get('export_options', {})),
            children=(None if children is None else tuple(
                ChildReference(item_id=c['item_id'], name=c.get('name', ''))
                for c in children)),
            recorded_at=data.get('recorded_at', ''),
            generation=int(data.get('generation', 0)),
        )


@dataclass
class Manifest:
    """The state file at <Export Target>/_fusion-exporter/manifest.json."""

    export_target: str = ''
    hub_id: str = ''
    #: Gates auto-resume. Set when a run starts, cleared only when one completes,
    #: so a run that crashed or stopped early is still marked in progress
    #: (SPEC.md section 4.1, 10.2).
    run_in_progress: bool = False
    last_progress_at: str = ''
    entries: Dict[str, ManifestEntry] = field(default_factory=dict)
    #: Keyed by relative path, so one file is one orphan however it was found.
    orphans: Dict[str, Orphan] = field(default_factory=dict)
    #: Links-only notes the last run wrote, relative. A note no run writes any more
    #: is retired rather than left describing archives that have gone (SPEC.md 7.3).
    notes: Tuple[str, ...] = field(default_factory=tuple)
    #: Raised by each full re-export request. An entry recorded in an earlier
    #: generation is due for re-export; one recorded since is not. This makes a
    #: full re-export resumable: a run killed half-way through one continues
    #: where it stopped instead of starting the whole export over.
    full_reexport_generation: int = 0
    #: The Item being exported right now, saved before each export starts. If a
    #: run starts and finds one, Fusion died -- crashed, or was killed by the
    #: watchdog -- while exporting it.
    in_flight: Optional[Dict[str, object]] = None
    #: item_id -> {'version', 'count', 'name'}: how often Fusion has died while
    #: exporting this version of the Item.
    deaths: Dict[str, Dict[str, object]] = field(default_factory=dict)
    #: Raised by every record(). The supervisor compares it across launches: a
    #: launch that leaves it unchanged achieved nothing (SPEC.md section 10.2).
    records_written: int = 0

    # -- the Item in flight (SPEC.md section 10.3) -----------------------------

    def mark_in_flight(self, record, kind):
        """Remember what is being exported, before starting. Also a heartbeat."""
        self.in_flight = {
            'item_id': record.item_id, 'name': record.name,
            'version': record.version_number, 'kind': kind,
            'fusion_path': list(record.fusion_path),
            'location_ids': list(record.location_ids),
            'since': _now(),
        }
        self.last_progress_at = _now()

    def note_exporting(self, format_name):
        """Say which format of the Item in flight is being exported now.

        Observed 2026-12-06: a Design whose STEP export hung had its Fusion Archive
        written and in place minutes before Fusion was killed. Which format a death
        happened in is what tells a hang in STEP conversion (SPEC.md 3.7) from a
        merely large Design, so the record of the death keeps it.
        """
        if self.in_flight is not None:
            self.in_flight['exporting'] = format_name
            self.last_progress_at = _now()

    def note_written(self, format_name, written_file):
        """Record a file the Item in flight has put in place, before the next
        format is tried: should Fusion then die, the file is still accounted for."""
        if self.in_flight is not None:
            self.in_flight.setdefault('written', []).append({
                'format': format_name, 'path': self.relative(written_file.path),
                'size': written_file.size})
            self.in_flight['exporting'] = None
            self.last_progress_at = _now()

    def resolve_in_flight(self, cause=None):
        """Account for an Item Fusion died while exporting, if there is one.

        ``cause`` is how the supervisor's last launch ended, when known:
        'stalled' means its watchdog killed a silent Fusion. No heartbeat is
        possible during a single export, so a very large but healthy Design looks
        exactly like a hang; the supervisor gives a retry after a stall a longer
        allowance, and the record says which it might have been.

        Called when a run starts. Counts the death against that version of the
        Item; once the count reaches DEATHS_BEFORE_GIVING_UP, records the Item as
        Failed with Failure.STALLED, which ``decide`` will not retry until the Item
        has a new version. The Item's earlier files, if any, are kept on record, and
        so is every format a fatal attempt put in place before Fusion died (see
        ``note_written``) -- a finished Fusion Archive is not disowned because the
        STEP export after it hung.

        Each death also records the format being exported when it happened
        (``note_exporting``), or 'other' when it was none: opening, inspecting or
        closing the Design.

        Returns ``(name, count, gave_up, phase)``, or None if nothing was in flight.
        """
        flight, self.in_flight = self.in_flight, None
        if not flight:
            return None
        item_id, version = flight['item_id'], flight['version']
        previous = self.deaths.get(item_id)
        if previous and previous.get('version') != version:
            previous = None
        count = previous['count'] + 1 if previous else 1
        causes = list(previous.get('causes', [])) if previous else []
        causes.append(cause or 'unknown')
        phase = flight.get('exporting') or 'other'
        phases = list(previous.get('phases', [])) if previous else []
        phases.append(phase)
        # Latest per format, across this version's deaths: an archive written by
        # the first attempt is still on disk if the second died before writing one.
        written = {w['format']: w for w in (previous.get('written', [])
                                            if previous else [])}
        written.update((w['format'], w) for w in flight.get('written', []))
        self.deaths[item_id] = {'version': version, 'count': count,
                                'name': flight.get('name', ''), 'causes': causes,
                                'phases': phases,
                                'written': [written[k] for k in sorted(written)]}
        gave_up = count >= DEATHS_BEFORE_GIVING_UP
        if gave_up and 'stalled' in causes:
            detail = ('Fusion made no progress for longer than the stall timeout '
                      'while exporting this version, {} times -- the last time with '
                      'a longer allowance. It may hang Fusion, or it may simply be '
                      'very large: if so, raise stall_timeout_minutes and request a '
                      'full re-export. It will not be tried again until then or '
                      'until the Design changes'.format(count))
        else:
            detail = ('Fusion stopped {} times while exporting this version; it '
                      'will not be tried again until the Design changes or a full '
                      're-export is requested'.format(count))
        if gave_up:
            detail += '. It stopped {}'.format(_phases_text(phases))
            kept_now = [WrittenFile(absolute_in(w['path'], self.export_target), w['size'])
                        for w in (written[k] for k in sorted(written))
                        if os.path.isfile(absolute_in(w['path'], self.export_target))]
            if kept_now:
                detail += '; written before that and kept: {}'.format(', '.join(
                    self.relative(f.path) for f in kept_now))
            entry = self.entries.get(item_id)
            stalled = ItemResult(
                item_id=item_id, name=flight.get('name', ''),
                fusion_path=tuple(flight.get('fusion_path', ())),
                kind=flight.get('kind', ''), outcome=Outcome.FAILED,
                failure=Failure.STALLED, version_number=version,
                location_ids=tuple(flight.get('location_ids', ())),
                detail=detail, files=tuple(kept_now))
            keep = ([absolute_in(p, self.export_target) for p in entry.on_disk]
                    if entry else [])
            self.record(stalled, planned=keep,
                        export_options=entry.export_options if entry else None,
                        children=entry.children if entry else None)
        return flight.get('name', ''), count, gave_up, phase

    # -- full re-export -----------------------------------------------------

    def request_full_reexport(self):
        """Mark every entry recorded so far as due for re-export."""
        self.full_reexport_generation += 1

    def predates_full_reexport(self, entry):
        return entry is not None and entry.generation < self.full_reexport_generation

    # -- entries ----------------------------------------------------------

    def entry_for(self, item_id):
        return self.entries.get(item_id)

    def relative(self, path):
        return relative_to(path, self.export_target)

    def record(self, result, planned=(), export_options=None, children=None):
        """Fold one Item's result into the manifest and stamp the heartbeat.

        ``planned`` are the absolute paths this run would write for the Item under
        its current name and location. A file the Item had on disk before that is
        not among them was left behind by a rename or a move in Fusion: it becomes
        an orphan. A file the Item writes now stops being anyone's orphan -- a
        Design restored in Fusion reclaims its old paths.
        """
        relative_files = tuple(
            WrittenFile(self.relative(f.path), f.size) for f in result.files)
        planned_relative = {self.relative(p) for p in planned}
        written = {f.path for f in relative_files}

        kept = set()
        previous = self.entries.get(result.item_id)
        if previous is not None:
            for path in previous.on_disk:
                if path in planned_relative:
                    kept.add(path)
                else:
                    self._orphan(path, previous, OrphanReason.RELOCATED)

        for path in written:
            self.orphans.pop(path, None)

        self.in_flight = None
        self.records_written += 1
        if result.failure is not Failure.STALLED:
            self.deaths.pop(result.item_id, None)

        self.entries[result.item_id] = ManifestEntry(
            result=result.with_files(relative_files),
            on_disk=tuple(sorted(kept | written)),
            export_options=dict(export_options or {}),
            children=children,
            recorded_at=_now(),
            generation=self.full_reexport_generation,
        )
        self.last_progress_at = _now()

    def detect_deleted(self, live_item_ids, project_ids):
        """Entries for Items gone from Fusion: their files become orphans.

        Only entries in the Fusion Projects this run walked are considered --
        a project not selected this time has not been deleted, merely not looked
        at. The entries are removed; the orphans outlive them. Returns the ids.
        """
        live = set(live_item_ids)
        projects = set(project_ids)
        gone = [item_id for item_id, entry in self.entries.items()
                if item_id not in live and entry.location_ids
                and entry.location_ids[0] in projects]
        for item_id in gone:
            entry = self.entries.pop(item_id)
            for path in entry.on_disk:
                self._orphan(path, entry, OrphanReason.DELETED)
        return sorted(gone)

    def refresh_orphans(self, exists):
        """Forget orphans whose files are gone -- tidied away by a person, or
        moved aside by the tool. ``exists(relative_path)``. Returns how many."""
        gone = [path for path in self.orphans if not exists(path)]
        for path in gone:
            del self.orphans[path]
        return len(gone)

    def _orphan(self, path, entry, reason):
        if path not in self.orphans:
            self.orphans[path] = Orphan(path=path, item_id=entry.item_id,
                                        name=entry.name, reason=reason, since=_now())

    # -- serialising ------------------------------------------------------

    def to_dict(self):
        return {
            'version': SCHEMA_VERSION,
            'export_target': self.export_target,
            'hub_id': self.hub_id,
            'run_in_progress': self.run_in_progress,
            'last_progress_at': self.last_progress_at,
            'entries': [entry.to_dict() for entry in
                        sorted(self.entries.values(), key=lambda e: e.item_id)],
            'orphans': [o.to_dict() for o in
                        sorted(self.orphans.values(), key=lambda o: o.path)],
            'notes': sorted(self.notes),
            'full_reexport_generation': self.full_reexport_generation,
            'in_flight': self.in_flight,
            'deaths': dict(sorted(self.deaths.items())),
            'records_written': self.records_written,
        }

    def dumps(self):
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    @classmethod
    def from_dict(cls, data):
        version = int(data.get('version', 0))
        if version > SCHEMA_VERSION:
            raise ManifestVersionError(
                'manifest schema {} is newer than this tool understands ({})'
                .format(version, SCHEMA_VERSION))
        manifest = cls(
            export_target=data.get('export_target', ''),
            hub_id=data.get('hub_id', ''),
            run_in_progress=bool(data.get('run_in_progress', False)),
            last_progress_at=data.get('last_progress_at', ''),
            notes=tuple(data.get('notes', ())),
            full_reexport_generation=int(data.get('full_reexport_generation', 0)),
            in_flight=data.get('in_flight'),
            deaths=dict(data.get('deaths', {})),
            records_written=int(data.get('records_written', 0)),
        )
        for raw in data.get('entries', ()):
            entry = ManifestEntry.from_dict(raw)
            manifest.entries[entry.item_id] = entry
        for raw in data.get('orphans', ()):
            orphan = Orphan.from_dict(raw)
            manifest.orphans[orphan.path] = orphan
        return manifest

    @classmethod
    def loads(cls, text):
        return cls.from_dict(json.loads(text))

    # -- files ------------------------------------------------------------

    @classmethod
    def load_path(cls, path):
        """Read a manifest, or return an empty one if there is none yet."""
        if not os.path.isfile(path):
            return cls()
        with open(path, 'r', encoding='utf-8') as handle:
            return cls.loads(handle.read())

    def save_path(self, path):
        """Write atomically, via core.files.

        The supervisor reads this file as a heartbeat while the add-in writes it
        (SPEC.md section 10.3). A torn read would look like a stalled run.
        """
        files.write_text_atomically(path, self.dumps() + '\n')


class ReexportReason(enum.Enum):
    """Why an Item is, or is not, exported again (SPEC.md section 9.2)."""

    UP_TO_DATE = 'up_to_date'
    NEW_ITEM = 'new_item'
    VERSION_CHANGED = 'version_changed'
    PREVIOUS_OUTCOME_NOT_CLEAN = 'previous_outcome_not_clean'
    OPTIONS_CHANGED = 'options_changed'
    #: Fusion died repeatedly exporting this version (SPEC.md section 10.3).
    GAVE_UP_AFTER_STALLS = 'gave_up_after_stalls'
    FILES_MISSING = 'files_missing'
    FULL_REEXPORT = 'full_reexport'


Decision = namedtuple('Decision', 'export reason')


def files_intact(entry, planned, export_target, getsize=os.path.getsize):
    """Whether the files the last export produced are still there, unaltered, at
    the paths this run would write.

    A file at a path this run would *not* write means the Item was renamed or
    moved in Fusion -- the old files are orphans now and the export must happen
    again under the new name. A changed size means someone else's hand. No
    recorded files at all is never intact.
    """
    recorded = entry.result.files
    if not recorded:
        return False
    planned_relative = {relative_to(p, export_target) for p in planned}
    for written in recorded:
        if written.path not in planned_relative:
            return False
        try:
            if getsize(absolute_in(written.path, export_target)) != written.size:
                return False
        except OSError:
            return False
    return True


def decide(entry, current_version, files_present, full_reexport=False,
           current_options=None):
    """Whether to export this Item again, and why.

    Takes ``files_present`` as a fact (see files_intact) so the rule is testable
    without a filesystem. ``current_options`` are the options that change what an
    export contains; None skips that comparison.

    A warned export counts as settled for its version (see
    ManifestEntry.export_succeeded). A Linked Design or a mesh-only Design would
    otherwise be reopened on every run for ever, producing the same warning each
    time; fixing a Design saves a new version, which is caught anyway.
    """
    if full_reexport:
        return Decision(True, ReexportReason.FULL_REEXPORT)
    if entry is None:
        return Decision(True, ReexportReason.NEW_ITEM)
    if entry.version_number != current_version:
        return Decision(True, ReexportReason.VERSION_CHANGED)
    if entry.outcome is Outcome.FAILED and entry.result.failure is Failure.STALLED:
        # Not retried: this version has already stopped Fusion repeatedly. A new
        # version, or a full re-export, gives it another chance.
        return Decision(False, ReexportReason.GAVE_UP_AFTER_STALLS)
    if not entry.export_succeeded:
        return Decision(True, ReexportReason.PREVIOUS_OUTCOME_NOT_CLEAN)
    if current_options is not None and dict(entry.export_options) != dict(current_options):
        return Decision(True, ReexportReason.OPTIONS_CHANGED)
    if not files_present:
        return Decision(True, ReexportReason.FILES_MISSING)
    return Decision(False, ReexportReason.UP_TO_DATE)
