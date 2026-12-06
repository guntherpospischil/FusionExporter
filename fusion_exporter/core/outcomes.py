"""What a run concluded about one Item (SPEC.md section 11.1).

The distinction between EXPORTED and EXPORTED_WITH_WARNING is the point of this
module. Several of the platform's failure modes produce a *successful* export that
should not be trusted -- a STEP file with no solid bodies, a STEP file missing the
components that happened to be hidden, an archive containing references rather
than geometry. Counting those as wins would make the Run Report a liar.
"""

import dataclasses
import enum
from collections import namedtuple
from dataclasses import dataclass, field
from typing import Optional, Tuple


class Outcome(enum.Enum):
    EXPORTED = 'exported'
    EXPORTED_WITH_WARNING = 'exported_with_warning'
    SKIPPED = 'skipped'
    FAILED = 'failed'


class Warning_(enum.Enum):
    """Why an export that produced a file still should not be trusted."""

    #: SPEC.md section 3.7.2 -- valid STEP file, no bodies in it, reported success.
    NO_SOLID_BODIES = 'no_solid_bodies'
    #: SPEC.md section 3.7.1 -- components not visible are silently left out.
    HIDDEN_COMPONENTS_OMITTED = 'hidden_components_omitted'
    #: SPEC.md section 3.4, 7.3 -- the archive holds links, not geometry.
    ARCHIVE_REFERENCES_ONLY = 'archive_references_only'
    #: The invisible/visible probe disagreed and the run fell back (section 13).
    VISIBILITY_FALLBACK = 'visibility_fallback'
    #: SPEC.md section 7.2 -- mesh-only Design, so no STEP was attempted: STEP
    #: cannot carry meshes, and converting a complex one can hang the export.
    STEP_SKIPPED_MESH_ONLY = 'step_skipped_mesh_only'


class Failure(enum.Enum):
    """Why an Item produced nothing."""

    #: SPEC.md section 8.5 -- names are never truncated, so this fails instead.
    PATH_TOO_LONG = 'path_too_long'
    #: SPEC.md section 3.7.3 / 7.2 -- refused rather than left to stall the run.
    TSPLINE_TIMELINE_DISABLED = 'tspline_timeline_disabled'
    #: SPEC.md section 7.6 -- nothing on disk, whatever the call returned.
    NO_FILE_PRODUCED = 'no_file_produced'
    #: The export call raised; the factory can raise before execute() is reached.
    EXPORT_RAISED = 'export_raised'
    #: Documents.open returned nothing.
    OPEN_FAILED = 'open_failed'
    #: SPEC.md section 10.3 -- in flight when the watchdog killed Fusion.
    STALLED = 'stalled'
    #: The passthrough copy of an Untranslated Upload failed (section 7.4).
    DOWNLOAD_FAILED = 'download_failed'


class SkipReason(enum.Enum):
    """Why an Item was never attempted (SPEC.md section 7.5)."""

    DRAWING = 'drawing'
    ELECTRONICS = 'electronics'
    UNKNOWN_KIND = 'unknown_kind'
    #: The Item's kind is understood but this build does not handle it yet. Exists
    #: so that a milestone-incomplete run reports the truth rather than claiming
    #: not to recognise something it recognises perfectly well.
    NOT_IMPLEMENTED = 'not_implemented'


@dataclass(frozen=True)
class WrittenFile:
    """One file that reached the disk, as verification found it."""

    path: str
    size: int

    def to_dict(self):
        return {'path': self.path, 'size': self.size}

    @classmethod
    def from_dict(cls, data):
        return cls(path=data['path'], size=int(data['size']))


@dataclass(frozen=True)
class ItemResult:
    """Exactly one Outcome per Item, plus whatever qualifies it."""

    item_id: str
    name: str
    fusion_path: Tuple[str, ...]
    kind: str
    outcome: Outcome
    version_number: int = 0
    warnings: Tuple[Warning_, ...] = field(default_factory=tuple)
    failure: Optional[Failure] = None
    skip_reason: Optional[SkipReason] = None
    detail: str = ''
    files: Tuple[WrittenFile, ...] = field(default_factory=tuple)
    #: The id chain of the Item's Fusion Folder (see ItemRecord.location_ids). The
    #: Run Report needs it to tell which folders produced nothing, which names
    #: alone cannot do: two folders may share a name.
    location_ids: Tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self):
        if self.outcome is Outcome.FAILED and self.failure is None:
            raise ValueError('a FAILED result needs a failure code')
        if self.outcome is Outcome.SKIPPED and self.skip_reason is None:
            raise ValueError('a SKIPPED result needs a skip reason')
        if self.outcome is Outcome.EXPORTED_WITH_WARNING and not self.warnings:
            raise ValueError('an EXPORTED_WITH_WARNING result needs a warning')
        if self.outcome is Outcome.EXPORTED and self.warnings:
            raise ValueError(
                'a result with warnings is EXPORTED_WITH_WARNING, not EXPORTED')

    def with_detail(self, text):
        """A copy with ``text`` appended to the detail, for facts learned late --
        a links-only note that could not be written, say."""
        return dataclasses.replace(
            self, detail='; '.join(part for part in (self.detail, text) if part))

    @property
    def is_clean_export(self):
        """Whether a later run may skip this Item (SPEC.md section 9.2).

        Only a warning-free export counts. Anything else is retried, which is what
        makes a flagged-but-written file self-healing rather than permanent.
        """
        return self.outcome is Outcome.EXPORTED

    @classmethod
    def from_dict(cls, data):
        """The inverse of ``to_dict``: how the manifest carries a result between
        runs, so that an unchanged Item reads exactly like one exported now."""
        return cls(
            item_id=data['item_id'],
            name=data.get('name', ''),
            fusion_path=tuple(data.get('fusion_path', ())),
            kind=data.get('kind', ''),
            outcome=Outcome(data['outcome']),
            version_number=int(data.get('version_number', 0)),
            warnings=tuple(Warning_(w) for w in data.get('warnings', ())),
            failure=Failure(data['failure']) if data.get('failure') else None,
            skip_reason=(SkipReason(data['skip_reason'])
                         if data.get('skip_reason') else None),
            detail=data.get('detail', ''),
            files=tuple(WrittenFile.from_dict(f) for f in data.get('files', ())),
            location_ids=tuple(data.get('location_ids', ())),
        )

    def with_files(self, files):
        """A copy holding different file paths -- relative for the manifest,
        absolute again when read back."""
        return dataclasses.replace(self, files=tuple(files))

    def to_dict(self):
        return {
            'item_id': self.item_id,
            'name': self.name,
            'fusion_path': list(self.fusion_path),
            'kind': self.kind,
            'outcome': self.outcome.value,
            'version_number': self.version_number,
            'warnings': [w.value for w in self.warnings],
            'failure': self.failure.value if self.failure else None,
            'skip_reason': self.skip_reason.value if self.skip_reason else None,
            'detail': self.detail,
            'files': [f.to_dict() for f in self.files],
            'location_ids': list(self.location_ids),
        }


#: The result of running one exporter once. Produced on the Fusion side, judged
#: here. ``call_returned`` is recorded and never trusted (SPEC.md section 3.8):
#: ``written_file`` is what verification actually found on disk, or None.
ExportAttempt = namedtuple(
    'ExportAttempt',
    'output_format requested_path expected_path call_returned error written_file')
