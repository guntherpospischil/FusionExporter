"""SPEC.md section 8.5 -- filenames and collisions."""

import unittest

from fusion_exporter.core.naming import (
    RESERVED_NAMES, decorate, discriminator, fold, original_stem,
    resolve_collisions, resolve_original_stems, sanitise)


class Sanitise(unittest.TestCase):

    def test_forbidden_characters_become_underscores(self):
        self.assertEqual(sanitise('a\\b/c:d*e?f"g<h>i|j'),
                         'a_b_c_d_e_f_g_h_i_j')

    def test_control_characters_become_underscores(self):
        self.assertEqual(sanitise('tab\there'), 'tab_here')
        self.assertEqual(sanitise('nl\nhere'), 'nl_here')

    def test_trailing_dots_and_spaces_are_removed(self):
        # Windows strips these silently, so a name relying on them would not
        # round-trip.
        self.assertEqual(sanitise('Bracket.'), 'Bracket')
        self.assertEqual(sanitise('Bracket '), 'Bracket')
        self.assertEqual(sanitise('Bracket . . '), 'Bracket')

    def test_interior_dots_are_kept(self):
        self.assertEqual(sanitise('rev.2.bracket'), 'rev.2.bracket')

    def test_reserved_names_gain_a_suffix_after_the_stem(self):
        self.assertEqual(sanitise('CON'), 'CON_')
        self.assertEqual(sanitise('nul'), 'nul_')
        self.assertEqual(sanitise('COM4'), 'COM4_')

    def test_reserved_names_are_reserved_with_an_extension_too(self):
        # CON.txt is reserved on Windows; the suffix goes on the stem so the
        # extension survives.
        self.assertEqual(sanitise('CON.part'), 'CON_.part')

    def test_every_reserved_name_is_handled(self):
        for name in RESERVED_NAMES:
            self.assertEqual(sanitise(name), name + '_', name)

    def test_a_name_that_sanitises_to_nothing_becomes_an_underscore(self):
        self.assertEqual(sanitise('...'), '_')
        self.assertEqual(sanitise('   '), '_')

    def test_a_name_of_only_forbidden_characters_survives(self):
        self.assertEqual(sanitise('///'), '___')

    def test_unicode_is_left_alone(self):
        self.assertEqual(sanitise('Gehäuse-Ø20'), 'Gehäuse-Ø20')

    def test_none_is_rejected(self):
        with self.assertRaises(ValueError):
            sanitise(None)


class Discriminator(unittest.TestCase):

    def test_is_stable_for_the_same_id(self):
        self.assertEqual(discriminator('urn:adsk:abc'), discriminator('urn:adsk:abc'))

    def test_differs_between_ids(self):
        self.assertNotEqual(discriminator('urn:a'), discriminator('urn:b'))

    def test_length_is_honoured(self):
        self.assertEqual(len(discriminator('urn:a', 6)), 6)
        self.assertEqual(len(discriminator('urn:a', 12)), 12)

    def test_decoration_is_legal_on_windows(self):
        decorated = decorate('A_B', discriminator('urn:a'))
        self.assertEqual(sanitise(decorated), decorated)


class Collisions(unittest.TestCase):

    def test_distinct_names_are_untouched(self):
        resolved = resolve_collisions([('a', 'Lid'), ('b', 'Frame')])
        self.assertEqual(resolved, {'a': 'Lid', 'b': 'Frame'})

    def test_names_colliding_after_sanitising_are_both_decorated(self):
        # 'A/B' and 'A:B' both sanitise to 'A_B'.
        resolved = resolve_collisions([('a', sanitise('A/B')), ('b', sanitise('A:B'))])
        self.assertNotEqual(resolved['a'], resolved['b'])
        self.assertTrue(resolved['a'].startswith('A_B ['))
        self.assertTrue(resolved['b'].startswith('A_B ['))

    def test_case_only_differences_collide(self):
        # Fusion distinguishes these; Windows does not.
        resolved = resolve_collisions([('a', 'Lid'), ('b', 'lid')])
        self.assertNotEqual(fold(resolved['a']), fold(resolved['b']))
        self.assertIn('[', resolved['a'])
        self.assertIn('[', resolved['b'])

    def test_resolution_is_independent_of_order(self):
        # The whole reason for an id-derived discriminator rather than "(2)":
        # a re-run must not swap two parts' filenames.
        entries = [('a', 'Lid'), ('b', 'lid'), ('c', 'Frame')]
        forwards = resolve_collisions(entries)
        backwards = resolve_collisions(list(reversed(entries)))
        self.assertEqual(forwards, backwards)

    def test_three_way_collision(self):
        resolved = resolve_collisions(
            [('a', 'Lid'), ('b', 'lid'), ('c', 'LID')])
        self.assertEqual(len({fold(v) for v in resolved.values()}), 3)

    def test_non_colliding_member_of_a_busy_folder_stays_plain(self):
        resolved = resolve_collisions(
            [('a', 'Lid'), ('b', 'lid'), ('c', 'Frame')])
        self.assertEqual(resolved['c'], 'Frame')

    def test_duplicate_item_ids_are_rejected(self):
        with self.assertRaises(ValueError):
            resolve_collisions([('a', 'Lid'), ('a', 'Frame')])

    def test_empty_input(self):
        self.assertEqual(resolve_collisions([]), {})

    def test_discriminator_widens_if_it_would_itself_collide(self):
        # Force a clash by asking for a one-character discriminator over enough
        # members that two must share a first hex digit.
        entries = [('id-{}'.format(n), 'Lid') for n in range(20)]
        resolved = resolve_collisions(entries, discriminator_length=1)
        self.assertEqual(len({fold(v) for v in resolved.values()}), len(entries))


