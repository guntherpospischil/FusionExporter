"""A small fake of the Fusion API, enough to run the real runner end to end.

Not a simulation of Fusion's behaviour -- only of its *shape*: the objects and
properties the Fusion-side modules touch. Exports write real files whose bytes
name the Design and its version, so a test can tell a fresh export from a stale
one by reading the file.

Install with ``install()`` before importing fusion_exporter.fusion.runner, and
``uninstall()`` afterwards.
"""

import os
import sys
import types


class Collection:
    """A live view of a list: changes to the world show up on the next access."""

    def __init__(self, items):
        self._items = items

    @property
    def count(self):
        return len(self._items)

    def item(self, index):
        return self._items[index]

    def asArray(self):
        return list(self._items)


class Killed(BaseException):
    """Stands in for the process being killed mid-run: not an Exception, so
    nothing in the tool catches it, exactly like a real kill."""


class World:
    """One Hub with Fusion Projects, and counters of what the tool asked for."""

    def __init__(self):
        self.hub = Hub('hub-1', 'Personal')
        self.opens = 0
        self.exports = 0
        self.downloads = 0
        #: Set to N to kill the run when export number N begins.
        self.kill_at_export = None
        #: 'raise' or 'false': how Document.close fails, as SPEC.md 14.9 fears.
        self.close_fails = None

    def app(self):
        world = self
        return types.SimpleNamespace(
            data=types.SimpleNamespace(dataHubs=Collection([world.hub])),
            documents=Documents(world))


class Hub:
    def __init__(self, hub_id, name):
        self.id = hub_id
        self.name = name
        self.hubType = 0
        self.projects = []
        #: How many more reads list no projects, as observed shortly after start-up.
        self.unlisted_for = 0

    @property
    def dataProjects(self):
        if self.unlisted_for > 0:
            self.unlisted_for -= 1
            return Collection([])
        return Collection(self.projects)


class Unreadable:
    """A collection that cannot be read, as Fusion's DataFiles was observed to be
    shortly after an unattended start."""

    def _fail(self, *args):
        raise RuntimeError('2 : InternalValidationError : status.isOk() && files')

    count = property(_fail)
    item = asArray = _fail


class Folder:
    def __init__(self, folder_id, name):
        self.id = folder_id
        self.name = name
        self.files = []
        self.folders = []
        #: How many more reads of dataFiles fail; None for never, -1 for always.
        self.unreadable_for = None

    @property
    def dataFiles(self):
        if self.unreadable_for:
            if self.unreadable_for > 0:
                self.unreadable_for -= 1
            return Unreadable()
        return Collection(self.files)

    @property
    def dataFolders(self):
        return Collection(self.folders)


class Project:
    def __init__(self, project_id, name):
        self.id = project_id
        self.name = name
        self.rootFolder = Folder(project_id + '-root', '(root)')


class DataFile:
    """A Design (extension f3d) or an upload (any other extension)."""

    def __init__(self, item_id, name, extension='f3d', version=1, children=(),
                 solids=1, meshes=0, payload=b'uploaded bytes', hangs=False):
        self.id = item_id
        self.name = name
        self.fileExtension = extension
        self.versionNumber = version
        self.children = list(children)
        self.hasParentReferences = False
        self.solids = solids
        self.meshes = meshes
        self.payload = payload
        #: Exporting this one never returns: it stands in for the complex mesh
        #: or T-Spline case that hangs Fusion (SPEC.md 3.7). Raises Killed, so the
        #: run stops dead with no further heartbeat -- as a hung Fusion would.
        #: True hangs on any export; 'step' only on the STEP export, after the
        #: archive is written -- as observed of a real Design, 2026-12-06.
        self.hangs = hangs
        self.world = None

    @property
    def hasChildReferences(self):
        return bool(self.children)

    @property
    def childReferences(self):
        return Collection(self.children)

    def download(self, path, handler):
        if os.path.isdir(path):
            return False
        self.world.downloads += 1
        with open(path, 'wb') as handle:
            handle.write(self.payload + b' v%d' % self.versionNumber)
        return True


class Options:
    def __init__(self, path, kind):
        self.path = path
        self.kind = kind
        self.wantTempIds = None


class ExportManager:
    def __init__(self, world, data_file):
        self.world = world
        self.data_file = data_file

    def createFusionArchiveExportOptions(self, path):
        return Options(path, 'f3d')

    def createSTEPExportOptions(self, path):
        return Options(path, 'step')

    def execute(self, options):
        self.world.exports += 1
        hangs = self.data_file.hangs
        if self.world.kill_at_export == self.world.exports or hangs is True \
                or hangs == options.kind:
            raise Killed()
        with open(options.path, 'wb') as handle:
            handle.write('{}:{}:v{}'.format(
                options.kind, self.data_file.name,
                self.data_file.versionNumber).encode('utf-8'))
        return True


class Component:
    def __init__(self, solids, meshes):
        self.bRepBodies = Collection(
            [types.SimpleNamespace(isSolid=True) for _ in range(solids)])
        self.meshBodies = Collection([object() for _ in range(meshes)])
        self.tSplineBodies = Collection([])


class Design:
    designType = 1  # parametric

    def __init__(self, world, data_file):
        self.exportManager = ExportManager(world, data_file)
        self.allComponents = Collection(
            [Component(data_file.solids, data_file.meshes)])
        self.rootComponent = types.SimpleNamespace(allOccurrences=Collection([]))


class Document:
    def __init__(self, design, world=None):
        self.products = types.SimpleNamespace(itemByProductType=lambda _t: design)
        self.closed = False
        self.world = world

    def close(self, save_changes):
        assert save_changes is False, 'the tool must never save (SPEC.md 3.9)'
        failing = self.world.close_fails if self.world else None
        if failing == 'raise':
            raise RuntimeError('3 : document close is not allowed now')
        if failing == 'false':
            return False
        self.closed = True
        return True


class Documents:
    def __init__(self, world):
        self.world = world

    def open(self, data_file, visible):
        self.world.opens += 1
        return Document(Design(self.world, data_file), self.world)


def add(world, folder, *data_files):
    for data_file in data_files:
        data_file.world = world
        folder.files.append(data_file)
    return data_files


_MODULES = ('adsk', 'adsk.core', 'adsk.fusion')


def install():
    adsk = types.ModuleType('adsk')
    core = types.ModuleType('adsk.core')
    fusion = types.ModuleType('adsk.fusion')

    class FusionDesign:
        @staticmethod
        def cast(obj):
            return obj if isinstance(obj, Design) else None

    fusion.Design = FusionDesign
    fusion.DesignTypes = types.SimpleNamespace(
        ParametricDesignType=1, DirectDesignType=0)
    adsk.core = core
    adsk.fusion = fusion
    adsk.doEvents = lambda: None
    for name, module in zip(_MODULES, (adsk, core, fusion)):
        sys.modules[name] = module


def uninstall():
    for name in _MODULES:
        sys.modules.pop(name, None)
