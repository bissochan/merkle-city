"""A city's identity in a few fields, for the web API and the gallery."""

from typing import Any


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
        "landmarks": [lm["kind"] for lm in plan["landmarks"]],
        "algorithm": plan["algorithm"],
    }
