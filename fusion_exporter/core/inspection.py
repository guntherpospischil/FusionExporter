"""Deciding what a Design's STEP export can be trusted to contain (SPEC.md 7.2).

STEP export has three failure modes that produce something worse than an error
(SPEC.md section 3.7): hidden components silently left out, a body-free file from a
Design with no solids, and -- for a T-Spline body in a Design with the timeline off --
a blocking dialog that stalls an unattended run until the watchdog kills Fusion.
All three are visible in the open document before exporting. This module decides
what to do about each, from facts the Fusion side gathers; it touches nothing.

A mesh-only Design gets no STEP export at all. Autodesk documents that STEP cannot
carry meshes, so the file would contain no bodies, and that converting a complex
mesh can hang the export indefinitely. An empty file at the risk of a stall is not
worth attempting. A Design with surface bodies is not mesh-only: surfaces are valid
STEP geometry, so it is exported and warned about instead.

Only the STEP export is affected. The Fusion Archive keeps hidden components and
does not trigger the T-Spline dialog, so it is always attempted.

Facts that could not be read are handled conservatively, and always reported: a
check that silently did not happen is worse than a check that failed loudly.
"""

from dataclasses import dataclass, field
from typing import Optional, Tuple

from .outcomes import Failure, Warning_

#: How many names a note lists before summarising the rest.
NAMES_IN_NOTES = 5


@dataclass(frozen=True)
class DesignFacts:
    """What the Fusion side observed in one open Design.

    Any fact may be None, meaning it could not be read; ``unreadable`` names
    those, so the decision can say so. None never masquerades as zero -- an
    unreadable body list must not produce a false "no solid bodies" warning.

    The two unknowns that matter are deliberately treated asymmetrically:

    * an unknown *design type* with known T-Splines refuses STEP. That is cheap
      and targeted: one Design, retried next run.
    * an unknown *T-Spline count* does not. Refusing there would turn a detection
      gap into a systematic loss of STEP files for every direct-modelling Design;
      the watchdog (SPEC.md section 10.3) exists for the residual case.
    """

    brep_body_count: Optional[int] = 0
    solid_body_count: Optional[int] = 0
    mesh_body_count: Optional[int] = 0
    tspline_body_count: Optional[int] = 0
    is_parametric: Optional[bool] = True
    hidden_components: Tuple[str, ...] = field(default_factory=tuple)
    unreadable: Tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class InspectionDecision:
    """What to do with one Design's STEP export.

    ``export_step`` False comes in two kinds. With ``failure`` set, STEP was
    *refused* -- a STEP file should exist and cannot safely be produced, so the
    Item is Failed even though its Fusion Archive may have been written, and it
    is retried on the next run (SPEC.md section 9.2). With a warning instead,
    STEP was *skipped* because there is nothing for it to carry: a mesh-only
    Design. That Item is Exported With Warning, holding its archive alone.
    """

    export_step: bool
    reveal_hidden: bool = False
    warnings: Tuple[Warning_, ...] = field(default_factory=tuple)
    failure: Optional[Failure] = None
    notes: Tuple[str, ...] = field(default_factory=tuple)


def _names(names):
    shown = ', '.join(names[:NAMES_IN_NOTES])
    rest = len(names) - NAMES_IN_NOTES
    return shown + (' and {} more'.format(rest) if rest > 0 else '')


def inspect(facts, force_visibility=False):
    """Decide, from ``facts``, whether and how to export STEP.

    ``force_visibility`` is SPEC.md's ``force_visibility`` option: switch hidden
    components on for the STEP export instead of warning that they are missing.
    Off by default, because hidden is usually deliberate -- construction bodies,
    rejected variants, reference imports.
    """
    notes = []
    if facts.unreadable:
        notes.append('could not read: {}'.format(', '.join(facts.unreadable)))

    # The refusal comes first: it is the one condition that would stall the run.
    # An unknown design type counts as "timeline might be off" -- a missing STEP
    # file is retried next run, a stalled run costs a whole restart cycle.
    if facts.tspline_body_count and facts.is_parametric is not True:
        notes.append(
            '{} T-Spline bod{} with the timeline {}: STEP refused, since exporting '
            'it raises a blocking dialog'.format(
                facts.tspline_body_count,
                'y' if facts.tspline_body_count == 1 else 'ies',
                'off' if facts.is_parametric is False else 'in an unknown state'))
        return InspectionDecision(
            export_step=False, failure=Failure.TSPLINE_TIMELINE_DISABLED,
            notes=tuple(notes))

    # Mesh-only: nothing STEP can carry, and a conversion that may hang. Decided
    # after the T-Spline refusal, which is the more serious finding -- T-Splines
    # are geometry that *would* export once the timeline is switched back on.
    # Only certain when the B-Rep count is known to be zero: unknown is not zero.
    if facts.brep_body_count == 0 and facts.mesh_body_count:
        notes.append(
            'mesh-only Design ({} mesh bod{}): STEP skipped, since STEP cannot '
            'carry meshes and converting a complex mesh can hang the '
            'export'.format(facts.mesh_body_count,
                            'y' if facts.mesh_body_count == 1 else 'ies'))
        return InspectionDecision(
            export_step=False, warnings=(Warning_.STEP_SKIPPED_MESH_ONLY,),
            notes=tuple(notes))

    warnings = []
    reveal = False

    if facts.hidden_components:
        if force_visibility:
            reveal = True
            notes.append('made {} hidden component{} visible for STEP: {}'.format(
                len(facts.hidden_components),
                '' if len(facts.hidden_components) == 1 else 's',
                _names(facts.hidden_components)))
        else:
            warnings.append(Warning_.HIDDEN_COMPONENTS_OMITTED)
            notes.append('STEP omits {} hidden component{}: {}'.format(
                len(facts.hidden_components),
                '' if len(facts.hidden_components) == 1 else 's',
                _names(facts.hidden_components)))

    if facts.solid_body_count == 0:
        warnings.append(Warning_.NO_SOLID_BODIES)
        surfaces = (facts.brep_body_count or 0) - facts.solid_body_count
        notes.append('STEP contains no solid bodies{}'.format(
            ' ({} surface bod{} only)'.format(surfaces, 'y' if surfaces == 1 else 'ies')
            if surfaces > 0 else ''))

    return InspectionDecision(
        export_step=True, reveal_hidden=reveal, warnings=tuple(warnings),
        notes=tuple(notes))
