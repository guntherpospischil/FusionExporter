"""The supervisor's Windows module, as far as it can be tested without Fusion."""

import os
import tempfile
import unittest

from fusion_exporter.supervisor import windows


class Liveness(unittest.TestCase):

    def setUp(self):
        self.original = windows.running_image_names

    def tearDown(self):
        windows.running_image_names = self.original

    def test_a_lingering_launcher_does_not_count_as_fusion_running(self):
        # Observed: the launcher stays beside Fusion360.exe, and would outlive a
        # crash; liveness must look at the main process alone.
        windows.running_image_names = lambda: {'fusionlauncher.exe'}
        self.assertFalse(windows.FusionProcess('launcher.exe').is_running())

    def test_the_main_process_counts(self):
        windows.running_image_names = lambda: {'fusion360.exe'}
        self.assertTrue(windows.FusionProcess('launcher.exe').is_running())

    def test_the_preflight_check_still_sees_either(self):
        # Before starting, any Fusion process means "close it first".
        windows.running_image_names = lambda: {'fusionlauncher.exe'}
        self.assertTrue(windows.fusion_running())


class Launcher(unittest.TestCase):

    def place(self, root, folder, ini=False, when=0):
        os.makedirs(os.path.join(root, folder))
        path = os.path.join(root, folder, 'FusionLauncher.exe')
        open(path, 'w').close()
        os.utime(path, (when, when))
        if ini:
            open(path + '.ini', 'w').close()
            os.utime(path + '.ini', (when, when))
        return path

    def test_the_launcher_beside_its_ini_wins_over_a_newer_one_without(self):
        # Observed after an update: the version folder held a newer launcher
        # with no .ini, which only shows "Configuration file ... is missing".
        with tempfile.TemporaryDirectory() as root:
            stub = self.place(root, '6a0c', ini=True, when=1000)
            self.place(root, 'dad4', when=2000)
            self.assertEqual(windows.find_launcher(root), stub)

    def test_the_newest_ini_wins_among_several(self):
        with tempfile.TemporaryDirectory() as root:
            self.place(root, 'old', ini=True, when=1000)
            new = self.place(root, 'new', ini=True, when=2000)
            self.assertEqual(windows.find_launcher(root), new)

    def test_none_without_an_ini(self):
        with tempfile.TemporaryDirectory() as root:
            self.place(root, 'dad4', when=2000)
            self.assertIsNone(windows.find_launcher(root))


class Writability(unittest.TestCase):

    def test_checking_creates_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            target = os.path.join(root, 'Not', 'Yet', 'There')
            self.assertTrue(windows.target_writable(target))
            self.assertFalse(os.path.exists(os.path.join(root, 'Not')))

    def test_an_existing_target_is_checked_directly(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertTrue(windows.target_writable(root))
            self.assertEqual(os.listdir(root), [])

    def test_a_file_in_the_way_is_not_writable(self):
        with tempfile.TemporaryDirectory() as root:
            blocker = os.path.join(root, 'file')
            open(blocker, 'w').close()
            self.assertFalse(windows.target_writable(os.path.join(blocker, 'Export')))


if __name__ == '__main__':
    unittest.main()
