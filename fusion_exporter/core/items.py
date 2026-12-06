"""Classifying an Item without opening it (SPEC.md section 7.1).

The Fusion side yields plain ItemRecord values; every decision about what an Item
is, and whether it can be exported, is made here.
"""

import enum
from dataclasses import dataclass, field
from typing import Tuple


class ItemKind(enum.Enum):
    """What an Item turned out to be (SPEC.md section 3.6)."""

    DESIGN = 'design'
    LINKED_DESIGN = 'linked_design'
    DRAWING = 'drawing'
    ELECTRONICS = 'electronics'
    UNTRANSLATED_UPLOAD = 'untranslated_upload'
    UNKNOWN = 'unknown'


#: Extensions a Fusion Design is stored under. f3z appears in the wild for
#: designs with external references (SPEC.md section 3.6).
DESIGN_EXTENSIONS = frozenset({'f3d', 'f3z'})

DRAWING_EXTENSIONS = frozenset({'f2d'})

#: Schematic, board, library and electronics design (SPEC.md section 3.6).
ELECTRONICS_EXTENSIONS = frozenset({'fsch', 'fbrd', 'flbr', 'fprj'})


@dataclass(frozen=True)
class ItemRecord:
    """A plain description of one Item, as the traversal yields it.

    Deliberately free of Fusion objects so that classification, naming and path
    construction can be tested without Fusion.

    fusion_path is the chain of names from the Fusion Project down to the Fusion
    Folder holding the Item, project name first, excluding the Item itself. It is
    for people: reports and log lines.

    location_ids is the same chain as ids. It is what the output tree is keyed on,
    because two Fusion Folders can share a name but never an id
    (see core.folders.DirectoryPlan).
    """

    item_id: str
    name: str
    extension: str
    fusion_path: Tuple[str, ...] = field(default_factory=tuple)
    version_number: int = 0
    has_child_references: bool = False
    has_parent_references: bool = False
    location_ids: Tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self):
        if not self.item_id:
            raise ValueError('ItemRecord requires an item_id')


def normalise_extension(extension):
    """Lower-case, strip a leading dot. ``'.F3D'`` and ``'f3d'`` both give ``'f3d'``."""
    if not extension:
        return ''
    return extension.strip().lstrip('.').lower()


def classify(record):
    """Return the ItemKind of ``record``.

    A Design that references other Designs is a LINKED_DESIGN, because its Fusion
    Archive will contain references rather than geometry (SPEC.md section 3.4) and
    it therefore needs the special handling in SPEC.md section 7.3. The distinction
    is made from the reference flag, which is available before opening the document.
    """
    extension = normalise_extension(record.extension)

    if extension in DESIGN_EXTENSIONS:
        if record.has_child_references:
            return ItemKind.LINKED_DESIGN
        return ItemKind.DESIGN
    if extension in DRAWING_EXTENSIONS:
        return ItemKind.DRAWING
    if extension in ELECTRONICS_EXTENSIONS:
        return ItemKind.ELECTRONICS
    if extension:
        return ItemKind.UNTRANSLATED_UPLOAD
    return ItemKind.UNKNOWN


#: Kinds that are opened and exported (SPEC.md section 7.2, 7.3).
EXPORTABLE_KINDS = frozenset({ItemKind.DESIGN, ItemKind.LINKED_DESIGN})

#: Kinds copied byte-for-byte without opening a document (SPEC.md section 7.4).
PASSTHROUGH_KINDS = frozenset({ItemKind.UNTRANSLATED_UPLOAD})

#: Kinds recorded as Skipped (SPEC.md section 7.5).
SKIPPED_KINDS = frozenset({ItemKind.DRAWING, ItemKind.ELECTRONICS, ItemKind.UNKNOWN})


def requires_document_open(kind):
    """Whether handling this kind costs a document open, i.e. about 5 seconds.

    See SPEC.md section 3.2. Only exportable Designs do; passthrough and skipped
    Items are nearly free, which is why classification happens before opening.
    """
    return kind in EXPORTABLE_KINDS
