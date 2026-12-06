"""SPEC.md section 11.3 -- the Run Report."""

import json
import os
import re
import unittest
from datetime import datetime

from fusion_exporter.core import report
from fusion_exporter.core.items import ItemKind
from fusion_exporter.core.linknotes import ChildReference, LinkedArchive
from fusion_exporter.core.outcomes import (
    Failure, ItemResult, Outcome, SkipReason, Warning_, WrittenFile)
from fusion_exporter.core.paths import OutputLayout

TARGET = os.path.join('D:', os.sep, 'Export')
LAYOUT = OutputLayout(TARGET)
P = ('p',)


def at(*parts):
    return os.path.join(TARGET, *parts)


def item(item_id, name, kind, outcome, ids, path, files=(), **extra):
    return ItemResult(item_id=item_id, name=name, fusion_path=path, kind=kind,
                      outcome=outcome, location_ids=ids, files=tuple(files), **extra)


def written(*parts):
    return WrittenFile(at(*parts), 100)


# A small but awkward run.
#   Gearbox/                       (p)      Gearbox.f3d -- a Linked Design
#   Gearbox/Parts/                 (p,a)    Bolt exported; Cover failed
#   Gearbox/Drawings/              (p,d)    one drawing, nothing exported
#   Gearbox/Empty/                 (p,e)    nothing at all
#   Gearbox/Old/                   (p,o)    only an empty subfolder
#   Gearbox/Old/Older/             (p,o,oo) nothing
#   Gearbox/Same/                  (p,s1)   one exported design
#   Gearbox/Same/  (same name!)    (p,s2)   nothing
#   Gearbox/Meshes/                (p,m)    mesh-only design, archive only
ASSEMBLY = item('asm', 'Gearbox', ItemKind.LINKED_DESIGN.value,
                Outcome.EXPORTED_WITH_WARNING, P, ('Gearbox',),
                files=[written('Gearbox', 'f3d', 'Gearbox.f3d'),
                       written('Gearbox', 'step', 'Gearbox.step')],
                warnings=(Warning_.ARCHIVE_REFERENCES_ONLY,),
                detail='archive contains references only')
BOLT = item('bolt', 'Bolt', ItemKind.DESIGN.value, Outcome.EXPORTED,
            ('p', 'a'), ('Gearbox', 'Parts'),
            files=[written('Gearbox', 'Parts', 'f3d', 'Bolt.f3d'),
                   written('Gearbox', 'Parts', 'step', 'Bolt.step')])
COVER = item('cover', 'Cover', ItemKind.DESIGN.value, Outcome.FAILED,
             ('p', 'a'), ('Gearbox', 'Parts'),
             failure=Failure.NO_FILE_PRODUCED, detail='f3d: no usable file')
SHEET = item('sheet', 'Sheet 1', ItemKind.DRAWING.value, Outcome.SKIPPED,
             ('p', 'd'), ('Gearbox', 'Drawings'), skip_reason=SkipReason.DRAWING)
SAME = item('same', 'A|B *x* _y_ `z`', ItemKind.DESIGN.value, Outcome.EXPORTED,
            ('p', 's1'), ('Gearbox', 'Same'),
            files=[written('Gearbox', 'Same', 'f3d', 'A_B.f3d')])
MESH = item('mesh', 'Scan', ItemKind.DESIGN.value, Outcome.EXPORTED_WITH_WARNING,
            ('p', 'm'), ('Gearbox', 'Meshes'),
            files=[written('Gearbox', 'Meshes', 'f3d', 'Scan.f3d')],
            warnings=(Warning_.STEP_SKIPPED_MESH_ONLY,), detail='mesh-only')

RESULTS = (ASSEMBLY, BOLT, COVER, SHEET, SAME, MESH)

FOLDERS = tuple(report.FolderVisit(ids, path) for ids, path in [
    (('p',), ('Gearbox',)),
    (('p', 'a'), ('Gearbox', 'Parts')),
    (('p', 'd'), ('Gearbox', 'Drawings')),
    (('p', 'e'), ('Gearbox', 'Empty')),
    (('p', 'o'), ('Gearbox', 'Old')),
    (('p', 'o', 'oo'), ('Gearbox', 'Old', 'Older')),
    (('p', 's1'), ('Gearbox', 'Same')),
    (('p', 's2'), ('Gearbox', 'Same')),
    (('p', 'm'), ('Gearbox', 'Meshes')),
])

LINKED = (LinkedArchive(ASSEMBLY, (
    ChildReference('bolt', 'Bolt'),
    ChildReference('cover', 'Cover'),
    ChildReference('motor', 'Motor'),
)),)


def record(**overrides):
    values = dict(
        started_at=datetime(2026, 12, 5, 21, 0, 0),
        finished_at=datetime(2026, 12, 5, 21, 12, 34),
        hub_name='Personal', hub_id='hub-1',
        projects=(('Gearbox', 'p'),), layout=LAYOUT, results=RESULTS,
        linked=LINKED, walked_ids=frozenset(r.item_id for r in RESULTS),
        folders=FOLDERS, options={'visible': False, 'step_extension': '.step'},
        metrics={'seconds_per_design': 4.25, 'peak_memory_bytes': None})
    values.update(overrides)
    return report.RunRecord(**values)


