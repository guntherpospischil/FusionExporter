"""SPEC.md section 7.3 -- the note that travels with a references-only archive."""

import os
import unittest

from fusion_exporter.core.items import ItemKind
from fusion_exporter.core.linknotes import (
    ChildReference, LinkedArchive, note_path_for, notes_for)
from fusion_exporter.core.outcomes import (
    Failure, ItemResult, Outcome, Warning_, WrittenFile)
from fusion_exporter.core.paths import LINKS_ONLY_NOTE_FILENAME, OutputLayout

TARGET = os.path.join('D:', os.sep, 'Archive')
LAYOUT = OutputLayout(TARGET)
WHEN = '2026-12-05 21:00:00'


def at(*parts):
    return os.path.join(TARGET, *parts)


def linked_result(item_id, name, folder=('Gearbox',), step=True):
    files = [WrittenFile(at(*folder + ('f3d', name + '.f3d')), 100)]
    if step:
        files.append(WrittenFile(at(*folder + ('step', name + '.step')), 200))
    return ItemResult(
        item_id=item_id, name=name, fusion_path=folder,
        kind=ItemKind.LINKED_DESIGN.value,
        outcome=Outcome.EXPORTED_WITH_WARNING,
        warnings=(Warning_.ARCHIVE_REFERENCES_ONLY,), files=tuple(files))


def design_result(item_id, name, folder=('Gearbox', 'Parts')):
    return ItemResult(
        item_id=item_id, name=name, fusion_path=folder,
        kind=ItemKind.DESIGN.value, outcome=Outcome.EXPORTED,
        files=(WrittenFile(at(*folder + ('f3d', name + '.f3d')), 50),
               WrittenFile(at(*folder + ('step', name + '.step')), 60)))


def failed_result(item_id, name):
    return ItemResult(
        item_id=item_id, name=name, fusion_path=('Gearbox', 'Parts'),
        kind=ItemKind.DESIGN.value, outcome=Outcome.FAILED,
        failure=Failure.NO_FILE_PRODUCED)


def render(linked, results, walked_ids=None):
    by_id = {r.item_id: r for r in results}
    walked = set(walked_ids) if walked_ids is not None else set(by_id)
    return notes_for(linked, by_id, walked, LAYOUT, WHEN)


class Placement(unittest.TestCase):

    def test_the_note_sits_beside_the_archive(self):
        assembly = linked_result('asm', 'Gearbox')
        notes = render([LinkedArchive(assembly, ())], [assembly])
        self.assertEqual(list(notes),
                         [at('Gearbox', 'f3d', LINKS_ONLY_NOTE_FILENAME)])

    def test_one_note_per_folder_listing_every_archive_in_it(self):
        a = linked_result('a', 'Zeta')
        b = linked_result('b', 'Alpha')
        notes = render([LinkedArchive(a, ()), LinkedArchive(b, ())], [a, b])
        self.assertEqual(len(notes), 1)
        text = next(iter(notes.values()))
        # Ordered by name, so a re-run writes an identical note.
        self.assertLess(text.index('Alpha.f3d'), text.index('Zeta.f3d'))

    def test_separate_folders_get_separate_notes(self):
        a = linked_result('a', 'One', folder=('Gearbox',))
        b = linked_result('b', 'Two', folder=('Gearbox', 'Sub'))
        notes = render([LinkedArchive(a, ()), LinkedArchive(b, ())], [a, b])
        self.assertEqual(len(notes), 2)

    def test_no_note_when_the_archive_was_never_written(self):
        # Nothing misleading is on disk, so there is nothing to warn about.
        failed = ItemResult(
            item_id='asm', name='Gearbox', fusion_path=('Gearbox',),
            kind=ItemKind.LINKED_DESIGN.value, outcome=Outcome.FAILED,
            failure=Failure.OPEN_FAILED)
        self.assertEqual(render([LinkedArchive(failed, ())], [failed]), {})

    def test_nothing_linked_means_no_notes(self):
        self.assertEqual(render([], []), {})


