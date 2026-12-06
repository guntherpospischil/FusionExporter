"""Building the output tree's paths (SPEC.md section 8).

Every path in the archive is constructed here, from the Export Target down.

The extension rule below is not a guess: it is the observed behaviour of the two
exporters, measured by spikes/archive_extension_probe and recorded in SPEC.md
section 14.2. It is encoded as a function rather than a flag so that the probe's
six observations are directly expressible as tests.

Note on folder names: SPEC.md section 8.5 originally specified sanitising for
filenames only. Fusion Folder and Fusion Project names are equally free and each
becomes a path component, so the same rule is applied to every segment here.
"""

import enum
import os
from dataclasses import dataclass
from typing import Sequence, Tuple

from . import naming

#: Holds the manifest and the Run Reports (SPEC.md section 9.1, 11.3). The leading
#: underscore sorts it above the Fusion Project directories.
METADATA_DIR = '_fusion-exporter'

MANIFEST_FILENAME = 'manifest.json'

#: Downloads land here first and are moved into place only once complete, so a
#: half-downloaded file never sits at its final path (SPEC.md section 7.4). Inside
#: the metadata folder so it is on the same volume and the move is atomic.
STAGING_DIRNAME = 'staging'

#: A file the current Design can no longer produce -- a STEP from before the
#: Design went mesh-only, say -- is moved here rather than left looking current or
#: deleted (SPEC.md section 7.2, 1.1). Mirrors the tree below the Export Target.
SUPERSEDED_DIRNAME = 'superseded'

#: A file of this name in the metadata folder asks a running export to stop at the
#: next Item boundary (SPEC.md section 11.4) -- the supervisor's way to cancel,
#: and a person's way when no progress dialog is showing.
STOP_FILENAME = 'STOP'

#: A note file is written in any Format Folder holding a references-only archive
#: (SPEC.md section 7.3).
LINKS_ONLY_NOTE_FILENAME = 'READ-ME-links-only.txt'

#: SPEC.md section 8.5. Windows' classic limit, including the terminating NUL.
DEFAULT_MAX_PATH_LENGTH = 260


class OutputFormat(enum.Enum):
    """The three Format Folders (SPEC.md section 8.3)."""

    FUSION_ARCHIVE = 'f3d'
    STEP = 'step'
    ORIGINAL = 'original'

    @property
    def folder_name(self):
        return self.value


# -- the observed exporter behaviour (SPEC.md section 14.2) ----------------
#
# Measured, not assumed. Each exporter checks whether the path it was handed
# already ends in an extension it considers its own. If it does, the path is used
# verbatim. If it does not, the exporter appends its default -- which for STEP is
# .stp, NOT .step. So passing the full intended path is what keeps control of the
# extension; passing a bare stem surrenders it.

ACCEPTED_EXTENSIONS = {
    OutputFormat.FUSION_ARCHIVE: ('.f3d',),
    OutputFormat.STEP: ('.step', '.stp'),
}

APPENDED_EXTENSION = {
    OutputFormat.FUSION_ARCHIVE: '.f3d',
    OutputFormat.STEP: '.stp',
}


def exporter_output_path(requested_path, output_format):
    """What the exporter actually writes, given the path it was handed.

    ORIGINAL is returned unchanged: that copy is written by us, not by Fusion.
    """
    if output_format is OutputFormat.ORIGINAL:
        return requested_path
    accepted = ACCEPTED_EXTENSIONS[output_format]
    lowered = requested_path.lower()
    if lowered.endswith(accepted):
        return requested_path
    return requested_path + APPENDED_EXTENSION[output_format]


