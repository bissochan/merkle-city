"""A city's identity in a few fields, for the web API and the gallery."""

from typing import Any


def _terrain(plan: dict[str, Any]) -> str:
    if plan["massif"]:
        return "mountain"
    return {"flat": "flat", "smooth": "hillside", "rocky": "rocky"}[plan["traits"]["slopes"]]


def _sights(plan: dict[str, Any]) -> list[str]:
    """The main sight, the bridge, the way up and the waterfall of the city's mountain."""
    if not plan["massif"]:
        return []
    f = plan["massif"]["features"]
    lots = (lot for b in plan["blocks"] for lot in b["lots"] if lot["use"] == "sight")
    found = [f["rim"]["kind"]] if f["rim"] else [lot["sight"]["kind"] for lot in lots]
    found += [f"{f['bridge']['kind']}_bridge"] if f["bridge"] else []
    found += [f["ascent"]["kind"]] if f["ascent"] else []
    return found + (["waterfall"] if f["fall"] else [])


def summary(plan: dict[str, Any]) -> dict[str, Any]:
    traits = plan["traits"]
    return {
        "root": plan["root"],
        "source": plan["source"],
        "leaves": plan["leaf_count"],
        "blocks": len(plan["blocks"]),
        "style": traits["style"],
        "time_of_day": traits["time_of_day"],
        "season": traits["season"],
        "layout": traits["layout"],
        "water": plan["water"]["kind"],
        "terrain": _terrain(plan),
        "sights": _sights(plan),
        "view": traits["view"],
        "landmarks": [lm["kind"] for lm in plan["landmarks"]],
        "algorithm": plan["algorithm"],
    }
