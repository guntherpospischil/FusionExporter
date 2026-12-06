"""SPEC.md section 11.4 -- driving Fusion's progress dialog."""

import unittest

from fusion_exporter.fusion.progress import DialogProgress, harmless


class FakeDialog:
    def __init__(self):
        self.isCancelButtonShown = False  # Fusion's default
        self.cancelButtonText = 'Cancel'
        self.isBackgroundTranslucent = True
        self.wasCancelled = False
        self.shows = []
        self.hidden = False
        self.maximumValue = None
        self.progressValue = None
        self.message = None

    def show(self, title, message, minimum, maximum, delay=0):
        self.shows.append((title, message, minimum, maximum, delay))
        self.message, self.maximumValue = message, maximum

    def hide(self):
        self.hidden = True


class Setup(unittest.TestCase):

    def test_the_cancel_button_is_switched_on(self):
        # It is hidden unless asked for.
        dialog = FakeDialog()
        DialogProgress(dialog)
        self.assertTrue(dialog.isCancelButtonShown)
        self.assertEqual(dialog.cancelButtonText, 'Stop after this Item')


class Updating(unittest.TestCase):

    def setUp(self):
        self.dialog = FakeDialog()
        self.progress = DialogProgress(self.dialog)

    def test_shown_once_with_no_delay(self):
        # A non-zero delay can leave the dialog visible for good.
        self.progress.update(1, None, 'Reading Gearbox')
        self.progress.update(2, None, 'Reading Gearbox / Parts')
        self.assertEqual(len(self.dialog.shows), 1)
        self.assertEqual(self.dialog.shows[0][4], 0)

    def test_walking_is_indeterminate_then_counts(self):
        self.progress.update(3, None, 'Reading Gearbox')
        self.assertEqual(self.dialog.maximumValue, 1)
        self.progress.update(0, 40, 'Starting')
        self.assertEqual(self.dialog.maximumValue, 40)
        self.progress.update(7, 40, 'Lid')
        self.assertEqual(self.dialog.progressValue, 7)
        self.assertEqual(self.dialog.message, '%v of %m -- Lid')

    def test_nothing_to_do_does_not_divide_by_zero(self):
        self.progress.update(0, 0, 'Starting')
        self.assertEqual(self.dialog.maximumValue, 1)

    def test_a_percent_in_a_name_is_not_a_placeholder(self):
        self.progress.update(1, 2, '50% scale')
        self.assertNotIn('50% ', self.dialog.message)
        self.assertIn('50％ scale', self.dialog.message)


class Cancelling(unittest.TestCase):

    def test_reads_was_cancelled_while_shown(self):
        dialog = FakeDialog()
        progress = DialogProgress(dialog)
        self.assertFalse(progress.cancelled())  # not shown yet
        progress.update(0, 3, 'Starting')
        dialog.wasCancelled = True
        self.assertTrue(progress.cancelled())

    def test_close_hides_once(self):
        dialog = FakeDialog()
        progress = DialogProgress(dialog)
        progress.update(0, 3, 'Starting')
        progress.close()
        progress.close()
        self.assertTrue(dialog.hidden)
        self.assertFalse(progress.cancelled())


class Harmless(unittest.TestCase):

    def test_leaves_ordinary_text_alone(self):
        self.assertEqual(harmless('Gearbox / Lid'), 'Gearbox / Lid')


if __name__ == '__main__':
    unittest.main()