@dataclass(frozen=True)
class OutputLayout:
    """Everything needed to turn an Item into paths on disk."""

    export_target: str
    step_extension: str = '.step'
    archive_extension: str = '.f3d'
    max_path_length: int = DEFAULT_MAX_PATH_LENGTH

    def __post_init__(self):
        # An unaccepted extension would be silently appended to rather than
        # honoured, giving 'Lid.foo.stp'. Refuse it at construction instead.
        for value, output_format in (
                (self.archive_extension, OutputFormat.FUSION_ARCHIVE),
                (self.step_extension, OutputFormat.STEP)):
            if value.lower() not in ACCEPTED_EXTENSIONS[output_format]:
                raise ValueError(
                    '{!r} is not an extension the {} exporter honours; it would '
                    'append {!r} instead. Accepted: {}'.format(
                        value, output_format.name,
                        APPENDED_EXTENSION[output_format],
                        ', '.join(ACCEPTED_EXTENSIONS[output_format])))

    # -- directories ------------------------------------------------------

    def metadata_dir(self):
        return os.path.join(self.export_target, METADATA_DIR)

    def manifest_path(self):
        return os.path.join(self.metadata_dir(), MANIFEST_FILENAME)

    def staging_root(self):
        return os.path.join(self.metadata_dir(), STAGING_DIRNAME)

    def superseded_root(self):
        return os.path.join(self.metadata_dir(), SUPERSEDED_DIRNAME)

    def stop_flag_path(self):
        return os.path.join(self.metadata_dir(), STOP_FILENAME)

    def mirror_dir(self, segments):
        """The Mirror Folder for a Fusion Project or Fusion Folder.

        ``segments`` is the chain of directory names below the Export Target,
        project first. Normally these come from core.folders.DirectoryPlan, which
        has already resolved collisions between sibling folders. Each segment is
        sanitised again here regardless: sanitising is idempotent, so a resolved
        name passes through unchanged, and raw names stay safe if a caller
        bypasses the plan.
        """
        parts = [self.export_target]
        parts.extend(naming.sanitise(segment) for segment in segments)
        return os.path.join(*parts)

    def format_dir(self, segments, output_format):
        """The Format Folder, which sits at the leaf (SPEC.md section 8.1)."""
        return os.path.join(self.mirror_dir(segments), output_format.folder_name)

    def links_only_note_path(self, segments,
                             output_format=OutputFormat.FUSION_ARCHIVE):
        return os.path.join(
            self.format_dir(segments, output_format), LINKS_ONLY_NOTE_FILENAME)

    # -- files ------------------------------------------------------------

    def extension_for(self, output_format, original_extension=None):
        """The extension a file of this format should end up with."""
        if output_format is OutputFormat.FUSION_ARCHIVE:
            return self.archive_extension
        if output_format is OutputFormat.STEP:
            return self.step_extension
        if original_extension is None:
            raise ValueError(
                'ORIGINAL passthrough needs the Item\'s own extension')
        return '.' + naming.sanitise(original_extension.lstrip('.'))

    def requested_path(self, segments, output_format, stem,
                       original_extension=None):
        """The path handed to the exporter, extension included.

        Including the extension is deliberate: an extension the exporter accepts
        is honoured verbatim, which is the only way to choose between .step and
        .stp (SPEC.md section 14.2).
        """
        extension = self.extension_for(output_format, original_extension)
        return os.path.join(
            self.format_dir(segments, output_format), stem + extension)

    def expected_path(self, segments, output_format, stem,
                      original_extension=None):
        """Where the file should actually be once written.

        This is what verification checks for (SPEC.md section 7.6). It is derived
        by applying the exporter's own rule to the requested path rather than
        assuming the two are equal -- they are equal only because
        ``__post_init__`` refuses an extension that would be appended to.
        """
        return exporter_output_path(
            self.requested_path(segments, output_format, stem,
                                original_extension),
            output_format)

    # -- limits -----------------------------------------------------------

    def is_too_long(self, path):
        """SPEC.md section 8.5: an over-long path fails that Design individually.

        ``max_path_length`` is MAX_PATH, which counts the terminating NUL, so the
        longest usable path is one character shorter: 259 by default.
        """
        return len(path) >= self.max_path_length