def unescaped_pipes(row):
    return len(re.findall(r'(?<!\\)\|', row))


class EmptyFolders(unittest.TestCase):

    def setUp(self):
        self.found = {visit.location_ids: (kinds, subfolders) for visit, kinds, subfolders
                      in report.empty_folders(FOLDERS, RESULTS)}

    def test_a_drawings_only_folder_is_listed_with_what_it_holds(self):
        kinds, _ = self.found[('p', 'd')]
        self.assertEqual(report.describe_contents(kinds, False), '1 drawing')

    def test_an_empty_folder_says_so(self):
        kinds, subfolders = self.found[('p', 'e')]
        self.assertEqual(report.describe_contents(kinds, subfolders), 'empty')

    def test_a_folder_of_empty_subfolders_says_so(self):
        kinds, subfolders = self.found[('p', 'o')]
        self.assertIn('subfolders produced nothing',
                      report.describe_contents(kinds, subfolders))

    def test_folders_that_produced_something_are_not_listed(self):
        for ids in [('p',), ('p', 'a'), ('p', 's1'), ('p', 'm')]:
            self.assertNotIn(ids, self.found, ids)

    def test_a_folder_with_a_failure_but_a_sibling_success_is_not_listed(self):
        # Parts holds a failed Cover, but also Bolt: it produced something.
        self.assertNotIn(('p', 'a'), self.found)

    def test_same_named_folders_are_told_apart_by_id(self):
        self.assertIn(('p', 's2'), self.found)
        self.assertNotIn(('p', 's1'), self.found)

    def test_an_archive_alone_counts_as_a_trace(self):
        # The mesh-only Design wrote an archive and no STEP.
        self.assertNotIn(('p', 'm'), self.found)


class Markdown(unittest.TestCase):

    def setUp(self):
        self.text = report.render_markdown(record())

    def section(self, heading):
        start = self.text.index(heading)
        following = self.text.find('\n## ', start + 1)
        return self.text[start:following if following != -1 else None]

    def test_completed_runs_say_so_and_stopped_ones_say_why(self):
        self.assertIn('**Completed.**', self.text)
        stopped = report.render_markdown(record(stopped='consecutive_failures: 10'))
        self.assertIn('**Stopped early:** consecutive\\_failures: 10', stopped)

    def test_summary_counts_every_outcome(self):
        summary = self.section('## Summary')
        self.assertIn('| Exported | 2 |', summary)
        self.assertIn('| Exported With Warning | 2 |', summary)
        self.assertIn('| Failed | 1 |', summary)
        self.assertIn('| **Total** | **6** |', summary)

    def test_failures_are_listed_with_their_reason(self):
        failed = self.section('## Failed (1)')
        self.assertIn('Cover', failed)
        self.assertIn('no file produced', failed)

    def test_names_full_of_markdown_cannot_break_a_table(self):
        mapping = self.section('## Every Item and where it went')
        rows = [line for line in mapping.splitlines() if line.startswith('|')]
        header_pipes = unescaped_pipes(rows[0])
        for row in rows:
            self.assertEqual(unescaped_pipes(row), header_pipes, row)
        self.assertIn(r'A\|B \*x\* \_y\_ \`z\`', mapping)

    def test_paths_are_relative_and_keep_their_backslashes(self):
        bolt = os.path.join('Gearbox', 'Parts', 'f3d', 'Bolt.f3d')
        self.assertIn('`{}`'.format(bolt), self.text)
        self.assertNotIn(os.path.join(TARGET, 'Gearbox', 'Parts'), self.text)

    def test_the_reference_graph_says_where_each_reference_went(self):
        graph = self.section('## Reference Graph (1)')
        self.assertIn('`{}`'.format(os.path.join('Gearbox', 'Parts', 'f3d', 'Bolt.f3d')),
                      graph)
        self.assertIn('not exported: no file produced', graph)
        self.assertIn('not part of this export', graph)
        self.assertIn('READ-ME-links-only.txt', graph)

    def test_an_unwritten_note_is_called_out(self):
        text = report.render_markdown(record(note_problems={'asm': 'path too long'}))
        self.assertIn('**not written** — path too long', text)

    def test_folders_that_produced_nothing_are_listed(self):
        nothing = self.section('## Folders that produced nothing')
        self.assertIn('Gearbox / Drawings', nothing)
        self.assertIn('1 drawing', nothing)
        self.assertNotIn('Gearbox / Parts', nothing)

    def test_a_shared_folder_name_says_which_folder_is_meant(self):
        # Two sibling folders are named "Same"; only one produced nothing.
        nothing = self.section('## Folders that produced nothing')
        self.assertIn('Gearbox / Same (one of several folders with this name; '
                      'id ...s2)', nothing)

    def test_an_unshared_name_is_left_alone(self):
        nothing = self.section('## Folders that produced nothing')
        self.assertIn('| Gearbox / Empty |', nothing)

    def test_what_is_not_yet_reported_is_stated(self):
        # An absent section must not read as "there were none".
        missing = self.section('## Not yet in this report')
        self.assertIn('Supervisor', missing)
        self.assertNotIn('Orphans', missing)  # reported since M4

    def test_the_document_open_mode_is_stated(self):
        self.assertIn('invisible, as configured', self.text)

    def test_duration_is_computed(self):
        self.assertIn('took 0:12:34', self.text)


