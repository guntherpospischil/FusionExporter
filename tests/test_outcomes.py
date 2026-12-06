"""SPEC.md section 11.1 -- one Outcome per Item, and what qualifies it."""

import unittest

from fusion_exporter.core.outcomes import (
    Failure, ItemResult, Outcome, SkipReason, Warning_, WrittenFile)


def result(**kwargs):
    defaults = dict(
        item_id='id-1', name='Lid', fusion_path=('P',), kind='design',
        outcome=Outcome.EXPORTED)
    defaults.update(kwargs)
    return ItemResult(**defaults)


class Invariants(unittest.TestCase):

    def test_failed_needs_a_failure_code(self):
        with self.assertRaises(ValueError):
            result(outcome=Outcome.FAILED)

    def test_skipped_needs_a_reason(self):
        with self.assertRaises(ValueError):
            result(outcome=Outcome.SKIPPED)

    def test_warned_needs_a_warning(self):
        with self.assertRaises(ValueError):
            result(outcome=Outcome.EXPORTED_WITH_WARNING)

    def test_a_warning_cannot_be_filed_as_a_clean_export(self):
        # The point of the four-outcome scheme: a flagged export must not be
        # counted as a win (SPEC section 11.1).
        with self.assertRaises(ValueError):
            result(outcome=Outcome.EXPORTED,
                   warnings=(Warning_.NO_SOLID_BODIES,))

    def test_valid_combinations_are_accepted(self):
        result(outcome=Outcome.FAILED, failure=Failure.PATH_TOO_LONG)
        result(outcome=Outcome.SKIPPED, skip_reason=SkipReason.DRAWING)
        result(outcome=Outcome.EXPORTED_WITH_WARNING,
               warnings=(Warning_.ARCHIVE_REFERENCES_ONLY,))


class CleanExport(unittest.TestCase):

    def test_only_a_warning_free_export_is_clean(self):
        self.assertTrue(result().is_clean_export)
        self.assertFalse(
            result(outcome=Outcome.EXPORTED_WITH_WARNING,
                   warnings=(Warning_.HIDDEN_COMPONENTS_OMITTED,)).is_clean_export)
        self.assertFalse(
            result(outcome=Outcome.SKIPPED,
                   skip_reason=SkipReason.DRAWING).is_clean_export)
        self.assertFalse(
            result(outcome=Outcome.FAILED,
                   failure=Failure.NO_FILE_PRODUCED).is_clean_export)


class Serialising(unittest.TestCase):

    def test_round_trips_through_plain_data(self):
        original = result(
            outcome=Outcome.EXPORTED_WITH_WARNING,
            warnings=(Warning_.NO_SOLID_BODIES, Warning_.HIDDEN_COMPONENTS_OMITTED),
            files=(WrittenFile('D:/a/Lid.step', 2048),),
            version_number=7, detail='two components hidden')
        data = original.to_dict()
        self.assertEqual(data['outcome'], 'exported_with_warning')
        self.assertEqual(
            data['warnings'], ['no_solid_bodies', 'hidden_components_omitted'])
        self.assertEqual(data['files'], [{'path': 'D:/a/Lid.step', 'size': 2048}])
        self.assertEqual(data['version_number'], 7)

    def test_absent_codes_serialise_as_null(self):
        data = result().to_dict()
        self.assertIsNone(data['failure'])
        self.assertIsNone(data['skip_reason'])


class WithDetail(unittest.TestCase):

    def test_appends_to_existing_detail(self):
        original = result(outcome=Outcome.EXPORTED_WITH_WARNING,
                          warnings=(Warning_.ARCHIVE_REFERENCES_ONLY,),
                          detail='archive contains references only')
        updated = original.with_detail('links-only note not written: too long')
        self.assertEqual(updated.detail, 'archive contains references only; '
                                         'links-only note not written: too long')
        self.assertIs(updated.outcome, original.outcome)
        self.assertEqual(updated.warnings, original.warnings)

    def test_starts_an_empty_detail_cleanly(self):
        self.assertEqual(result().with_detail('note').detail, 'note')

    def test_leaves_the_original_untouched(self):
        original = result()
        original.with_detail('note')
        self.assertEqual(original.detail, '')


if __name__ == '__main__':
    unittest.main()