class ReservedAndCrossGroup(unittest.TestCase):

    def test_an_entry_colliding_with_a_reserved_name_is_decorated_alone(self):
        resolved = resolve_collisions([('a', 'step')], reserved=('step',))
        self.assertTrue(resolved['a'].startswith('step ['))

    def test_reserved_names_match_case_insensitively(self):
        resolved = resolve_collisions([('a', 'STEP')], reserved=('step',))
        self.assertTrue(resolved['a'].startswith('STEP ['))

    def test_entries_clear_of_reserved_names_are_untouched(self):
        resolved = resolve_collisions([('a', 'Lid')], reserved=('step', 'f3d'))
        self.assertEqual(resolved['a'], 'Lid')

    def test_decoration_never_lands_on_an_existing_name(self):
        # A sibling literally named with the discriminator the clash would get:
        # unlikely, but possible, and it must not produce a duplicate.
        taken = decorate('Lid', discriminator('a'))
        entries = [('a', 'Lid'), ('b', 'lid'), ('c', taken)]
        resolved = resolve_collisions(entries)
        self.assertEqual(resolved['c'], taken)
        self.assertEqual(len({fold(v) for v in resolved.values()}), 3)

    def test_cross_group_widening_is_independent_of_order(self):
        taken = decorate('Lid', discriminator('a'))
        entries = [('a', 'Lid'), ('b', 'lid'), ('c', taken)]
        self.assertEqual(resolve_collisions(entries),
                         resolve_collisions(list(reversed(entries))))


class Idempotence(unittest.TestCase):
    """OutputLayout sanitises segments the DirectoryPlan already resolved. That
    is only safe because sanitising its own output changes nothing."""

    NAMES = ('Lid', 'A/B', 'CON', 'con.part', 'trailing. ', '...', 'Gehäuse',
             'tab\there', '///', 'NUL [a1b2c3]')

    def test_sanitising_twice_equals_sanitising_once(self):
        for name in self.NAMES:
            once = sanitise(name)
            self.assertEqual(sanitise(once), once, repr(name))

    def test_decorated_names_survive_sanitising(self):
        for name in self.NAMES:
            decorated = decorate(sanitise(name), discriminator(name))
            self.assertEqual(sanitise(decorated), decorated, repr(name))


class OriginalStems(unittest.TestCase):
    """SPEC.md section 7.4 -- names for uploads copied as-is."""

    def test_a_name_without_its_extension_is_kept(self):
        self.assertEqual(original_stem('bracket', 'step'), 'bracket')

    def test_a_name_carrying_its_extension_is_not_doubled(self):
        self.assertEqual(original_stem('bracket.step', 'step'), 'bracket')
        self.assertEqual(original_stem('Bracket.STEP', 'step'), 'Bracket')
        self.assertEqual(original_stem('bracket.step', '.step'), 'bracket')

    def test_other_dots_are_left_alone(self):
        self.assertEqual(original_stem('rev.2.bracket', 'step'), 'rev.2.bracket')
        self.assertEqual(original_stem('bracket.igs', 'step'), 'bracket.igs')

    def test_removing_the_extension_cannot_leave_a_trailing_dot(self):
        self.assertEqual(original_stem('a..step', 'step'), 'a')

    def test_a_name_that_is_only_its_extension(self):
        self.assertEqual(original_stem('.step', 'step'), '_')

    def test_forbidden_characters_are_sanitised(self):
        self.assertEqual(original_stem('A/B.step', 'step'), 'A_B')

    def test_same_stem_different_extensions_coexist(self):
        resolved = resolve_original_stems(
            [('a', 'bracket', 'step'), ('b', 'bracket', 'igs')])
        self.assertEqual(resolved, {'a': 'bracket', 'b': 'bracket'})

    def test_same_stem_same_extension_collide(self):
        resolved = resolve_original_stems(
            [('a', 'bracket', 'step'), ('b', 'Bracket', 'STEP')])
        self.assertNotEqual(fold(resolved['a']), fold(resolved['b']))
        self.assertIn('[', resolved['a'])

    def test_a_carried_extension_still_collides_with_a_bare_name(self):
        # 'bracket.step' and 'bracket' are the same file once written as .step.
        resolved = resolve_original_stems(
            [('a', 'bracket.step', 'step'), ('b', 'bracket', 'step')])
        self.assertNotEqual(fold(resolved['a']), fold(resolved['b']))


if __name__ == '__main__':
    unittest.main()
