"""Checks before a run starts (SPEC.md section 12), as pure rules.

Hard problems block the run; soft ones are warnings and the run proceeds. The
facts are gathered by whoever can see them -- the supervisor sees the machine, the
add-in sees Fusion -- and judged here, so the rules are testable.

What is deliberately not checked, and why, is stated rather than skipped: the
DirectX 9 graphics setting implicated in the lock-screen freeze (SPEC.md 10.4) is
stored in a Fusion preferences file whose location and format are undocumented, so
it is offered as a reminder, not a check.
"""

from dataclasses import dataclass

from .items import ItemKind

BLOCK = 'block'
WARN = 'warn'

#: Assumed for a Design when the manifest has no exports to learn from yet.
DEFAULT_DESIGN_BYTES = 20 * 1024 * 1024

#: The supervisor will not start with less than this free, whatever the estimate.
MINIMUM_FREE_BYTES = 1024 * 1024 * 1024


@dataclass(frozen=True)
class Finding:
    level: str
    message: str


def describe_bytes(number):
    for unit, size in (('GB', 1024 ** 3), ('MB', 1024 ** 2), ('KB', 1024)):
        if number >= size:
            return '{:.1f} {}'.format(number / float(size), unit)
    return '{} bytes'.format(int(number))


def typical_design_bytes(entries):
    """The median size of one Design's exports, from what the manifest records."""
    design_kinds = (ItemKind.DESIGN.value, ItemKind.LINKED_DESIGN.value)
    sizes = sorted(sum(f.size for f in entry.result.files)
                   for entry in entries
                   if entry.kind in design_kinds and entry.result.files)
    if not sizes:
        return DEFAULT_DESIGN_BYTES
    return sizes[len(sizes) // 2]


def estimate_needed_bytes(entries, designs_to_export):
    return typical_design_bytes(entries) * max(0, int(designs_to_export))


def judge_space(needed_bytes, free_bytes):
    """Blocks when the queue clearly will not fit; warns when it is tight."""
    if free_bytes is None:
        return [Finding(WARN, 'free space on the Export Target could not be read')]
    if needed_bytes > free_bytes:
        return [Finding(BLOCK, 'not enough free space: about {} needed, {} free'.format(
            describe_bytes(needed_bytes), describe_bytes(free_bytes)))]
    if needed_bytes * 2 > free_bytes:
        return [Finding(WARN, 'free space is tight: about {} needed, {} free'.format(
            describe_bytes(needed_bytes), describe_bytes(free_bytes)))]
    return []


def judge_machine(config_problems, target_writable, free_bytes, fusion_running,
                  screen_lock_after_minutes):
    """The supervisor's checks before it launches anything (SPEC.md 12).

    ``screen_lock_after_minutes`` is None when no screen saver locks the session.
    """
    found = [Finding(BLOCK, 'configuration: ' + problem) for problem in config_problems]
    if not target_writable:
        found.append(Finding(BLOCK, 'the Export Target cannot be written to'))
    if free_bytes is not None and free_bytes < MINIMUM_FREE_BYTES:
        found.append(Finding(BLOCK, 'less than {} free on the Export Target'.format(
            describe_bytes(MINIMUM_FREE_BYTES))))
    if fusion_running:
        found.append(Finding(
            BLOCK, 'Fusion is already running. The supervisor starts and stops '
                   'Fusion itself, and would close your session; close Fusion '
                   'first'))
    if screen_lock_after_minutes is not None:
        found.append(Finding(
            WARN, 'a screen saver locks this session after {} minutes. The '
                  'supervisor keeps the display awake, which prevents that, but '
                  'locking the session by hand during a run is a documented Fusion '
                  'freeze hazard (SPEC.md 10.4)'.format(screen_lock_after_minutes)))
    found.append(Finding(
        WARN, 'not checked: Fusion\'s graphics driver should not be DirectX 9 '
              '(Preferences > General > Graphics driver); DirectX 9 is implicated '
              'in freezes after unlocking (SPEC.md 10.4)'))
    return found


def blocking(findings):
    return [f for f in findings if f.level == BLOCK]
