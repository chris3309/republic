"""Experiments: batches of runs that compare a baseline with variants.

See docs/EXPERIMENTS.md. The pieces:

- `spec.py`: what an experiment is (arms, seeds, days, mid-run interventions).
- `interventions.py`: the changes an arm can make on a given day.
- `presets.py`: ready-made experiments (Garden of Eden, Ring of Gyges...).
- `runner.py`: runs every arm on every seed, in parallel processes.
- `report.py`: comparison tables, CSV and JSON export.
"""
