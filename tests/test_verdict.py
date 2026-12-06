"""SPEC.md section 11.1 -- turning what happened into exactly one Outcome."""

import unittest

from fusion_exporter.core.inspection import InspectionDecision
from fusion_exporter.core.items import ItemKind
from fusion_exporter.core.outcomes import (
    ExportAttempt, Failure, Outcome, Warning_, WrittenFile)
from fusion_exporter.core.paths import OutputFormat
from fusion_exporter.core.verdict import compose, compose_passthrough

IDENTITY = dict(item_id='id-1', name='Lid', fusion_path=('Gearbox',),
                version_number=3)


def written(output_format, size=1000):
    path = 'D:/A/Gearbox/{0}/Lid.{0}'.format(output_format.folder_name)
    return ExportAttempt(output_format, path, path, True, None,
                         WrittenFile(path, size))


def missing(output_format, error=None, returned=True):
    path = 'D:/A/Gearbox/{0}/Lid.{0}'.format(output_format.folder_name)
    return ExportAttempt(output_format, path, path, returned, error, None)


ARCHIVE = OutputFormat.FUSION_ARCHIVE
STEP = OutputFormat.STEP
GO = InspectionDecision(export_step=True)


class Clean(unittest.TestCase):

    def test_both_files_written_is_exported(self):
        result = compose(ItemKind.DESIGN, GO, [written(ARCHIVE), written(STEP)],
                         **IDENTITY)
        self.assertIs(result.outcome, Outcome.EXPORTED)
        self.assertEqual(len(result.files), 2)
        self.assertEqual(result.kind, 'design')

    def test_a_revealed_export_is_clean_but_says_so(self):
        decision = InspectionDecision(
            export_step=True, reveal_hidden=True,
            notes=('made 1 hidden component visible for STEP: Cover:1',))
        result = compose(ItemKind.DESIGN, decision,
                         [written(ARCHIVE), written(STEP)], **IDENTITY)
        self.assertIs(result.outcome, Outcome.EXPORTED)
        self.assertIn('Cover:1', result.detail)


class Failures(unittest.TestCase):

    def test_a_missing_file_fails_whatever_the_call_returned(self):
        # SPEC section 3.8: the boolean is advisory; the disk is the truth.
        result = compose(ItemKind.DESIGN, GO,
                         [missing(ARCHIVE, returned=True), written(STEP)],
                         **IDENTITY)
        self.assertIs(result.outcome, Outcome.FAILED)
        self.assertIs(result.failure, Failure.NO_FILE_PRODUCED)
        self.assertIn('call returned True', result.detail)
        self.assertEqual(len(result.files), 1)  # the STEP that did arrive

    def test_a_raised_export_is_reported_as_such(self):
        result = compose(ItemKind.DESIGN, GO,
                         [written(ARCHIVE), missing(STEP, error='RuntimeError: 3')],
                         **IDENTITY)
        self.assertIs(result.failure, Failure.EXPORT_RAISED)
        self.assertIn('RuntimeError: 3', result.detail)

    def test_a_refused_step_fails_but_keeps_the_archive(self):
        decision = InspectionDecision(
            export_step=False, failure=Failure.TSPLINE_TIMELINE_DISABLED,
            notes=('1 T-Spline body with the timeline off: STEP refused',))
        result = compose(ItemKind.DESIGN, decision, [written(ARCHIVE)], **IDENTITY)
        self.assertIs(result.outcome, Outcome.FAILED)
        self.assertIs(result.failure, Failure.TSPLINE_TIMELINE_DISABLED)
        self.assertEqual(len(result.files), 1)
        # Failed, so the next run retries it (SPEC section 9.2).
        self.assertFalse(result.is_clean_export)

    def test_an_unexpected_failure_outranks_an_expected_refusal(self):
        decision = InspectionDecision(
            export_step=False, failure=Failure.TSPLINE_TIMELINE_DISABLED,
            notes=('STEP refused',))
        result = compose(ItemKind.DESIGN, decision, [missing(ARCHIVE)], **IDENTITY)
        self.assertIs(result.failure, Failure.NO_FILE_PRODUCED)
        self.assertIn('STEP refused', result.detail)  # nothing is lost

    def test_no_attempts_at_all_is_a_failure_not_a_success(self):
        result = compose(ItemKind.DESIGN, GO, [], **IDENTITY)
        self.assertIs(result.outcome, Outcome.FAILED)


