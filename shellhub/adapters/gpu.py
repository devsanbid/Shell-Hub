"""The graphics card choice ([system] gpu in ~/.config/shell-hub/settings.toml,
vendors in data/gpu_env.toml). Changing it turns the other vendors'
environment variables off in every profile (gpu.apply_store)."""
from __future__ import annotations

from .. import gpu, paths
from ..registry import Feature

NOT_SET = "Not set (nothing turned off)"


def read(recipe, spec: dict) -> list[Feature]:
    table = gpu.vendors()
    labels = [v.get("label", k) for k, v in table.items()]
    cur = gpu.chosen()
    found = ", ".join(table[v].get("label", v) for v in gpu.detect(table=table)) or "nothing known"
    return [Feature(
        id="shell-hub/gpu/system.gpu", title="Graphics card",
        subtitle=f"Environment variables shells set for the other vendors' cards are turned off "
                 f"in every profile (marked so they can come back). Detected: {found}. "
                 f"Variables already set stay until you log out and back in.",
        section="Monitors & input", repo="shell-hub", kind="choice",
        value=table[cur].get("label", cur) if cur in table else NOT_SET, default=NOT_SET,
        choices=labels, adapter="gpu", key="system.gpu", group="System", source=str(paths.SETTINGS))]


def write(feature: Feature, value) -> str:
    table = gpu.vendors()
    vid = next((k for k, v in table.items() if v.get("label", k) == value), None)
    if vid is None:
        raise ValueError(f"unknown graphics card {value!r}")
    gpu.set_choice(vid)
    changed = gpu.apply_store(vid)
    off = sum(o for _, o, _ in changed)
    on = sum(n for _, _, n in changed)
    return f"Graphics card: {value} ({off} lines turned off, {on} back on in {len(changed)} files)"
