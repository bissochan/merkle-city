"""Neon dressing for styles that light their buildings up (docs/plan-format.md, "Neon").

Each building of such a style may get neon bands round its floors, strips up its
corners, a vertical blade sign on its street front and a billboard on its roof; the
tallest flat roofs carry holographic adverts rising into the sky. Everything is drawn
from the root, per lot, so the dressing follows the style.
"""

from math import isqrt
from typing import Any

from merkle_city.core.lots import from_frame
from merkle_city.core.rng import Stream

NEON_TYPES = ("walkup", "apartment", "office", "shop")
"""Buildings drawn as prisms; skyscrapers and civic buildings have shapes of their own."""
BANDS = (2, 4)
"""A band every 2–4 floors."""
BAND_CHANCE = (3, 5)
EDGE_CHANCE = (1, 2)
EDGE_MIN_FLOORS = 4
SIGN_CHANCE = (2, 3)
SIGN_AT_PERMILLE = (250, 750)
"""Where along its front wall a blade sign stands."""
BILLBOARD_CHANCE = (1, 3)
HOLOGRAMS = (1, 3)
"""Holograms per city, on the tallest flat roofs."""
HOLOGRAM_HEIGHT_MM = (70_000, 140_000)
HOLOGRAM_WIDTH_MM = (10_000, 16_000)
HOLOGRAM_PANELS = (3, 6)
HOLOGRAM_TINTS = ((960, 8, 250), (900, 45, 210), (840, 70, 205), (760, 25, 280),
                  (900, 50, 345), (700, 10, 250))  # fmt: skip
"""Pale, nearly grey light: each hologram takes one tint and fades it panel by panel."""


def _top(building: dict[str, Any]) -> int:
    return max(tier["z"][1] for tier in building["tiers"])


STRETCH_MAX_FLOORS = 60


