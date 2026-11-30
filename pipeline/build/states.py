"""States = the 16 시도 of the South and the 11 provinces of the North: population, ranks, a label anchor, land cover.

South: registered population of the latest month, its series (every December from the baseline year) and growth,
from the same rule as the cities (korea.KrPopulation). North: the 2008 census summed over the province's 2019
counties (korea.census_by_county), with its year; no growth. Yields and energy are null until M3/M4.

The label anchor is the state's "pole of inaccessibility" on the hex map (the hex farthest from the border, by hex
steps, or one nearly as deep that fits a bigger name), turned along its long axis when that helps, and sized to fit
the run of its own hexes through the anchor. Sizes are in map units (a hex has radius 25); `size` assumes ~1 em per
(CJK) character. Land-cover shares are the mean WorldCover shares over its hexes.
"""

from __future__ import annotations

import math
from collections import deque

from ..core.hexgrid import HexGrid
from ..core.store import load_interim, write_web
from .cities import YIELD_KEYS, econ
from .korea import KrPopulation, census_by_county, north_boundaries

REQUIRES = ["_world", "kr_boundaries", "kp_boundaries", "kp_names", "kr_population", "kr_codes", "kp_census_2008"]
PRODUCES = ["states.json"]

MIN_LABEL_KM, MAX_LABEL_KM = 14.0, 110.0  # suggested font height range, map units (hex radius = 25)


def label_anchor(grid: HexGrid, owner: list[int], s: int, name: str) -> dict | None:
    """{x, y, angle, size} for state index `s`, or None if it owns no hex (e.g. DC).

    angle: degrees, clockwise on screen (y down), in (-90, 90]. size: suggested font height in map km.
    """
    cells = [i for i, o in enumerate(owner) if o == s]
    if not cells:
        return None
    # Multi-source BFS from the border hexes inward.
    dist = {}
    queue = deque()
    for c in cells:
        nb = grid.neighbours(c)
        if len(nb) < 6 or any(owner[n] != s for n in nb):
            dist[c] = 0
            queue.append(c)
    while queue:
        c = queue.popleft()
        for n in grid.neighbours(c):
            if owner[n] == s and n not in dist:
                dist[n] = dist[c] + 1
                queue.append(n)
    pts = {c: grid.center(*grid.col_row(c)) for c in cells}
    mx = sum(p[0] for p in pts.values()) / len(cells)
    my = sum(p[1] for p in pts.values()) / len(cells)

    # Principal axis of the hex centres. Labels stay horizontal unless tilting them
    # along a clearly elongated state (at most 45°) allows a much bigger name.
    sxx = sum((p[0] - mx) ** 2 for p in pts.values())
    syy = sum((p[1] - my) ** 2 for p in pts.values())
    sxy = sum((p[0] - mx) * (p[1] - my) for p in pts.values())
    theta = 0.5 * math.atan2(2 * sxy, sxx - syy)  # (-90°, 90°], clockwise on screen
    angles = [0.0] + ([theta] if 1 <= abs(math.degrees(theta)) <= 45 else [])
    step = grid.radius / 4

    def reach(x: float, y: float, ux: float, uy: float) -> float:
        """Distance (km) from (x, y) along (ux, uy) before leaving the state's hexes."""
        t = 0.0
        while True:
            c = grid.cell_at(x + (t + step) * ux, y + (t + step) * uy)
            if c < 0 or owner[c] != s:
                return t + step / 2
            t += step

    def fit(c: int, t: float) -> float:
        """Font height (km) for a label centred on hex c at angle t: ~0.6 em per character
        over 90% of the local run through c, and no taller than 80% of the local breadth.
        The run is then re-measured along the label's top and bottom edges (twice), so the
        whole box, not just its centre line, stays inside the state."""
        (x, y), ux, uy = pts[c], math.cos(t), math.sin(t)
        across = 2 * min(reach(x, y, -uy, ux), reach(x, y, uy, -ux))
        h, offsets = 0.8 * across, [0.0]
        for _ in range(3):
            along = min(
                2 * min(reach(x - o * uy, y + o * ux, ux, uy), reach(x - o * uy, y + o * ux, -ux, -uy))
                for o in offsets
            )
            h = min(h, 0.9 * along / (1.0 * max(len(name), 3)))  # CJK glyphs are ~1 em wide
            offsets = [0.0, h / 2, -h / 2]
        return h

    # Candidates: the pole of inaccessibility and hexes nearly as deep; pick the one (and angle)
    # that fits the biggest label, a tilted label only if it is 25% bigger than a flat one.
    far = max(dist.values())
    best = None
    for c in cells:
        if dist[c] < far - 1:
            continue
        for t in angles:
            size = fit(c, t) / (1.25 if t else 1.0)
            score = (round(size), -math.hypot(pts[c][0] - mx, pts[c][1] - my))
            if best is None or score > best[0]:
                best = (score, c, t, size * (1.25 if t else 1.0))
    _, pole, angle, size = best
    px, py = pts[pole]
    return {
        "x": round(px, 1),
        "y": round(py, 1),
        "angle": round(math.degrees(angle), 1),
        "size": round(max(MIN_LABEL_KM, min(MAX_LABEL_KM, size)), 1),
    }


PCT_KEYS = ["forest", "crop", "pasture", "grass", "shrub", "wetland", "developed"]


def land_shares(world: dict, s: int) -> dict | None:
    """Mean world `pct` (0..100) over the state's cells with land-cover samples, as 0..1 fractions."""
    pct, cover, owner = world.get("pct"), world.get("cover"), world["owner"]
    if not pct or not cover:
        return None
    cells = [i for i, o in enumerate(owner) if o == s and cover[i]]
    if not cells:
        return None
    return {k: round(sum(pct[k][i] for i in cells) / len(cells) / 100, 3) for k in PCT_KEYS}


def build() -> None:
    world = load_interim("_world")
    kr = load_interim("kr_boundaries")
    kp = north_boundaries(load_interim("kp_boundaries"), load_interim("kp_names"), {s["abbr"] for s in kr["states"]})
    pop = KrPopulation(load_interim("kr_population"), load_interim("kr_codes"))
    census = load_interim("kp_census_2008")
    kp_pop, _ = census_by_county(census, kp)
    grid = HexGrid(**world["grid"])
    owner = world["owner"]
    meta = {s["fips"]: s for s in kr["states"] + kp["states"]}
    members: dict[str, list[str]] = {}
    for c in kr["counties"] + kp["counties"]:
        members.setdefault(c["state_fips"], []).append(c["geoid"])

    states = []
    for i, fips in enumerate(world["states"]):
        s = meta[fips]
        if s["nation"] == "KR":
            series = pop.series(members[fips])
            e = econ(series[str(pop.year_of(pop.latest))], KrPopulation.growth(series), pop.growth_years, series)
            year = pop.year_of(pop.latest)
        else:
            vals = [kp_pop.get(g) for g in members[fips]]
            e = econ(sum(vals) if vals and None not in vals else None)
            year = census["year"]
        states.append({
            "fips": fips, "abbr": s["abbr"], "name": s["name"], "name_en": s["name_en"], "nation": s["nation"],
            "pop_year": year, **e, "gdp_by_industry": None, "ranks": {k: None for k in YIELD_KEYS},
            "label": label_anchor(grid, owner, i, s["name"]), "land": land_shares(world, i), "energy": None,
        })
    no_label = [s["abbr"] for s in states if not s["label"]]
    print(f"    {len(states)} states" + (f"; no hexes (no label anchor): {', '.join(no_label)}" if no_label else ""))
    write_web("states.json", states)
