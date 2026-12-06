"""Running the exporters and checking what they wrote (SPEC.md section 7.6).

Four platform facts shape this module:

* The export call's return value is documented only as "true if successful" but is
  reported to be wrong in both directions (SPEC.md section 3.8). It is recorded and
  ignored. Truth comes from the filesystem.
* The filesystem only tells the truth if nothing else could have put the file
  there. So every export is written into a fresh staging area and promoted to its
  final path only once it has been found there. Writing straight to the final path
  would let a file left by an earlier run "verify" an export that silently wrote
  nothing.
* The options *factory* can raise before ``execute`` is ever reached -- an illegal
  character in a path raises "The selected folder does not exist". Both calls are
  therefore wrapped.
* Each exporter appends its own extension unless handed a path it recognises
  (SPEC.md section 14.2). The staged path always carries the configured extension,
  and if the exporter writes under some other name anyway, the one file in the
  staging area is taken regardless.

The exporter is handed the staging path; ``ExportAttempt.requested_path`` records
it as handed.
"""

import os

from ..core import staging
from ..core.outcomes import ExportAttempt
from ..core.paths import OutputFormat


def _options_for(export_manager, output_format, requested_path, want_temp_ids):
    if output_format is OutputFormat.FUSION_ARCHIVE:
        return export_manager.createFusionArchiveExportOptions(requested_path)
    if output_format is OutputFormat.STEP:
        options = export_manager.createSTEPExportOptions(requested_path)
        # The only genuine STEP option the in-app API offers (SPEC.md section 8.4).
        try:
            options.wantTempIds = bool(want_temp_ids)
        except Exception:
            pass
        return options
    raise ValueError('{} is not produced by an exporter'.format(output_format))


def export(design, layout, segments, stem, output_format, want_temp_ids=False):
    """Export one format of one Design, verify it, and move it into place.

    Returns an ExportAttempt. ``written_file`` is None unless this call produced a
    non-empty file, whatever the export call claimed; ``error`` holds the reason
    when one is known.
    """
    expected_path = layout.expected_path(segments, output_format, stem)

    try:
        area = staging.new_area(layout.staging_root())
    except OSError as error:
        return ExportAttempt(output_format, expected_path, expected_path, None,
                             'could not create staging area: {}'.format(error),
                             None)

    try:
        requested_path = staging.staged_path(
            area, expected_path, layout.is_too_long)
        if requested_path is None:
            return ExportAttempt(output_format, expected_path, expected_path, None,
                                 'the staging path would exceed the path limit',
                                 None)

        call_returned = None
        try:
            options = _options_for(
                design.exportManager, output_format, requested_path, want_temp_ids)
            if not options:
                return ExportAttempt(output_format, requested_path, expected_path,
                                     None, 'the options factory returned nothing',
                                     None)
            call_returned = design.exportManager.execute(options)
        except Exception as error:
            return ExportAttempt(output_format, requested_path, expected_path,
                                 call_returned, '{}: {}'.format(
                                     type(error).__name__, error), None)

        found, problem = staging.locate_single_file(area)
        if found is None:
            # A missing file is the ordinary "no file produced" outcome; anything
            # stranger (several files) is worth stating.
            stray = problem if 'expected one' in (problem or '') else None
            return ExportAttempt(output_format, requested_path, expected_path,
                                 call_returned, stray, None)

        try:
            written = staging.promote(found, expected_path)
        except OSError as error:
            return ExportAttempt(output_format, requested_path, expected_path,
                                 call_returned,
                                 'could not move the export into place: {}'.format(
                                     error), None)
        return ExportAttempt(output_format, requested_path, expected_path,
                             call_returned, None, written)
    finally:
        staging.discard(area)
