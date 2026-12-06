"""The Fusion-facing side (PLAN.md section 2).

These modules may import adsk. They are deliberately thin: they fetch, open,
export and close, and contain no branch worth arguing about. Every decision lives
in fusion_exporter.core, which is testable without Fusion.
"""
