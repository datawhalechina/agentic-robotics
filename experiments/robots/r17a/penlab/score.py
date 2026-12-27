"""Offline only. Uses neither the controller nor simulator."""
import json


def score(folder):
    log = json.loads((folder / "log.json").read_text())
    from audit import evaluate
    return evaluate(folder, log)
