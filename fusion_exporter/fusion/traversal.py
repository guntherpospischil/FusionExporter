"""Walking Hubs, Fusion Projects and Fusion Folders (SPEC.md section 6.2).

Performance is the whole design consideration here. An Autodesk engineering manager
has stated that the Data API "is inherently slow in nature because it makes the REST
API call to Fusion DM system" on each access, and a staff-suggested fix -- hoisting
collection references and counts out of loop conditions -- halved one reported
walk's runtime. So: every property is read exactly once, counts are never
re-evaluated inside a loop, and collections are converted to arrays in a single call
where the API offers it.

Yields core.items.ItemRecord. Decides nothing.
"""

import time
from collections import namedtuple

from ..core.folders import FolderNode
from ..core.items import ItemRecord
from .responsiveness import yield_to_ui

#: Seconds to wait before each further attempt to read a folder's contents.
#: Observed 2026-12-06: about 20 s after an unattended start, with Fusion ready and
#: the Hub visible, reading the first folder's files failed with "InternalValidationError
#: : status.isOk() && files" -- the same projects had read cleanly interactively.
#: Fusion's data layer was evidently still loading, so a failed read is retried for
#: about two minutes before the folder counts as unreadable.
READ_RETRY_WAITS = (2, 5, 10, 20, 30, 60)

HubInfo = namedtuple('HubInfo', 'id name hub_type hub')


class FolderUnreadable(RuntimeError):
    """A Fusion Project or Fusion Folder whose contents could not be read, even
    after waiting. Names the folder, which Fusion's own error does not."""


def _pause(seconds):
    """Wait, keeping Fusion's event loop turning so its data can arrive."""
    deadline = time.monotonic() + seconds
    while True:
        yield_to_ui()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(1.0, remaining))


def _read(read, fusion_path, on_retry):
    """``read()``, retried after each of READ_RETRY_WAITS; FolderUnreadable if all fail."""
    waits = READ_RETRY_WAITS
    for attempt in range(len(waits) + 1):
        try:
            return read()
        except Exception as error:
            if attempt == len(waits):
                raise FolderUnreadable('could not read {} after {} attempts over {} s: {}'
                                       .format(' / '.join(fusion_path), attempt + 1,
                                               sum(waits), error)) from error
            if on_retry is not None:
                on_retry(fusion_path, error, waits[attempt])
            _pause(waits[attempt])
ProjectInfo = namedtuple('ProjectInfo', 'id name project')

#: The pure ItemRecord carries no Fusion objects, by design (PLAN.md section 2),
#: but the caller needs the DataFile to open the document. They travel together
#: and only ``record`` is ever passed across the seam.
WalkedItem = namedtuple('WalkedItem', 'record data_file')


def _as_list(collection):
    """One call if the collection offers asArray, otherwise one hoisted loop."""
    try:
        return list(collection.asArray())
    except Exception:
        count = collection.count  # hoisted deliberately: see module docstring
        return [collection.item(index) for index in range(count)]


def list_hubs(app):
    """Every Hub the signed-in user can reach.

    Whether an enterprise Hub appears here is unverified (SPEC.md section 14.3):
    the API's HubTypes has only personal and team members.
    """
    hubs = []
    for hub in _as_list(app.data.dataHubs):
        try:
            hub_type = hub.hubType
        except Exception:
            hub_type = None
        hubs.append(HubInfo(id=hub.id, name=hub.name, hub_type=hub_type, hub=hub))
    return hubs


def list_projects(hub_info):
    """The Fusion Projects in one Hub. Cheap compared with walking them."""
    return [
        ProjectInfo(id=project.id, name=project.name, project=project)
        for project in _as_list(hub_info.hub.dataProjects)
    ]


def find_project(app, project_name, hub_name=None):
    """Locate a Fusion Project by name, for the M1 skeleton's hardcoded scope."""
    for hub_info in list_hubs(app):
        if hub_name is not None and hub_info.name != hub_name:
            continue
        for project_info in list_projects(hub_info):
            if project_info.name == project_name:
                return hub_info, project_info
    return None, None


def _record_for(data_file, fusion_path, location_ids):
    """Build an ItemRecord, reading each cloud property exactly once.

    Reads defensively: id and name come first so that a later failure can still be
    reported against a identifiable Item rather than discarded.
    """
    item_id = data_file.id
    name = data_file.name

    def read(attribute, default):
        try:
            return getattr(data_file, attribute)
        except Exception:
            return default

    return ItemRecord(
        item_id=item_id,
        name=name,
        extension=read('fileExtension', '') or '',
        fusion_path=fusion_path,
        version_number=read('versionNumber', 0) or 0,
        has_child_references=bool(read('hasChildReferences', False)),
        has_parent_references=bool(read('hasParentReferences', False)),
        location_ids=location_ids,
    )


def walk(project_info, on_folder=None, on_retry=None):
    """Yield a WalkedItem for every Item in a Fusion Project, depth first.

    ``fusion_path`` on each record starts with the Fusion Project's name, then each
    containing Fusion Folder, and excludes the Item itself.

    Yields WalkedItem, pairing the pure record with the DataFile needed to open it.

    ``on_folder(node, fusion_path, location_ids)`` is called once per Fusion
    Project and Fusion Folder as it is entered, empty ones included. The FolderNodes it receives are
    what core.folders.DirectoryPlan needs to name the Mirror Folders, and the
    fusion_paths are how the caller can report folders that produced nothing
    (SPEC.md section 8.2) without walking the tree twice.

    A failed read of a folder's contents is retried (READ_RETRY_WAITS), calling
    ``on_retry(fusion_path, error, wait_seconds)`` before each wait; a folder that
    still cannot be read raises FolderUnreadable.
    """
    project_node = FolderNode(
        node_id=project_info.id, name=project_info.name, parent_id=None)
    project_path = (project_info.name,)
    root = _read(lambda: project_info.project.rootFolder, project_path, on_retry)
    stack = [(root, project_node, project_path, (project_info.id,))]

    while stack:
        folder, node, fusion_path, location_ids = stack.pop()
        if on_folder is not None:
            on_folder(node, fusion_path, location_ids)

        data_files = _read(lambda: _as_list(folder.dataFiles), fusion_path, on_retry)
        for data_file in data_files:
            yield WalkedItem(
                _record_for(data_file, fusion_path, location_ids), data_file)

        # Pushed after the files so the yield order reads top-down per folder.
        children = _read(lambda: _as_list(folder.dataFolders), fusion_path, on_retry)
        for child in reversed(children):
            child_id = child.id      # each read is a network call: once only
            child_name = child.name
            stack.append((
                child,
                FolderNode(node_id=child_id, name=child_name,
                           parent_id=location_ids[-1]),
                fusion_path + (child_name,),
                location_ids + (child_id,),
            ))