class Content(unittest.TestCase):

    def setUp(self):
        self.assembly = linked_result('asm', 'Gearbox')

    def note(self, children, results, walked_ids=None):
        notes = render([LinkedArchive(self.assembly, children)],
                       [self.assembly] + results, walked_ids)
        return next(iter(notes.values()))

    def test_says_plainly_that_this_is_not_a_backup(self):
        text = self.note((), [])
        self.assertIn('NOT self-contained backups', text)
        self.assertIn(WHEN, text)

    def test_points_at_the_step_with_the_complete_geometry(self):
        text = self.note((), [])
        self.assertIn('complete geometry: ' + os.path.join(
            'Gearbox', 'step', 'Gearbox.step'), text)

    def test_says_so_when_there_is_no_step(self):
        self.assembly = linked_result('asm', 'Gearbox', step=False)
        self.assertIn('no STEP file was written', self.note((), []))

    def test_an_exported_child_is_given_by_relative_path(self):
        bolt = design_result('bolt', 'Bolt')
        text = self.note((ChildReference('bolt', 'Bolt'),), [bolt])
        self.assertIn(os.path.join('Gearbox', 'Parts', 'f3d', 'Bolt.f3d'), text)
        self.assertNotIn(TARGET, text)  # relative: survives moving the tree

    def test_a_failed_child_is_reported_not_hidden(self):
        text = self.note((ChildReference('bolt', 'Bolt'),),
                         [failed_result('bolt', 'Bolt')])
        self.assertIn('not exported in this run (no file produced)', text)

    def test_a_child_outside_the_export_is_reported(self):
        text = self.note((ChildReference('elsewhere', 'Motor'),), [])
        self.assertIn('not part of this export', text)

    def test_a_child_the_run_never_reached_is_reported(self):
        # The run stopped before getting to it.
        text = self.note((ChildReference('later', 'Cover'),), [],
                         walked_ids={'asm', 'later'})
        self.assertIn('not reached in this run', text)

    def test_a_nested_assembly_is_flagged(self):
        sub = linked_result('sub', 'Subassembly', folder=('Gearbox', 'Parts'))
        text = self.note((ChildReference('sub', 'Subassembly'),), [sub])
        self.assertIn('(itself references-only)', text)

    def test_unlistable_references_are_not_passed_off_as_none(self):
        self.assertIn('could not be listed', self.note(None, []))

    def test_an_empty_reference_list_is_stated(self):
        self.assertIn('none reported by Fusion', self.note((), []))

    def test_children_are_ordered_and_aligned(self):
        bolt = design_result('bolt', 'Bolt')
        washer = design_result('w', 'Washer-M8')
        text = self.note((ChildReference('w', 'Washer-M8'),
                          ChildReference('bolt', 'Bolt')), [bolt, washer])
        bolt_line = next(l for l in text.splitlines() if 'Bolt.f3d' in l)
        washer_line = next(l for l in text.splitlines() if 'Washer-M8.f3d' in l)
        self.assertLess(text.index(bolt_line), text.index(washer_line))
        self.assertEqual(bolt_line.index('Gearbox'), washer_line.index('Gearbox'))

    def test_identical_inputs_give_an_identical_note(self):
        bolt = design_result('bolt', 'Bolt')
        children = (ChildReference('bolt', 'Bolt'),)
        self.assertEqual(self.note(children, [bolt]), self.note(children, [bolt]))


class NotePath(unittest.TestCase):

    def test_beside_the_archive(self):
        assembly = linked_result('asm', 'Gearbox', folder=('Gearbox', 'Sub'))
        self.assertEqual(note_path_for(assembly, LAYOUT),
                         at('Gearbox', 'Sub', 'f3d', LINKS_ONLY_NOTE_FILENAME))

    def test_none_without_an_archive(self):
        failed = ItemResult(
            item_id='asm', name='Gearbox', fusion_path=('Gearbox',),
            kind=ItemKind.LINKED_DESIGN.value, outcome=Outcome.FAILED,
            failure=Failure.OPEN_FAILED)
        self.assertIsNone(note_path_for(failed, LAYOUT))

    def test_agrees_with_where_notes_for_writes(self):
        assembly = linked_result('asm', 'Gearbox')
        notes = render([LinkedArchive(assembly, ())], [assembly])
        self.assertEqual(list(notes), [note_path_for(assembly, LAYOUT)])


if __name__ == '__main__':
    unittest.main()
