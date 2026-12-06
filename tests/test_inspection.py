"""SPEC.md section 7.2 -- what a STEP export can be trusted to contain."""

import unittest

from fusion_exporter.core.inspection import DesignFacts, inspect
from fusion_exporter.core.outcomes import Failure, Warning_


def facts(**kwargs):
    defaults = dict(brep_body_count=2, solid_body_count=2, mesh_body_count=0,
                    tspline_body_count=0, is_parametric=True)
    defaults.update(kwargs)
    return DesignFacts(**defaults)


class CleanDesign(unittest.TestCase):

    def test_exports_step_with_nothing_to_say(self):
        decision = inspect(facts())
        self.assertTrue(decision.export_step)
        self.assertFalse(decision.reveal_hidden)
        self.assertEqual(decision.warnings, ())
        self.assertIsNone(decision.failure)
        self.assertEqual(decision.notes, ())


class TSplineRefusal(unittest.TestCase):
    """The check that converts a run-stalling dialog into one recorded failure."""

    def test_tsplines_with_the_timeline_off_refuse_step(self):
        decision = inspect(facts(tspline_body_count=1, is_parametric=False))
        self.assertFalse(decision.export_step)
        self.assertIs(decision.failure, Failure.TSPLINE_TIMELINE_DISABLED)
        self.assertIn('blocking dialog', decision.notes[-1])

    def test_tsplines_with_the_timeline_on_are_fine(self):
        decision = inspect(facts(tspline_body_count=3, is_parametric=True))
        self.assertTrue(decision.export_step)
        self.assertIsNone(decision.failure)

    def test_direct_modelling_without_tsplines_is_fine(self):
        decision = inspect(facts(tspline_body_count=0, is_parametric=False))
        self.assertTrue(decision.export_step)

    def test_an_unknown_design_type_with_tsplines_is_refused(self):
        # Cheap and targeted: one Design, retried next run. A stall costs a whole
        # restart cycle.
        decision = inspect(facts(tspline_body_count=1, is_parametric=None,
                                 unreadable=('design type',)))
        self.assertFalse(decision.export_step)
        self.assertTrue(any('unknown state' in n for n in decision.notes))

    def test_an_unknown_tspline_count_is_not_refused(self):
        # The deliberate asymmetry: refusing here would lose the STEP of every
        # direct-modelling Design whenever the count is unreadable.
        decision = inspect(facts(tspline_body_count=None, is_parametric=False,
                                 unreadable=('T-Spline bodies',)))
        self.assertTrue(decision.export_step)
        self.assertTrue(any('could not read' in n for n in decision.notes))

    def test_refusal_takes_precedence_over_warnings(self):
        decision = inspect(facts(tspline_body_count=1, is_parametric=False,
                                 solid_body_count=0,
                                 hidden_components=('Cover:1',)))
        self.assertFalse(decision.export_step)
        self.assertEqual(decision.warnings, ())

    def test_wording_is_singular_and_plural(self):
        one = inspect(facts(tspline_body_count=1, is_parametric=False))
        two = inspect(facts(tspline_body_count=2, is_parametric=False))
        self.assertIn('1 T-Spline body ', one.notes[-1])
        self.assertIn('2 T-Spline bodies ', two.notes[-1])


class HiddenComponents(unittest.TestCase):

    def test_hidden_components_are_warned_about_and_named(self):
        decision = inspect(facts(hidden_components=('Cover:1', 'Screw:4')))
        self.assertTrue(decision.export_step)
        self.assertFalse(decision.reveal_hidden)
        self.assertEqual(decision.warnings, (Warning_.HIDDEN_COMPONENTS_OMITTED,))
        self.assertIn('Cover:1', decision.notes[0])
        self.assertIn('Screw:4', decision.notes[0])

    def test_force_visibility_reveals_instead_of_warning(self):
        decision = inspect(facts(hidden_components=('Cover:1',)),
                           force_visibility=True)
        self.assertTrue(decision.reveal_hidden)
        self.assertEqual(decision.warnings, ())
        self.assertIn('made 1 hidden component visible', decision.notes[0])

    def test_a_long_list_is_summarised(self):
        names = tuple('Part:{}'.format(n) for n in range(12))
        decision = inspect(facts(hidden_components=names))
        self.assertIn('and 7 more', decision.notes[0])
        self.assertNotIn('Part:11', decision.notes[0])


