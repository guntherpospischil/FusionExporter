"""Naming the Mirror Folders (SPEC.md section 8.5).

A Fusion Folder's directory name cannot be decided from its own name alone. Two
siblings whose names differ only by case, or that collide after sanitising, would
merge into one directory and mix their Designs with no record of it. So the names
are decided here, from the complete set of siblings, before anything is written.

Three rules, each for a reason:

* **Siblings are resolved by id, not by name.** Two Fusion Folders can be told apart
  only by their ids, so the traversal carries ids alongside names and the output
  is keyed on them.
* **Every sibling counts, including empty ones.** A folder that produces no files
  gets no directory (SPEC.md section 8.2), but it still takes part in resolution.
  Otherwise ``Housing`` would be undecorated today, and renamed to
  ``Housing [a7f3c1]`` the day its empty sibling ``housing`` gained a Design --
  moving an existing tree and orphaning its files.
* **The tool's own directory names are reserved.** Inside a Mirror Folder the
  Format Folders ``f3d``, ``step`` and ``original`` already exist; a Fusion Folder
  named ``step`` would otherwise share a directory with them. At the Export Target
  root, ``_fusion-exporter`` is reserved the same way.
"""

from dataclasses import dataclass
from typing import Dict, Optional

from . import naming
from .paths import METADATA_DIR, OutputFormat

#: Occupied inside every Mirror Folder (SPEC.md section 8.3).
FORMAT_FOLDER_NAMES = tuple(output_format.folder_name for output_format in OutputFormat)

#: Occupied at the Export Target root (SPEC.md section 9.1).
ROOT_RESERVED_NAMES = (METADATA_DIR,)


@dataclass(frozen=True)
class FolderNode:
    """One Fusion Project or Fusion Folder, as the traversal saw it.

    ``parent_id`` is None for a Fusion Project, which sits at the Export Target
    root. A Fusion Project's root folder is not a node of its own: its contents
    belong directly to the project, matching ``ItemRecord.fusion_path``.
    """

    node_id: str
    name: str
    parent_id: Optional[str] = None

    def __post_init__(self):
        if not self.node_id:
            raise ValueError('FolderNode requires a node_id')


class DirectoryPlan:
    """Every Mirror Folder's directory name, decided once from the whole tree."""

    def __init__(self, nodes, root_reserved=ROOT_RESERVED_NAMES,
                 child_reserved=FORMAT_FOLDER_NAMES):
        self._nodes = {}  # type: Dict[str, FolderNode]
        for node in nodes:
            if node.node_id in self._nodes:
                raise ValueError('duplicate node id: {!r}'.format(node.node_id))
            self._nodes[node.node_id] = node

        siblings = {}  # type: Dict[Optional[str], list]
        for node in self._nodes.values():
            if node.parent_id is not None and node.parent_id not in self._nodes:
                raise ValueError('node {!r} names an unknown parent {!r}'.format(
                    node.node_id, node.parent_id))
            siblings.setdefault(node.parent_id, []).append(node)

        self._names = {}  # type: Dict[str, str]
        for parent_id, members in siblings.items():
            reserved = root_reserved if parent_id is None else child_reserved
            self._names.update(naming.resolve_collisions(
                ((node.node_id, naming.sanitise(node.name)) for node in members),
                reserved=reserved))

    def name_of(self, node_id):
        """The directory name chosen for one Fusion Project or Fusion Folder."""
        try:
            return self._names[node_id]
        except KeyError:
            raise KeyError('no folder with id {!r} in this plan'.format(node_id))

    def segments_for(self, location_ids):
        """Directory names from the Export Target down to an Item's folder.

        ``location_ids`` is the chain of ids carried on ``ItemRecord.location_ids``:
        the Fusion Project's, then each Fusion Folder's. The chain is checked
        against the tree, since a mismatched chain would silently put files in
        the wrong place.
        """
        if not location_ids:
            raise ValueError('an Item must have at least its project in its location')

        previous = None
        for node_id in location_ids:
            node = self._nodes.get(node_id)
            if node is None:
                raise KeyError('no folder with id {!r} in this plan'.format(node_id))
            if node.parent_id != previous:
                raise ValueError(
                    'location chain is broken at {!r}: its parent is {!r}, '
                    'not {!r}'.format(node_id, node.parent_id, previous))
            previous = node_id

        return tuple(self._names[node_id] for node_id in location_ids)
