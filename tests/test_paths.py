"""SPEC.md section 8 -- the output tree."""

import os
import unittest

from fusion_exporter.core.paths import (
    METADATA_DIR, OutputFormat, OutputLayout, exporter_output_path)

TARGET = os.path.join('D:', os.sep, 'Archive')


def joined(*parts):
    return os.path.join(TARGET, *parts)


class TreeShape(unittest.TestCase):

    def setUp(self):
        self.layout = OutputLayout(TARGET)

    def test_format_folders_sit_at_the_leaf(self):
        # SPEC section 8.1 option (a): the mirrored tree is primary and the
        # Format Folder is innermost.
        self.assertEqual(
            self.layout.expected_path(
                ('Gearbox', 'Housing'), OutputFormat.STEP, 'Lid'),
            joined('Gearbox', 'Housing', 'step', 'Lid.step'))

    def test_a_design_at_a_project_root(self):
        self.assertEqual(
            self.layout.expected_path(
                ('Gearbox',), OutputFormat.FUSION_ARCHIVE, 'Frame'),
            joined('Gearbox', 'f3d', 'Frame.f3d'))

    def test_folder_names_are_sanitised_too(self):
        # SPEC section 8.5 only specifies filenames; Fusion Folder names are
        # equally free, so the same rule is applied to every segment.
        self.assertEqual(
            self.layout.expected_path(
                ('Gear/box', 'CON'), OutputFormat.STEP, 'Lid'),
            joined('Gear_box', 'CON_', 'step', 'Lid.step'))

    def test_metadata_dir_is_at_the_target_root(self):
        self.assertEqual(self.layout.metadata_dir(), joined(METADATA_DIR))
        self.assertTrue(self.layout.manifest_path().endswith('manifest.json'))

    def test_staging_is_inside_the_metadata_dir(self):
        # Same volume as the output, so promoting a download is an atomic rename.
        self.assertEqual(os.path.dirname(self.layout.staging_root()),
                         self.layout.metadata_dir())

    def test_links_only_note_sits_in_the_archive_folder(self):
        # SPEC section 7.3: the warning travels with the files.
        self.assertEqual(
            os.path.dirname(self.layout.links_only_note_path(('Gearbox',))),
            joined('Gearbox', 'f3d'))


class Extensions(unittest.TestCase):

    def test_step_extension_is_configurable(self):
        layout = OutputLayout(TARGET, step_extension='.stp')
        self.assertTrue(
            layout.expected_path(('P',), OutputFormat.STEP, 'Lid')
            .endswith('Lid.stp'))

    def test_passthrough_keeps_the_items_own_extension(self):
        layout = OutputLayout(TARGET)
        self.assertEqual(
            layout.expected_path(
                ('P',), OutputFormat.ORIGINAL, 'supplier', original_extension='sldprt'),
            joined('P', 'original', 'supplier.sldprt'))

    def test_passthrough_without_an_extension_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            OutputLayout(TARGET).expected_path(
                ('P',), OutputFormat.ORIGINAL, 'supplier')


class ExporterOutputRule(unittest.TestCase):
    """SPEC section 14.2, as measured by spikes/archive_extension_probe.

    These six cases are the probe's six observed rows. If a future Fusion changes
    the behaviour, re-running the probe and these tests disagree in the same place.
    """

    def test_archive_honours_f3d(self):
        self.assertEqual(
            exporter_output_path('probe-archive.f3d', OutputFormat.FUSION_ARCHIVE),
            'probe-archive.f3d')

    def test_archive_appends_to_an_f3z_name(self):
        # The API cannot write an f3z at all (SPEC section 3.4); naming one does
        # not persuade it, it just appends.
        self.assertEqual(
            exporter_output_path('probe-archive.f3z', OutputFormat.FUSION_ARCHIVE),
            'probe-archive.f3z.f3d')

    def test_archive_appends_when_there_is_no_extension(self):
        self.assertEqual(
            exporter_output_path('probe-archive-noext', OutputFormat.FUSION_ARCHIVE),
            'probe-archive-noext.f3d')

    def test_step_honours_both_step_and_stp(self):
        self.assertEqual(
            exporter_output_path('probe-step.step', OutputFormat.STEP),
            'probe-step.step')
        self.assertEqual(
            exporter_output_path('probe-step.stp', OutputFormat.STEP),
            'probe-step.stp')

    def test_step_appends_stp_not_step_when_there_is_no_extension(self):
        # The trap: a bare stem surrenders the choice of extension, and the
        # exporter's own default is .stp.
        self.assertEqual(
            exporter_output_path('probe-step-noext', OutputFormat.STEP),
            'probe-step-noext.stp')

    def test_the_rule_is_case_insensitive(self):
        self.assertEqual(
            exporter_output_path('Lid.F3D', OutputFormat.FUSION_ARCHIVE), 'Lid.F3D')

    def test_passthrough_is_never_touched(self):
        self.assertEqual(
            exporter_output_path('supplier.sldprt', OutputFormat.ORIGINAL),
            'supplier.sldprt')


class RequestedVersusExpected(unittest.TestCase):

    def test_they_agree_because_we_always_pass_an_accepted_extension(self):
        layout = OutputLayout(TARGET)
        for output_format in (OutputFormat.FUSION_ARCHIVE, OutputFormat.STEP):
            self.assertEqual(
                layout.requested_path(('P',), output_format, 'Lid'),
                layout.expected_path(('P',), output_format, 'Lid'),
                output_format)

    def test_choosing_stp_is_honoured_rather_than_appended_to(self):
        layout = OutputLayout(TARGET, step_extension='.stp')
        self.assertTrue(
            layout.expected_path(('P',), OutputFormat.STEP, 'Lid').endswith('Lid.stp'))

    def test_an_extension_the_exporter_would_not_honour_is_refused(self):
        # Allowing it would produce 'Lid.stepnc.stp' with no warning.
        with self.assertRaises(ValueError) as caught:
            OutputLayout(TARGET, step_extension='.stepnc')
        self.assertIn('.stp', str(caught.exception))

    def test_an_f3z_archive_extension_is_refused(self):
        with self.assertRaises(ValueError):
            OutputLayout(TARGET, archive_extension='.f3z')


class PathLength(unittest.TestCase):

    def test_short_paths_are_fine(self):
        self.assertFalse(OutputLayout(TARGET).is_too_long(joined('P', 'f3d', 'a.f3d')))

    def test_over_long_paths_are_detected(self):
        layout = OutputLayout(TARGET)
        deep = layout.expected_path(
            tuple('Folder{}'.format(n) for n in range(30)),
            OutputFormat.STEP, 'A' * 120)
        self.assertTrue(layout.is_too_long(deep))

    def test_the_limit_counts_the_terminating_nul(self):
        # MAX_PATH is 260 including the NUL: 259 characters fit, 260 do not.
        layout = OutputLayout(TARGET)
        self.assertFalse(layout.is_too_long('x' * 259))
        self.assertTrue(layout.is_too_long('x' * 260))

    def test_the_limit_is_configurable(self):
        # Windows long-path support, if enabled, raises this.
        layout = OutputLayout(TARGET, max_path_length=32000)
        deep = layout.expected_path(
            tuple('Folder{}'.format(n) for n in range(30)),
            OutputFormat.STEP, 'A' * 120)
        self.assertFalse(layout.is_too_long(deep))


if __name__ == '__main__':
    unittest.main()
