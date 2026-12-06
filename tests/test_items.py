"""SPEC.md section 7.1, 3.6 -- classifying an Item without opening it."""

import unittest

from fusion_exporter.core.items import (
    EXPORTABLE_KINDS, ItemKind, ItemRecord, classify, normalise_extension,
    requires_document_open)


def record(**kwargs):
    defaults = dict(item_id='id-1', name='Thing', extension='f3d')
    defaults.update(kwargs)
    return ItemRecord(**defaults)


class NormaliseExtension(unittest.TestCase):

    def test_strips_dot_and_case(self):
        self.assertEqual(normalise_extension('.F3D'), 'f3d')
        self.assertEqual(normalise_extension('f3d'), 'f3d')
        self.assertEqual(normalise_extension('  .StEp '), 'step')

    def test_empty_stays_empty(self):
        self.assertEqual(normalise_extension(''), '')
        self.assertEqual(normalise_extension(None), '')


class Classification(unittest.TestCase):

    def test_plain_design(self):
        self.assertIs(classify(record(extension='f3d')), ItemKind.DESIGN)

    def test_design_with_children_is_linked(self):
        # The reference flag is readable before opening, which is what makes
        # SPEC section 7.3 free to implement.
        self.assertIs(
            classify(record(extension='f3d', has_child_references=True)),
            ItemKind.LINKED_DESIGN)

    def test_being_referenced_does_not_make_a_design_linked(self):
        # A Child Design is an ordinary Design in its own right (SPEC section 6.2).
        self.assertIs(
            classify(record(extension='f3d', has_parent_references=True)),
            ItemKind.DESIGN)

    def test_f3z_is_also_a_design_extension(self):
        self.assertIs(classify(record(extension='f3z')), ItemKind.DESIGN)

    def test_drawing(self):
        self.assertIs(classify(record(extension='f2d')), ItemKind.DRAWING)

    def test_electronics(self):
        for extension in ('fsch', 'fbrd', 'flbr', 'fprj'):
            self.assertIs(
                classify(record(extension=extension)), ItemKind.ELECTRONICS,
                extension)

    def test_untranslated_upload(self):
        for extension in ('step', 'sldprt', 'ipt', 'stl'):
            self.assertIs(
                classify(record(extension=extension)),
                ItemKind.UNTRANSLATED_UPLOAD, extension)

    def test_no_extension_is_unknown(self):
        self.assertIs(classify(record(extension='')), ItemKind.UNKNOWN)

    def test_case_and_dot_are_irrelevant(self):
        self.assertIs(classify(record(extension='.F3D')), ItemKind.DESIGN)


class DocumentOpenCost(unittest.TestCase):

    def test_only_designs_cost_an_open(self):
        for kind in ItemKind:
            self.assertEqual(
                requires_document_open(kind), kind in EXPORTABLE_KINDS, kind)

    def test_uploads_and_drawings_are_free(self):
        # SPEC section 3.2: an open is about five seconds, so classifying first
        # is what keeps a project of drawings cheap.
        self.assertFalse(requires_document_open(ItemKind.UNTRANSLATED_UPLOAD))
        self.assertFalse(requires_document_open(ItemKind.DRAWING))


class RecordValidation(unittest.TestCase):

    def test_item_id_is_required(self):
        with self.assertRaises(ValueError):
            ItemRecord(item_id='', name='x', extension='f3d')


class LocationIds(unittest.TestCase):

    def test_default_to_empty(self):
        self.assertEqual(record().location_ids, ())

    def test_carried_alongside_names(self):
        item = record(fusion_path=('Gearbox', 'Housing'),
                      location_ids=('p-1', 'f-7'))
        self.assertEqual(len(item.location_ids), len(item.fusion_path))


if __name__ == '__main__':
    unittest.main()
