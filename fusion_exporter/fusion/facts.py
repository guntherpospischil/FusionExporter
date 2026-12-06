"""Gathering what core.inspection needs from an open Design (SPEC.md 7.2).

Reads only; decides nothing. The document is local once open, so unlike the
traversal these reads are cheap.

Every read is guarded individually. A fact that cannot be read becomes None and is
named in ``unreadable`` -- never a silent zero -- because core.inspection treats
unknown and zero very differently.

What is not yet verified, and recorded in SPEC.md section 14.7: whether
``Component.tSplineBodies`` still reports T-Spline bodies in a direct-modelling
Design, which is exactly the case that raises the blocking dialog. The fixture
project's T-Spline Design is what settles it.
"""

import adsk.fusion

from ..core.inspection import DesignFacts
from ..core.linknotes import ChildReference


def _items(collection):
    count = collection.count
    return [collection.item(index) for index in range(count)]


def _occurrence_name(occurrence):
    try:
        return occurrence.name
    except Exception:
        return '(unnamed occurrence)'


def gather(design):
    """Return ``(facts, hidden_occurrences)``.

    ``hidden_occurrences`` are the Occurrence objects switched off, kept on this
    side of the seam so that ``reveal`` can act on them if inspection says to.
    """
    unreadable = []

    try:
        components = _items(design.allComponents)
    except Exception:
        components = None
        unreadable.append('components')

    brep = solid = mesh = tspline = None
    if components is not None:
        brep, solid = 0, 0
        try:
            for component in components:
                for body in _items(component.bRepBodies):
                    brep += 1
                    if body.isSolid:
                        solid += 1
        except Exception:
            brep = solid = None
            unreadable.append('bodies')

        mesh = 0
        try:
            for component in components:
                mesh += component.meshBodies.count
        except Exception:
            mesh = None
            unreadable.append('mesh bodies')

        tspline = 0
        try:
            for component in components:
                tspline += component.tSplineBodies.count
        except Exception:
            tspline = None
            unreadable.append('T-Spline bodies')

    try:
        is_parametric = (
            design.designType == adsk.fusion.DesignTypes.ParametricDesignType)
    except Exception:
        is_parametric = None
        unreadable.append('design type')

    hidden = []
    try:
        for occurrence in _items(design.rootComponent.allOccurrences):
            try:
                if not occurrence.isLightBulbOn:
                    hidden.append(occurrence)
            except Exception:
                pass
    except Exception:
        unreadable.append('component visibility')

    facts = DesignFacts(
        brep_body_count=brep,
        solid_body_count=solid,
        mesh_body_count=mesh,
        tspline_body_count=tspline,
        is_parametric=is_parametric,
        hidden_components=tuple(_occurrence_name(o) for o in hidden),
        unreadable=tuple(unreadable),
    )
    return facts, hidden


def reveal(occurrences):
    """Switch hidden occurrences on, for ``force_visibility`` (SPEC.md 7.2).

    The document is closed without saving afterwards (SPEC.md section 3.9), so
    nothing the designer chose is changed in the cloud. Returns how many were
    switched on.
    """
    revealed = 0
    for occurrence in occurrences:
        try:
            occurrence.isLightBulbOn = True
            revealed += 1
        except Exception:
            pass
    return revealed


def child_references(data_file):
    """The designs a Linked Design references. Returns ``(children, error)``.

    A cloud property, so a network call -- but made only for Linked Designs, which
    are a minority. ``children`` is None if the list could not be read, which the
    links-only note reports rather than implying there were none.
    """
    try:
        references = data_file.childReferences
        children = tuple(
            ChildReference(item_id=child.id, name=child.name)
            for child in _items(references))
        return children, None
    except Exception as error:
        return None, '{}: {}'.format(type(error).__name__, error)