class Json(unittest.TestCase):

    def setUp(self):
        self.data = json.loads(report.render_json(record()))

    def test_carries_the_same_counts(self):
        self.assertEqual(self.data['counts']['by_outcome'],
                         {'exported': 2, 'exported_with_warning': 2,
                          'skipped': 1, 'failed': 1})
        self.assertEqual(self.data['counts']['total'], 6)
        self.assertTrue(self.data['completed'])

    def test_file_paths_are_relative(self):
        bolt = next(i for i in self.data['items'] if i['item_id'] == 'bolt')
        self.assertEqual(bolt['files'][0]['path'],
                         os.path.join('Gearbox', 'Parts', 'f3d', 'Bolt.f3d'))

    def test_items_carry_their_folder_ids(self):
        sheet = next(i for i in self.data['items'] if i['item_id'] == 'sheet')
        self.assertEqual(sheet['location_ids'], ['p', 'd'])

    def test_the_reference_graph_is_data_not_prose(self):
        children = {c['item_id']: c for c in self.data['reference_graph'][0]['children']}
        self.assertEqual(children['bolt']['status'], 'exported')
        self.assertEqual(children['cover']['status'], 'not_exported')
        self.assertEqual(children['cover']['reason'], 'no_file_produced')
        self.assertEqual(children['motor']['status'], 'outside_export')

    def test_unlistable_references_are_null_not_empty(self):
        data = report.to_data(record(linked=(LinkedArchive(ASSEMBLY, None),)))
        self.assertIsNone(data['reference_graph'][0]['children'])

    def test_empty_folders_are_listed_by_id(self):
        ids = [f['location_ids'] for f in self.data['empty_folders']]
        self.assertIn(['p', 's2'], ids)
        self.assertNotIn(['p', 's1'], ids)

    def test_what_is_not_yet_tracked_is_machine_readable(self):
        self.assertEqual(self.data['not_yet_tracked'], ['supervisor_events'])

    def test_rendering_is_deterministic(self):
        self.assertEqual(report.render_json(record()), report.render_json(record()))
        self.assertEqual(report.render_markdown(record()),
                         report.render_markdown(record()))


class Naming(unittest.TestCase):

    def test_basename_is_sortable_and_legal_on_windows(self):
        name = report.report_basename(datetime(2026, 12, 5, 9, 3, 7))
        self.assertEqual(name, 'run-20261205-090307')
        self.assertNotIn(':', name)

    def test_an_existing_pair_is_never_overwritten(self):
        taken = {os.path.join('meta', 'run-20261205-090307.md'),
                 os.path.join('meta', 'run-20261205-090307_02.json')}
        md, js = report.report_paths('meta', datetime(2026, 12, 5, 9, 3, 7),
                                     exists=taken.__contains__)
        self.assertEqual(md, os.path.join('meta', 'run-20261205-090307_03.md'))
        self.assertEqual(js, os.path.join('meta', 'run-20261205-090307_03.json'))

    def test_same_second_reports_still_sort_in_the_order_written(self):
        # Found by the end-to-end tests: a '-2' suffix sorted before the plain
        # name, putting the second report first.
        when = datetime(2026, 12, 5, 9, 3, 7)
        written = []
        for _ in range(3):
            md, _js = report.report_paths('meta', when, exists=set(written).__contains__)
            written.append(md)
        self.assertEqual(sorted(written), written)


class Escaping(unittest.TestCase):

    def test_ordinary_punctuation_stays_readable_in_the_raw_file(self):
        # The report must read well in Notepad, not only once rendered.
        self.assertEqual(report._text('Gearbox / Drawings, v2.1 (final)'),
                         'Gearbox / Drawings, v2.1 (final)')

    def test_inline_syntax_is_escaped(self):
        escaped = report._text('*a* _b_ [c] <d> e|f ~g~ &h')
        for ch in '*_[]<>|~&':
            self.assertIn(chr(92) + ch, escaped, ch)

    def test_enum_values_read_as_words(self):
        self.assertEqual(report._human('no_file_produced'), 'no file produced')

    def test_code_spans_survive_backticks(self):
        self.assertEqual(report._code('a`b'), '``a`b``')
        self.assertEqual(report._code('`edge'), '`` `edge ``')

    def test_code_spans_escape_pipes_for_tables(self):
        self.assertEqual(report._code('a|b'), r'`a\|b`')

    def test_newlines_never_enter_a_cell(self):
        self.assertNotIn('\n', report._text('line one\nline two'))


if __name__ == '__main__':
    unittest.main()
