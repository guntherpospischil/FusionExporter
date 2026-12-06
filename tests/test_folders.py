"""SPEC.md section 8.5 -- naming the Mirror Folders from the whole tree."""

import os
import random
import unittest

from fusion_exporter.core.folders import (
    FORMAT_FOLDER_NAMES, DirectoryPlan, FolderNode)
from fusion_exporter.core.naming import fold
from fusion_exporter.core.paths import METADATA_DIR, OutputFormat, OutputLayout


def project(node_id='p', name='Gearbox'):
    return FolderNode(node_id, name, None)


def folder(node_id, name, parent_id='p'):
    return FolderNode(node_id, name, parent_id)


class SiblingCollisions(unittest.TestCase):

    def test_distinct_siblings_are_untouched(self):
        plan = DirectoryPlan([project(), folder('a', 'Housing'), folder('b', 'Lid')])
        self.assertEqual(plan.name_of('a'), 'Housing')
        self.assertEqual(plan.name_of('b'), 'Lid')

    def test_case_only_siblings_are_both_decorated(self):
        # The bug this module exists for: these used to merge into one directory
        # and mix their Designs with no record of it.
        plan = DirectoryPlan(
            [project(), folder('a', 'Housing'), folder('b', 'housing')])
        a, b = plan.name_of('a'), plan.name_of('b')
        self.assertNotEqual(fold(a), fold(b))
        self.assertTrue(a.startswith('Housing ['))
        self.assertTrue(b.startswith('housing ['))

    def test_names_colliding_after_sanitising_are_kept_apart(self):
        plan = DirectoryPlan([project(), folder('a', 'A/B'), folder('b', 'A:B')])
        self.assertNotEqual(fold(plan.name_of('a')), fold(plan.name_of('b')))

    def test_identical_names_are_kept_apart(self):
        # Two Fusion Folders can share a name exactly; only their ids differ.
        plan = DirectoryPlan([project(), folder('a', 'Parts'), folder('b', 'Parts')])
        self.assertNotEqual(plan.name_of('a'), plan.name_of('b'))

    def test_same_name_under_different_parents_does_not_collide(self):
        plan = DirectoryPlan([
            project(),
            folder('x', 'Left'), folder('y', 'Right'),
            folder('x1', 'Housing', 'x'), folder('y1', 'Housing', 'y'),
        ])
        self.assertEqual(plan.name_of('x1'), 'Housing')
        self.assertEqual(plan.name_of('y1'), 'Housing')

    def test_resolution_is_independent_of_node_order(self):
        nodes = [project(), folder('a', 'Housing'), folder('b', 'housing'),
                 folder('c', 'HOUSING'), folder('d', 'Lid')]
        reference = DirectoryPlan(nodes)
        for seed in range(5):
            shuffled = list(nodes)
            random.Random(seed).shuffle(shuffled)
            plan = DirectoryPlan(shuffled)
            for node in nodes:
                self.assertEqual(plan.name_of(node.node_id),
                                 reference.name_of(node.node_id))


class ReservedNames(unittest.TestCase):
    """The tool's own directories already occupy part of each namespace."""

    def test_every_format_folder_name_is_reserved_inside_a_project(self):
        for name in FORMAT_FOLDER_NAMES:
            plan = DirectoryPlan([project(), folder('a', name)])
            self.assertNotEqual(fold(plan.name_of('a')), fold(name), name)

    def test_reservation_ignores_case(self):
        plan = DirectoryPlan([project(), folder('a', 'STEP')])
        self.assertTrue(plan.name_of('a').startswith('STEP ['))

    def test_reserved_inside_nested_folders_too(self):
        plan = DirectoryPlan(
            [project(), folder('a', 'Housing'), folder('b', 'f3d', 'a')])
        self.assertTrue(plan.name_of('b').startswith('f3d ['))

    def test_metadata_dir_is_reserved_at_the_root(self):
        plan = DirectoryPlan([project('p', METADATA_DIR)])
        self.assertNotEqual(fold(plan.name_of('p')), fold(METADATA_DIR))

    def test_format_folder_names_are_not_reserved_at_the_root(self):
        # The root holds projects and the metadata folder, never Format Folders,
        # so a Fusion Project called "step" needs no decoration.
        plan = DirectoryPlan([project('p', 'step')])
        self.assertEqual(plan.name_of('p'), 'step')

    def test_a_reserved_clash_and_a_sibling_clash_together(self):
        plan = DirectoryPlan(
            [project(), folder('a', 'step'), folder('b', 'STEP'), folder('c', 'Lid')])
        names = {plan.name_of(i) for i in 'abc'}
        self.assertEqual(len({fold(n) for n in names}), 3)
        self.assertNotIn('step', {fold(n) for n in names})
        self.assertEqual(plan.name_of('c'), 'Lid')


class LocationChains(unittest.TestCase):

    def setUp(self):
        self.plan = DirectoryPlan([
            project(), folder('a', 'Housing'), folder('b', 'Covers', 'a')])

    def test_segments_follow_the_chain(self):
        self.assertEqual(self.plan.segments_for(('p', 'a', 'b')),
                         ('Gearbox', 'Housing', 'Covers'))

    def test_a_project_alone_is_a_valid_location(self):
        self.assertEqual(self.plan.segments_for(('p',)), ('Gearbox',))

    def test_a_broken_chain_is_refused(self):
        # A mismatched chain would silently put files in the wrong place.
        with self.assertRaises(ValueError):
            self.plan.segments_for(('p', 'b'))

    def test_a_chain_not_starting_at_a_project_is_refused(self):
        with self.assertRaises(ValueError):
            self.plan.segments_for(('a', 'b'))

    def test_an_unknown_id_is_refused(self):
        with self.assertRaises(KeyError):
            self.plan.segments_for(('p', 'nope'))

    def test_an_empty_location_is_refused(self):
        with self.assertRaises(ValueError):
            self.plan.segments_for(())


class Validation(unittest.TestCase):

    def test_duplicate_node_ids_are_refused(self):
        with self.assertRaises(ValueError):
            DirectoryPlan([project(), folder('a', 'X'), folder('a', 'Y')])

    def test_an_unknown_parent_is_refused(self):
        with self.assertRaises(ValueError):
            DirectoryPlan([project(), folder('a', 'X', 'ghost')])

    def test_node_id_is_required(self):
        with self.assertRaises(ValueError):
            FolderNode('', 'X')


class EndToEndWithTheLayout(unittest.TestCase):

    def test_a_decorated_folder_survives_path_construction(self):
        # OutputLayout sanitises every segment again; that must be a no-op on a
        # name the plan already resolved, or decoration would be undone.
        target = os.path.join('D:', os.sep, 'Archive')
        plan = DirectoryPlan([project(), folder('a', 'step'), folder('b', 'Lid')])
        segments = plan.segments_for(('p', 'a'))
        path = OutputLayout(target).expected_path(
            segments, OutputFormat.STEP, 'Bracket')
        self.assertEqual(
            path, os.path.join(target, 'Gearbox', segments[1], 'step',
                               'Bracket.step'))
        # The Fusion Folder called "step" and the STEP Format Folder are distinct.
        self.assertNotEqual(fold(segments[1]), 'step')


if __name__ == '__main__':
    unittest.main()
