"""The pure side (PLAN.md section 2).

Nothing in this package may import adsk or touch Fusion. Everything here is
unit-testable outside Fusion, which matters because there is no headless Fusion
(SPEC.md section 3.3) and therefore no way to test the Fusion-facing side in CI.
"""