def stretch(entries: list[dict[str, Any]], root: bytes, factors: tuple[int, int],
            low: frozenset = frozenset()) -> None:  # fmt: skip
    """Make every building a whole number of times taller, scaling the heights of all its
    tiers, so its wings, setbacks and towers keep their places. The `low` blocks stay."""
    if factors == (1, 1):
        return
    stream = Stream(root, "stretch")
    for entry in entries:
        if entry["index"] in low:
            continue
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            building = lot["building"]
            if building.get("historic"):
                continue
            floors = max(tier["z"][1] for tier in building["tiers"]) // building["floor_height"]
            k = stream.fork(lot["id"]).between(*factors)
            k = max(1, min(k, STRETCH_MAX_FLOORS // max(1, floors)))
            for tier in building["tiers"]:
                tier["z"] = [v * k for v in tier["z"]]
                tier["floors"] *= k
            building["floors"] *= k


def dress_neon(entries: list[dict[str, Any]], root: bytes, accents: int) -> list[dict[str, Any]]:
    """Add `neon` to every building (null when it has none) and return the holograms."""
    stream = Stream(root, "neon")
    roofs = []
    for entry in entries:
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            building = lot["building"]
            if building["type"] == "skyscraper" or (
                building["roof"] == "flat" and building["type"] != "shop"
            ):
                roofs.append((_top(building), lot["id"], building))
            if building["type"] not in NEON_TYPES:
                building["neon"] = None
                continue
            s = stream.fork(lot["id"])
            floors = max(tier["floors"] for tier in building["tiers"])
            building["neon"] = {
                "colour": s.fork("colour").below(accents),
                "bands": s.fork("bands").between(*BANDS)
                if s.fork("band").chance(*BAND_CHANCE)
                else 0,
                "edges": floors >= EDGE_MIN_FLOORS and s.fork("edges").chance(*EDGE_CHANCE),
                "sign": {
                    "colour": s.fork("sign-colour").below(accents),
                    "at": s.fork("sign-at").between(*SIGN_AT_PERMILLE),
                    "broken": bool(building.get("megablock")),
                }
                if building["fronts"] and s.fork("sign").chance(*SIGN_CHANCE)
                else None,
                "billboard": {"colour": s.fork("billboard-colour").below(accents)}
                if building["roof"] in ("flat", "garden")
                and s.fork("billboard").chance(*BILLBOARD_CHANCE)
                else None,
            }
            if building.get("megablock"):
                # A megablock keeps at most a blade sign, half of its letters dark.
                building["neon"].update({"bands": 0, "edges": False, "billboard": None})
    roofs.sort(key=lambda r: (-r[0], r[1]))
    holograms = []
    h = stream.fork("holograms")
    for k, (top, lot_id, building) in enumerate(roofs[: h.between(*HOLOGRAMS)]):
        s = h.fork(str(k))
        tier = max(building["tiers"], key=lambda t: t["z"][1])
        outline = tier.get("polygon") or _corners(tier["rect"])
        cx = sum(p[0] for p in outline) // len(outline)
        cy = sum(p[1] for p in outline) // len(outline)
        frame = building["frame"]
        point = from_frame(tuple(frame["origin"]), frame["heading"], (cx, cy))
        holograms.append({
            "lot": lot_id,
            "point": list(point),
            "heading": frame["heading"],
            "z": top,
            "height": s.fork("height").between(*HOLOGRAM_HEIGHT_MM),
            "width": s.fork("width").between(*HOLOGRAM_WIDTH_MM),
            "panels": _panels(s),
        })  # fmt: skip
    return holograms


def _panels(s: Stream) -> list[list[int]]:
    """Panel colours, bottom to top: the hologram's tint, each a little paler or dimmer."""
    lightness, chroma, hue = s.fork("tint").choice(HOLOGRAM_TINTS)
    shades = s.fork("shades")
    return [[max(500, min(980, lightness + shades.between(-120, 60))), chroma, hue]
            for _ in range(s.fork("panels").between(*HOLOGRAM_PANELS))]  # fmt: skip


SKYBRIDGES = (2, 6)
SKYBRIDGE_MIN_TOP_MM = 36_000
SKYBRIDGE_SPAN_MM = (14_000, 42_000)
"""Distance between the centres of the two towers a skybridge joins."""


def plan_skybridges(entries: list[dict[str, Any]], root: bytes) -> list[list[int]]:
    """Covered walkways between nearby tall buildings, `[x0, y0, x1, y1, z]` from the
    centre of one footprint to the other's at height z; the ends are hidden inside them."""
    towers = []
    for entry in entries:
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            building = lot["building"]
            base = [t for t in building["tiers"] if t["z"][0] == 0]
            if not base:
                continue
            top = min(t["z"][1] for t in base)
            if top < SKYBRIDGE_MIN_TOP_MM:
                continue
            outline = base[0].get("polygon") or _corners(base[0]["rect"])
            cx = sum(p[0] for p in outline) // len(outline)
            cy = sum(p[1] for p in outline) // len(outline)
            frame = building["frame"]
            towers.append((lot["id"], from_frame(tuple(frame["origin"]), frame["heading"],
                                                 (cx, cy)), top))  # fmt: skip
    pairs = []
    low, high = SKYBRIDGE_SPAN_MM
    for i, (a, pa, ta) in enumerate(towers):
        for b, pb, tb in towers[i + 1 :]:
            d2 = (pa[0] - pb[0]) ** 2 + (pa[1] - pb[1]) ** 2
            if low * low <= d2 <= high * high:
                pairs.append((d2, a, b, pa, pb, min(ta, tb)))
    pairs.sort(key=lambda p: (p[0], p[1], p[2]))
    stream = Stream(root, "skybridges")
    wanted = stream.fork("count").between(*SKYBRIDGES)
    used: set[str] = set()
    bridges = []
    for _, a, b, pa, pb, top in pairs:
        if len(bridges) == wanted:
            break
        if a in used or b in used:
            continue
        used.update((a, b))
        z = top * stream.fork(f"{a}/{b}").between(35, 70) // 100 // 1_000 * 1_000
        bridges.append([pa[0], pa[1], pb[0], pb[1], z])
    return bridges


CORPORATIONS = (
    ("Arasaka", (600, 240, 27)),
    ("Militech", (880, 180, 95)),
    ("Trauma Team", (600, 240, 27)),
    ("Kang Tao", (720, 190, 55)),
    ("BioTechnica", (520, 140, 150)),
    ("SoulKiller", (800, 130, 225)),
    ("NetWatch", (970, 5, 250)),
)  # fmt: skip
"""Names a corporate ring may show, each in its own colour (OKLCH)."""
CORPORATE_CHANCE = (2, 3)
SECOND_CORPORATE_CHANCE = (1, 6)
CORPORATE_MIN_TOP_MM = 45_000
CORPORATE_CLEAR_MM = 4_000
"""How far the ring of letters stands out from the tower's corners."""


def plan_corporate(entries: list[dict[str, Any]], holograms: list[dict[str, Any]],
                   root: bytes) -> list[dict[str, Any]]:  # fmt: skip
    """A neon ring of a corporation's name round one of the tallest towers (rarely two,
    each with its own name), as if caught while it turns: `{lot, name, colour, point, z,
    radius}`, the point being the tower's centre and z the ring's height."""
    stream = Stream(root, "corporate")
    if not stream.fork("any").chance(*CORPORATE_CHANCE):
        return []
    beamed = {h["lot"] for h in holograms}
    towers = []
    for entry in entries:
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            building = lot["building"]
            top = _top(building)
            if top < CORPORATE_MIN_TOP_MM or building.get("megablock"):
                continue
            towers.append((lot["id"] in beamed, -top, lot["id"], building))
    towers.sort(key=lambda t: t[:3])
    count = 2 if stream.fork("second").chance(*SECOND_CORPORATE_CHANCE) else 1
    names = stream.fork("names").shuffled(range(len(CORPORATIONS)))
    rings = []
    for k, (_, _, lot_id, building) in enumerate(towers[:count]):
        name, colour = CORPORATIONS[names[k]]
        z = _top(building) * stream.fork(f"height{k}").between(62, 80) // 100
        # Round the widest volume at the ring's height, so the letters stay outside it.
        outlines = [t.get("polygon") or _corners(t["rect"]) for t in building["tiers"]
                    if t["z"][0] <= z <= t["z"][1]]  # fmt: skip
        corners = [p for outline in outlines for p in outline]
        cx = sum(p[0] for p in outlines[0]) // len(outlines[0])
        cy = sum(p[1] for p in outlines[0]) // len(outlines[0])
        reach = max(isqrt((p[0] - cx) ** 2 + (p[1] - cy) ** 2) for p in corners)
        frame = building["frame"]
        point = from_frame(tuple(frame["origin"]), frame["heading"], (cx, cy))
        rings.append({"lot": lot_id, "name": name, "colour": list(colour),
                      "point": list(point), "z": z,
                      "radius": reach + CORPORATE_CLEAR_MM})  # fmt: skip
    return rings


def _corners(rect) -> list[tuple[int, int]]:
    x0, y0, x1, y1 = rect
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