class SolidBodies(unittest.TestCase):

    def test_surfaces_only_still_export_and_are_warned(self):
        # Surfaces are valid STEP geometry, so unlike meshes they are exported.
        decision = inspect(facts(solid_body_count=0, brep_body_count=2))
        self.assertTrue(decision.export_step)
        self.assertEqual(decision.warnings, (Warning_.NO_SOLID_BODIES,))
        self.assertIn('2 surface bodies only', decision.notes[0])

    def test_one_surface_is_singular(self):
        decision = inspect(facts(solid_body_count=0, brep_body_count=1))
        self.assertIn('1 surface body only', decision.notes[0])

    def test_an_empty_design_is_warned_without_a_breakdown(self):
        decision = inspect(facts(solid_body_count=0, brep_body_count=0))
        self.assertEqual(decision.notes, ('STEP contains no solid bodies',))

    def test_an_unknown_solid_count_does_not_claim_there_are_none(self):
        # None must never masquerade as zero.
        decision = inspect(facts(solid_body_count=None, brep_body_count=None,
                                 unreadable=('bodies',)))
        self.assertNotIn(Warning_.NO_SOLID_BODIES, decision.warnings)
        self.assertIn('could not read: bodies', decision.notes[0])

    def test_hidden_and_no_solids_together(self):
        decision = inspect(facts(solid_body_count=0, brep_body_count=1,
                                 hidden_components=('A:1',)))
        self.assertEqual(set(decision.warnings),
                         {Warning_.HIDDEN_COMPONENTS_OMITTED,
                          Warning_.NO_SOLID_BODIES})


class MeshOnly(unittest.TestCase):
    """A mesh-only Design gets no STEP export: nothing STEP can carry, and a
    conversion Autodesk documents can hang indefinitely."""

    def test_mesh_only_skips_step_with_a_warning(self):
        decision = inspect(facts(brep_body_count=0, solid_body_count=0,
                                 mesh_body_count=2))
        self.assertFalse(decision.export_step)
        self.assertIsNone(decision.failure)  # skipped, not refused
        self.assertEqual(decision.warnings, (Warning_.STEP_SKIPPED_MESH_ONLY,))
        self.assertIn('2 mesh bodies', decision.notes[0])

    def test_one_mesh_is_singular(self):
        decision = inspect(facts(brep_body_count=0, solid_body_count=0,
                                 mesh_body_count=1))
        self.assertIn('1 mesh body)', decision.notes[0])

    def test_meshes_beside_solids_still_export(self):
        # The solids are the value. The hang risk of a complex mesh remains here,
        # and is the watchdog's to catch.
        decision = inspect(facts(brep_body_count=2, solid_body_count=2,
                                 mesh_body_count=3))
        self.assertTrue(decision.export_step)
        self.assertEqual(decision.warnings, ())

    def test_meshes_beside_surfaces_still_export(self):
        decision = inspect(facts(brep_body_count=1, solid_body_count=0,
                                 mesh_body_count=3))
        self.assertTrue(decision.export_step)
        self.assertEqual(decision.warnings, (Warning_.NO_SOLID_BODIES,))

    def test_hidden_components_are_moot_when_step_is_skipped(self):
        decision = inspect(facts(brep_body_count=0, solid_body_count=0,
                                 mesh_body_count=1, hidden_components=('A:1',)))
        self.assertEqual(decision.warnings, (Warning_.STEP_SKIPPED_MESH_ONLY,))

    def test_an_unknown_body_count_is_not_assumed_mesh_only(self):
        # Unknown is not zero: skipping would be a guess.
        decision = inspect(facts(brep_body_count=None, solid_body_count=None,
                                 mesh_body_count=2, unreadable=('bodies',)))
        self.assertTrue(decision.export_step)

    def test_the_tspline_refusal_outranks_the_mesh_skip(self):
        # T-Splines are geometry that would export with the timeline on, so the
        # Design needs fixing: Failed, not merely warned.
        decision = inspect(facts(brep_body_count=0, solid_body_count=0,
                                 mesh_body_count=1, tspline_body_count=1,
                                 is_parametric=False))
        self.assertIs(decision.failure, Failure.TSPLINE_TIMELINE_DISABLED)

    def test_an_empty_design_still_exports(self):
        # No meshes either: nothing to convert, so no hang risk, and the empty
        # result is reported rather than skipped.
        decision = inspect(facts(brep_body_count=0, solid_body_count=0,
                                 mesh_body_count=0))
        self.assertTrue(decision.export_step)
        self.assertEqual(decision.warnings, (Warning_.NO_SOLID_BODIES,))


if __name__ == '__main__':
    unittest.main()
