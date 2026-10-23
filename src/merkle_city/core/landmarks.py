"""Landmarks: one to three per city, chosen by the root, standing on plazas
(a lighthouse stands by the sea, on a waterfront park or the slab's meadow).

They follow the root like the rest of the city's identity, so changing the data
can change them. The plan gives each landmark a footprint centred on its lot,
an axis (along the lot's longer side) and a height; the builder owns the shape.
"""

from typing import Any

from merkle_city.core.geometry import Rect, height, touches, width
from merkle_city.core.rng import Stream

# kind -> (weight, footprint along the axis, footprint across, height range), mm
KINDS = {
    "tower": (20, 16_000, 16_000, (120_000, 200_000)),
    "cathedral": (20, 56_000, 28_000, (40_000, 60_000)),
    "stadium": (15, 100_000, 64_000, (16_000, 24_000)),
    "ferris_wheel": (15, 50_000, 12_000, (45_000, 65_000)),
    "obelisk": (15, 12_000, 12_000, (25_000, 45_000)),
    "lighthouse": (15, 10_000, 10_000, (24_000, 34_000)),
}
COUNT = (1, 3)
MARGIN_MM = 4_000


def _fit(lot: Rect, kind: str) -> tuple[Rect, str] | None:
    _, along, across, _ = KINDS[kind]
    axis = "x" if width(lot) >= height(lot) else "y"
    size_x, size_y = (along, across) if axis == "x" else (across, along)
    if width(lot) < size_x + 2 * MARGIN_MM or height(lot) < size_y + 2 * MARGIN_MM:
        return None
    cx, cy = (lot[0] + lot[2]) // 2, (lot[1] + lot[3]) // 2
    x0, y0 = cx - size_x // 2, cy - size_y // 2
    return (x0, y0, x0 + size_x, y0 + size_y), axis


def plan_landmarks(
    root: bytes,
    neighbourhoods: list[dict[str, Any]],
    fill: list[list[int]],
    water: list[Rect],
    coast: bool,
) -> list[dict[str, Any]]:
    """`neighbourhoods` are plan entries with their lots, in plan order; `fill` is the
    site's meadow. Sites on the meadow are named `fill_<k>` after their fill piece."""
    by_centre = sorted(neighbourhoods, key=lambda n: (n["ring"], n["index"]))
    plazas = [lot for n in by_centre for lot in n["lots"] if lot["use"] == "plaza"]
    seaside = [{"id": lot["id"], "rect": lot["rect"]} for n in by_centre for lot in n["lots"]
               if lot["use"] == "park"]  # fmt: skip
    seaside += [{"id": f"fill_{k}", "rect": piece} for k, piece in enumerate(fill)]
    shore = [
        site for site in seaside if coast and any(touches(tuple(site["rect"]), w) for w in water)
    ]

    stream = Stream(root, "landmarks")
    allowed = [kind for kind in KINDS if kind != "lighthouse" or shore]
    count = stream.fork("count").between(*COUNT)
    picker = stream.fork("kinds")
    used: set[str] = set()
    landmarks = []
    # Kinds are drawn without replacement; one that fits no free site is skipped, so a
    # city still gets `count` landmarks whenever enough sites exist.
    while allowed and len(landmarks) < count:
        kind = allowed.pop(picker.weighted_index([KINDS[k][0] for k in allowed]))
        sites = shore if kind == "lighthouse" else plazas
        for lot in sites:
            if lot["id"] in used:
                continue
            fitted = _fit(tuple(lot["rect"]), kind)
            if fitted is None:
                continue
            rect, axis = fitted
            used.add(lot["id"])
            landmark_id = f"lm_{len(landmarks)}"
            landmarks.append(
                {
                    "id": landmark_id,
                    "kind": kind,
                    "lot": lot["id"],
                    "rect": list(rect),
                    "axis": axis,
                    "height": stream.fork(landmark_id).between(*KINDS[kind][3]),
                }
            )
            break
    return landmarks
