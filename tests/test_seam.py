"""PLAN.md section 2 -- the seam, enforced mechanically.

There is no headless Fusion (SPEC.md section 3.3), so anything that imports adsk
cannot be tested in CI or in a fast loop. This test fails the moment the pure side
starts reaching for the Fusion API, which is the one architectural rule in this
project that silently stops paying off if it is merely agreed to.
"""

import ast
import os
import re
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_DIR = os.path.join(REPO_ROOT, 'fusion_exporter', 'core')
FUSION_DIR = os.path.join(REPO_ROOT, 'fusion_exporter', 'fusion')
SCRIPT_DIRS = ('spikes', 'M1_walking_skeleton', 'FusionExporterAddIn')

ADSK_IMPORT = re.compile(r'^\s*(?:import\s+adsk|from\s+adsk)', re.MULTILINE)


class PureSideStaysPure(unittest.TestCase):

    def test_core_modules_exist(self):
        self.assertTrue(os.path.isdir(CORE_DIR), CORE_DIR)
        self.assertTrue(self._modules(), 'no modules found in core')

    def test_the_supervisor_never_imports_adsk(self):
        # It runs as an ordinary program outside Fusion. It may import core, but
        # never fusion_exporter.fusion, which reaches adsk through the runner.
        supervisor_dir = os.path.join(REPO_ROOT, 'fusion_exporter', 'supervisor')
        offenders = []
        for name in os.listdir(supervisor_dir):
            if not name.endswith('.py'):
                continue
            with open(os.path.join(supervisor_dir, name), encoding='utf-8') as handle:
                source = handle.read()
            if ADSK_IMPORT.search(source) or re.search(
                    r'^\s*from\s+\.\.fusion\b|fusion_exporter\.fusion\b', source,
                    re.MULTILINE):
                offenders.append(name)
        self.assertEqual(offenders, [])

    def test_the_tuning_command_never_imports_adsk(self):
        # Like the supervisor, it runs outside Fusion on ordinary Python.
        path = os.path.join(REPO_ROOT, 'fusion_exporter', 'tune.py')
        with open(path, encoding='utf-8') as handle:
            source = handle.read()
        self.assertIsNone(ADSK_IMPORT.search(source))
        self.assertIsNone(re.search(r'^\s*from\s+\.fusion\b|fusion_exporter\.fusion\b',
                                    source, re.MULTILINE))

    def test_no_module_imports_adsk(self):
        offenders = []
        for path in self._modules():
            with open(path, 'r', encoding='utf-8') as handle:
                if ADSK_IMPORT.search(handle.read()):
                    offenders.append(os.path.basename(path))
        self.assertEqual(
            offenders, [],
            'the pure side must not import adsk; move the Fusion call behind the '
            'seam and keep the decision here (PLAN.md section 2)')

    @staticmethod
    def _modules():
        return sorted(
            os.path.join(CORE_DIR, name)
            for name in os.listdir(CORE_DIR)
            if name.endswith('.py')
        )


class FusionSideAtLeastParses(unittest.TestCase):
    """The Fusion side cannot be imported here -- adsk does not exist outside
    Fusion -- so a syntax error in it would otherwise only surface when someone
    ran it in Fusion. Parsing is the most that can be checked for free, and it
    catches the most annoying class of mistake."""

    def test_every_module_compiles_with_warnings_as_errors(self):
        # An invalid escape sequence compiles today with a SyntaxWarning and will
        # be a SyntaxError on a later Python -- which would stop the whole package
        # importing inside Fusion. Promote warnings so it fails here first.
        import warnings
        paths = self._python_files(CORE_DIR) + self._python_files(FUSION_DIR)
        for path in paths:
            with open(path, 'r', encoding='utf-8') as handle:
                source = handle.read()
            with warnings.catch_warnings():
                warnings.simplefilter('error')
                try:
                    compile(source, path, 'exec')
                except (SyntaxError, SyntaxWarning, DeprecationWarning) as error:
                    self.fail('{}: {}'.format(path, error))

    def test_fusion_modules_parse(self):
        self._assert_parses(self._python_files(FUSION_DIR))

    def test_scripts_parse(self):
        files = []
        for directory in SCRIPT_DIRS:
            root = os.path.join(REPO_ROOT, directory)
            if not os.path.isdir(root):
                continue
            for base, _dirs, names in os.walk(root):
                files.extend(os.path.join(base, n) for n in names
                             if n.endswith('.py'))
        self.assertTrue(files, 'no scripts found')
        self._assert_parses(files)

    def test_the_fusion_side_is_where_adsk_lives(self):
        # The counterpart to the rule above: if nothing on the Fusion side
        # imports adsk, the seam has been drawn in the wrong place.
        sources = []
        for path in self._python_files(FUSION_DIR):
            with open(path, 'r', encoding='utf-8') as handle:
                sources.append(handle.read())
        self.assertTrue(any(ADSK_IMPORT.search(s) for s in sources))

    def _assert_parses(self, paths):
        for path in paths:
            with open(path, 'r', encoding='utf-8') as handle:
                source = handle.read()
            try:
                ast.parse(source, filename=path)
            except SyntaxError as error:
                self.fail('{}: {}'.format(path, error))

    @staticmethod
    def _python_files(directory):
        return sorted(os.path.join(directory, name)
                      for name in os.listdir(directory)
                      if name.endswith('.py'))


if __name__ == '__main__':
    unittest.main()
