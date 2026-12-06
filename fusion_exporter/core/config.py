"""The configuration file: the single definition of an Export Run (SPEC.md 5).

The dialog is an editor for this file; the supervisor and auto-resume read the
same file and need no UI. One representation, two front doors.

It lives in the user profile -- %APPDATA%\\FusionExporter\\config.json -- not in the
Export Target, so that losing or moving an archive never loses settings, and not
beside the add-in's code, which may be a source checkout where a file of local
paths would end up under version control.

Unknown keys are refused rather than ignored: ``"full_reexprot": true`` silently
doing nothing is exactly the kind of mistake a hand-edited file invites.

``full_reexport`` is a one-off request, not a standing setting. Left true, every
supervised restart would start the whole export over and the run would never
finish. The runner records the request in the manifest, and the caller clears it
here once it is on record (``consume_full_reexport``).
"""

import dataclasses
import json
import os
from dataclasses import dataclass, field
from typing import Tuple

from . import files
from .paths import ACCEPTED_EXTENSIONS, OutputFormat

SCHEMA_VERSION = 1

CONFIG_DIRNAME = 'FusionExporter'
CONFIG_FILENAME = 'config.json'


class ConfigError(Exception):
    """The configuration cannot define a run. Carries every problem at once, so a
    person fixing a file is not sent back one complaint at a time."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__('; '.join(self.problems))


@dataclass(frozen=True)
class ProjectRef:
    """A Fusion Project by id, which is authoritative, and by name, which is for
    people reading the file and may be out of date."""

    id: str
    name: str = ''


@dataclass(frozen=True)
class RunConfig:
    export_target: str = ''
    hub_id: str = ''
    hub_name: str = ''
    projects: Tuple[ProjectRef, ...] = field(default_factory=tuple)
    step_extension: str = '.step'
    step_want_temp_ids: bool = False
    force_visibility: bool = False
    full_reexport: bool = False
    #: Escape hatch for SPEC.md 13: invisible opens are measured safe, but if a
    #: Fusion version breaks them this turns them off without a code change.
    open_visibly: bool = False
    #: Measured on a real Hub, 2026-12-06 (SPEC.md 5.1).
    chunk_size: int = 200
    stall_timeout_minutes: float = 12.0
    systemic_failure_threshold: int = 10
    show_progress_dialog: bool = True

    def problems(self):
        """Everything that stops this configuration defining a run."""
        found = []
        if not self.export_target:
            found.append('no Export Target is set')
        elif not os.path.isabs(self.export_target):
            found.append('the Export Target must be a full path, not {!r}'.format(
                self.export_target))
        if not self.hub_id:
            found.append('no Hub is selected')
        if not self.projects:
            found.append('no Fusion Project is selected')
        ids = [p.id for p in self.projects]
        if len(set(ids)) != len(ids):
            found.append('a Fusion Project is selected twice')
        if any(not p.id for p in self.projects):
            found.append('a selected Fusion Project has no id')
        if self.step_extension.lower() not in ACCEPTED_EXTENSIONS[OutputFormat.STEP]:
            found.append('step_extension must be .step or .stp, not {!r}'.format(
                self.step_extension))
        if not isinstance(self.chunk_size, int) or self.chunk_size < 1:
            found.append('chunk_size must be a whole number of at least 1')
        if not isinstance(self.stall_timeout_minutes, (int, float)) \
                or self.stall_timeout_minutes <= 0:
            found.append('stall_timeout_minutes must be more than 0')
        if not isinstance(self.systemic_failure_threshold, int) \
                or self.systemic_failure_threshold < 1:
            found.append('systemic_failure_threshold must be a whole number of at '
                         'least 1')
        return found

    def validated(self):
        problems = self.problems()
        if problems:
            raise ConfigError(problems)
        return self

    def replace(self, **changes):
        return dataclasses.replace(self, **changes)

    # -- serialising ------------------------------------------------------

    def to_dict(self):
        return {
            'version': SCHEMA_VERSION,
            'export_target': self.export_target,
            'hub': {'id': self.hub_id, 'name': self.hub_name},
            'projects': [{'id': p.id, 'name': p.name} for p in self.projects],
            'step_extension': self.step_extension,
            'step_want_temp_ids': self.step_want_temp_ids,
            'force_visibility': self.force_visibility,
            'full_reexport': self.full_reexport,
            'open_visibly': self.open_visibly,
            'chunk_size': self.chunk_size,
            'stall_timeout_minutes': self.stall_timeout_minutes,
            'systemic_failure_threshold': self.systemic_failure_threshold,
            'show_progress_dialog': self.show_progress_dialog,
        }

    @classmethod
    def from_dict(cls, data):
        """Read a configuration, refusing unknown keys and wrong types."""
        if not isinstance(data, dict):
            raise ConfigError(['the configuration must be a JSON object'])
        problems = []
        version = data.get('version', SCHEMA_VERSION)
        if not isinstance(version, int) or version > SCHEMA_VERSION:
            raise ConfigError(['configuration version {!r} is newer than this tool '
                               'understands ({})'.format(version, SCHEMA_VERSION)])

        known = set(cls().to_dict())
        unknown = sorted(set(data) - known)
        if unknown:
            problems.append('unknown setting{} {}'.format(
                '' if len(unknown) == 1 else 's', ', '.join(unknown)))

        defaults = cls()

        def take(key, kinds, default):
            value = data.get(key, default)
            if kinds is bool and not isinstance(value, bool):
                problems.append('{} must be true or false'.format(key))
                return default
            if kinds is not bool and (isinstance(value, bool)
                                      or not isinstance(value, kinds)):
                problems.append('{} has the wrong type'.format(key))
                return default
            return value

        hub = data.get('hub', {})
        if not isinstance(hub, dict):
            problems.append('hub must be an object with an id and a name')
            hub = {}
        projects = data.get('projects', [])
        if not isinstance(projects, list) or not all(
                isinstance(p, dict) for p in projects):
            problems.append('projects must be a list of objects with ids and names')
            projects = []

        config = cls(
            export_target=take('export_target', str, defaults.export_target),
            hub_id=str(hub.get('id', '')),
            hub_name=str(hub.get('name', '')),
            projects=tuple(ProjectRef(id=str(p.get('id', '')),
                                      name=str(p.get('name', '')))
                           for p in projects),
            step_extension=take('step_extension', str, defaults.step_extension),
            step_want_temp_ids=take('step_want_temp_ids', bool,
                                    defaults.step_want_temp_ids),
            force_visibility=take('force_visibility', bool, defaults.force_visibility),
            full_reexport=take('full_reexport', bool, defaults.full_reexport),
            open_visibly=take('open_visibly', bool, defaults.open_visibly),
            chunk_size=take('chunk_size', int, defaults.chunk_size),
            stall_timeout_minutes=take('stall_timeout_minutes', (int, float),
                                       defaults.stall_timeout_minutes),
            systemic_failure_threshold=take('systemic_failure_threshold', int,
                                            defaults.systemic_failure_threshold),
            show_progress_dialog=take('show_progress_dialog', bool,
                                      defaults.show_progress_dialog),
        )
        if problems:
            raise ConfigError(problems)
        return config

    def dumps(self):
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)


def default_path():
    """%APPDATA%\\FusionExporter\\config.json, or the home directory elsewhere."""
    base = os.environ.get('APPDATA') or os.path.expanduser('~')
    return os.path.join(base, CONFIG_DIRNAME, CONFIG_FILENAME)


def load(path):
    """The saved configuration, or an empty one if none has been saved yet.

    An empty configuration is not valid -- it names no target, Hub or project --
    which is what the dialog is for. A file that exists but cannot be read is an
    error, never silently replaced.
    """
    if not os.path.isfile(path):
        return RunConfig()
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            data = json.load(handle)
    except ValueError as error:
        raise ConfigError(['{} is not valid JSON: {}'.format(path, error)])
    return RunConfig.from_dict(data)


def save(path, config):
    files.write_text_atomically(path, config.dumps() + '\n')


def consume_full_reexport(path):
    """Clear a full re-export request once the manifest has recorded it.

    Called by whoever started the run, after it has started. Left in place, the
    request would restart the whole export on every supervised relaunch.
    """
    config = load(path)
    if config.full_reexport:
        save(path, config.replace(full_reexport=False))
        return True
    return False
