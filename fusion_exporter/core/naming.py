"""Turning Fusion names into Windows filenames (SPEC.md section 8.5).

Two separate jobs:

* ``sanitise`` makes one name legal on Windows.
* ``resolve_collisions`` settles what happens when two sanitised names collide
  inside one output folder.

The collision rule is deliberately order-independent: every member of a clash is
decorated, with a discriminator derived from its own Fusion item id. A numeric
"(2)" suffix was rejected because which Design received it would depend on the
order the traversal happened to visit them, so a re-run could silently swap two
parts.
"""

import hashlib
from typing import Dict, Iterable, Sequence, Tuple

#: Characters Windows forbids in a path component.
FORBIDDEN_CHARACTERS = frozenset('\\/:*?"<>|')

#: Windows reserves these names whatever the extension: CON.txt is reserved too.
RESERVED_NAMES = frozenset(
    ['CON', 'PRN', 'AUX', 'NUL']
    + ['COM{}'.format(n) for n in range(1, 10)]
    + ['LPT{}'.format(n) for n in range(1, 10)]
)

REPLACEMENT = '_'

DEFAULT_DISCRIMINATOR_LENGTH = 6

#: Guard against an unbounded widening loop; far beyond any realistic collision.
MAX_DISCRIMINATOR_LENGTH = 32


def sanitise(name):
    """Return ``name`` as a legal Windows path component.

    Forbidden characters and control characters become underscores; trailing dots
    and spaces are removed, since Windows strips them silently; a reserved device
    name gains an underscore after its stem, so ``CON`` becomes ``CON_`` and
    ``CON.part`` becomes ``CON_.part``; a name that sanitises away to nothing
    becomes a single underscore rather than an empty path component.

    Truncation is never applied. A truncated name is a file that cannot be traced
    back to a part, so over-long paths are failed individually instead
    (see ``paths.OutputLayout.is_too_long``).
    """
    if name is None:
        raise ValueError('sanitise() requires a name')

    characters = []
    for character in name:
        if character in FORBIDDEN_CHARACTERS or ord(character) < 32:
            characters.append(REPLACEMENT)
        else:
            characters.append(character)
    cleaned = ''.join(characters).rstrip(' .')

    if not cleaned:
        return REPLACEMENT

    stem, dot, rest = cleaned.partition('.')
    if stem.upper() in RESERVED_NAMES:
        cleaned = stem + REPLACEMENT + dot + rest

    return cleaned


def fold(name):
    """Case-fold a name the way the filesystem effectively does.

    Fusion treats ``Lid`` and ``lid`` as different Designs; Windows does not, so
    collision detection has to work on the folded form.
    """
    return name.casefold()


def discriminator(item_id, length=DEFAULT_DISCRIMINATOR_LENGTH):
    """A short, stable, order-independent tag derived from a Fusion item id."""
    digest = hashlib.sha256(item_id.encode('utf-8')).hexdigest()
    return digest[:length]


def decorate(name, tag):
    """Apply a discriminator to a name: ``A_B`` plus ``a7f3c1`` gives ``A_B [a7f3c1]``.

    Square brackets and spaces are legal on Windows, so decoration cannot make a
    sanitised name illegal again.
    """
    return '{} [{}]'.format(name, tag)


def resolve_collisions(entries, discriminator_length=DEFAULT_DISCRIMINATOR_LENGTH,
                       reserved=()):
    """Decide the final name for each entry sharing one namespace.

    ``entries`` is an iterable of ``(entry_id, sanitised_name)``: Designs in one
    Format Folder, or sibling Fusion Folders under one parent. Returns a mapping
    of entry id to final name.

    Names that do not collide are returned untouched. When two or more collide
    (after case folding), *every* member of that group is decorated, so the result
    does not depend on iteration order.

    ``reserved`` names are already occupied and can never be renamed -- a Fusion
    Folder called ``step`` would otherwise share a directory with the STEP Format
    Folder beside it. An entry colliding with a reserved name is decorated even
    when it is alone.

    A decorated name must also stay clear of every name that was *not* decorated:
    a Fusion Folder literally named ``Lid [a7f3c1]`` is possible, if unlikely. If a
    discriminator would collide with anything already taken, it widens for that
    group only.
    """
    pairs = list(entries)  # type: Sequence[Tuple[str, str]]

    seen_ids = set()
    for entry_id, _name in pairs:
        if entry_id in seen_ids:
            raise ValueError(
                'duplicate id in one namespace: {!r}'.format(entry_id))
        seen_ids.add(entry_id)

    reserved_folds = {fold(name) for name in reserved}

    groups = {}  # type: Dict[str, list]
    for entry_id, name in pairs:
        groups.setdefault(fold(name), []).append((entry_id, name))

    resolved = {}  # type: Dict[str, str]
    taken = set(reserved_folds)
    clashing = []

    # Every name that survives undecorated is settled first, so a decorated name
    # can be checked against all of them.
    for key, members in groups.items():
        if len(members) == 1 and key not in reserved_folds:
            entry_id, name = members[0]
            resolved[entry_id] = name
            taken.add(key)
        else:
            clashing.append((key, members))

    # Sorted so that the evolving ``taken`` set, and therefore any widening, does
    # not depend on the order the entries arrived in.
    for _key, members in sorted(clashing, key=lambda pair: pair[0]):
        length = discriminator_length
        while True:
            candidate = {
                entry_id: decorate(name, discriminator(entry_id, length))
                for entry_id, name in members
            }
            folded = {fold(value) for value in candidate.values()}
            clear = len(folded) == len(members) and not (folded & taken)
            if clear or length >= MAX_DISCRIMINATOR_LENGTH:
                break
            length += 2
        resolved.update(candidate)
        taken.update(folded)

    return resolved


def original_stem(name, extension):
    """The filename stem for an Untranslated Upload copied as-is (SPEC.md 7.4).

    Whether an upload's name already carries its extension is not something to
    rely on, so a trailing ``.<extension>`` is removed if present -- otherwise
    ``bracket.step`` would be written as ``bracket.step.step``. Sanitised before
    and after, since removing the extension can expose a trailing dot.
    """
    stem = sanitise(name)
    suffix = '.' + (extension or '').strip().lstrip('.')
    if len(suffix) > 1 and fold(stem).endswith(fold(suffix)):
        stem = stem[:-len(suffix)]
    return sanitise(stem)


def resolve_original_stems(entries, discriminator_length=DEFAULT_DISCRIMINATOR_LENGTH):
    """Final stems for the Untranslated Uploads in one ``original`` folder.

    ``entries`` is an iterable of ``(item_id, name, extension)``. Unlike exports,
    originals keep their own extensions, so two uploads collide only when stem
    *and* extension both match: ``bracket.step`` and ``bracket.igs`` coexist,
    ``bracket.step`` and ``Bracket.STEP`` do not.
    """
    by_extension = {}  # type: Dict[str, list]
    for item_id, name, extension in entries:
        key = fold(sanitise((extension or '').strip().lstrip('.')))
        by_extension.setdefault(key, []).append(
            (item_id, original_stem(name, extension)))

    resolved = {}  # type: Dict[str, str]
    for members in by_extension.values():
        resolved.update(resolve_collisions(
            members, discriminator_length=discriminator_length))
    return resolved
