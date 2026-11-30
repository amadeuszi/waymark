"""Waymark's eval harness: one command that answers, grades and reports.

    python3 -m evals.harness run --system replay:gate1/maps_loop --split dev
    python3 -m evals.harness grade <run_id>
    python3 -m evals.harness report

Standard library only. OpenTelemetry is used for traces when it is installed (see tracing.py).
The design is docs/eval/DESIGN.md; how to run it is evals/harness/README.md.
"""