class Warnings(unittest.TestCase):

    def test_inspection_warnings_carry_through(self):
        decision = InspectionDecision(
            export_step=True, warnings=(Warning_.NO_SOLID_BODIES,),
            notes=('STEP contains no solid bodies (2 surface bodies only)',))
        result = compose(ItemKind.DESIGN, decision,
                         [written(ARCHIVE), written(STEP)], **IDENTITY)
        self.assertIs(result.outcome, Outcome.EXPORTED_WITH_WARNING)
        self.assertEqual(result.warnings, (Warning_.NO_SOLID_BODIES,))
        self.assertIn('2 surface bodies only', result.detail)

    def test_a_skipped_step_is_a_warning_not_a_failure(self):
        # Mesh-only: STEP was not refused, there was simply nothing for it to
        # carry. The archive alone is a legitimate export.
        decision = InspectionDecision(
            export_step=False, warnings=(Warning_.STEP_SKIPPED_MESH_ONLY,),
            notes=('mesh-only Design (2 mesh bodies): STEP skipped',))
        result = compose(ItemKind.DESIGN, decision, [written(ARCHIVE)], **IDENTITY)
        self.assertIs(result.outcome, Outcome.EXPORTED_WITH_WARNING)
        self.assertEqual(result.warnings, (Warning_.STEP_SKIPPED_MESH_ONLY,))
        self.assertEqual(len(result.files), 1)
        self.assertIn('STEP skipped', result.detail)

    def test_a_linked_design_is_always_warned(self):
        result = compose(ItemKind.LINKED_DESIGN, GO,
                         [written(ARCHIVE), written(STEP)], **IDENTITY)
        self.assertIs(result.outcome, Outcome.EXPORTED_WITH_WARNING)
        self.assertEqual(result.warnings, (Warning_.ARCHIVE_REFERENCES_ONLY,))
        self.assertEqual(result.kind, 'linked_design')

    def test_linked_and_hidden_together(self):
        decision = InspectionDecision(
            export_step=True, warnings=(Warning_.HIDDEN_COMPONENTS_OMITTED,),
            notes=('STEP omits 1 hidden component: Cover:1',))
        result = compose(ItemKind.LINKED_DESIGN, decision,
                         [written(ARCHIVE), written(STEP)], **IDENTITY)
        self.assertEqual(set(result.warnings),
                         {Warning_.HIDDEN_COMPONENTS_OMITTED,
                          Warning_.ARCHIVE_REFERENCES_ONLY})
        self.assertIn('Cover:1', result.detail)
        self.assertIn('references only', result.detail)


class Passthrough(unittest.TestCase):

    def test_a_landed_original_is_exported(self):
        attempt = written(OutputFormat.ORIGINAL)
        result = compose_passthrough(attempt, **IDENTITY)
        self.assertIs(result.outcome, Outcome.EXPORTED)
        self.assertEqual(result.kind, 'untranslated_upload')
        self.assertEqual(result.files, (attempt.written_file,))

    def test_a_failed_download_is_reported_with_its_reason(self):
        attempt = missing(OutputFormat.ORIGINAL, error='nothing was downloaded',
                          returned=False)
        result = compose_passthrough(attempt, **IDENTITY)
        self.assertIs(result.outcome, Outcome.FAILED)
        self.assertIs(result.failure, Failure.DOWNLOAD_FAILED)
        self.assertIn('nothing was downloaded', result.detail)

    def test_no_reason_still_says_what_was_expected(self):
        result = compose_passthrough(missing(OutputFormat.ORIGINAL), **IDENTITY)
        self.assertIn('no usable file', result.detail)


if __name__ == '__main__':
    unittest.main()
