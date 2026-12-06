"""The supervisor (SPEC.md section 10, PLAN.md M6): a program outside Fusion that
launches it, restarts it at chunk boundaries, kills it when it stops making
progress, and holds the machine awake while it works.

Never imports adsk: it runs as an ordinary Python program. Run it with
``python -m fusion_exporter.supervisor`` from the repository root.
"""
