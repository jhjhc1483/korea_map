"""Cities: every 시 and 군 of the South (a 특별시·광역시·특별자치시 is one city), and the cities of the North's 2008 census.

South (registered population, latest month):
  * a 시도 with no 시 among its 시군구 (서울, 부산 … 울산) or with a single one (세종) is one city, id = its 시도 code;
  * in 전남광주통합특별시 the 자치구 (former 광주광역시) form one city, named after the 광역시 they belonged to in
    kr_codes' last table (id = its most populous 구);
  * every other 시 and 군 is its own city (id = its 시군구 code); a 군 is a small town (metro = false).
North (2008 census): every OCHA county named "… City" plus Pyongyang; population = the 2008 census joined to it
(korea.census_by_county), shown with its year. No growth, no series.

Each city's position (x, y) is the population-weighted centre of its hexes (GHS-POP 2025, so the banner sits on the
built-up core, not on a county's empty middle); its banner cell is snapped to its own land and nudged off a bigger
city's cell as in the original. Footprint, ranks and peers follow docs/DATA_CONTRACTS.md. Yields, jobs and money are
null until M3; nation.json carries the South's total (the North is never added to it).
"""

from __future__ import annotations

import math
import re

from ..core.geo import MapProjection
from ..core.hexgrid import HexGrid
from ..core.store import load_interim, write_web
from .korea import KrPopulation, census_by_county, north_boundaries

REQUIRES = ["_world", "kr_boundaries", "kp_boundaries", "kp_names", "kr_population", "kr_codes", "kp_census_2008", "ghs_pop"]
PRODUCES = ["cities.json", "nation.json"]

CAPITAL = "11"  # 서울특별시
YIELD_KEYS = ["food", "production", "gold", "science", "culture"]
FOOTPRINT_MAJORITY = 4  # of a cell's 7 county samples
PEERS = 5
RANK_KEYS = ["population", "gdp", "gdp_per_capita", "growth"] + YIELD_KEYS
# The yield definitions (docs/DATA_CONTRACTS.md; icons and colours as in the original). Their numbers come in M3.
YIELDS = [
    {"key": "food", "icon": "y-food", "emoji": "🌾", "label": "식량", "color": "#7fbf3f", "unit": "workers",
     "industries": ["agriculture"], "description": "농림어업 취업자(지역별고용조사, 사는 곳 기준). M3에서 채운다."},
    {"key": "production", "icon": "y-production", "emoji": "⚙️", "label": "생산", "color": "#d9823b", "unit": "workers",
     "industries": ["manufacturing", "construction", "mining"],
     "description": "제조업·건설업·광업 종사자(전국사업체조사, 사업장 기준). M3에서 채운다."},
    {"key": "gold", "icon": "y-gold", "emoji": "💰", "label": "금", "color": "#f2c94c", "unit": "usd", "industries": [],
     "description": "시군구 지역내총생산(GRDP, 명목, 원). M3에서 채운다."},
    {"key": "science", "icon": "y-science", "emoji": "🔬", "label": "과학", "color": "#4fa3e0", "unit": "workers",
     "industries": ["professional", "information"],
     "description": "정보통신업·전문과학기술서비스업 종사자(전국사업체조사, 사업장 기준). M3에서 채운다."},
    {"key": "culture", "icon": "y-culture", "emoji": "🎭", "label": "문화", "color": "#b07ce0", "unit": "workers",
     "industries": ["arts"], "description": "예술·스포츠·여가 서비스업 종사자(전국사업체조사, 사업장 기준). M3에서 채운다."},
]
SIDO_SUFFIX = re.compile(r"(통합특별시|특별자치시|특별자치도|특별시|광역시|도)$")


def econ(population, growth=None, growth_years=None, pop_series=None) -> dict:
    return {
        "population": population, "yields": {k: None for k in YIELD_KEYS}, "employed": None, "jobs": {},
        "median_income": None, "median_rent": None, "home_value": None, "unemployment": None, "rent_burden": None,
        "gdp": None, "gdp_year": None, "gdp_undisclosed": None, "gdp_estimated": None,
        "growth": growth, "growth_years": growth_years if growth is not None else None, "pop_series": pop_series,
    }


def ring_search(grid: HexGrid, start: int, max_rings: int):
    """Yield (ring, cell) for every cell within `max_rings` steps of `start`, nearest rings first."""
    seen, frontier = {start}, [start]
    yield 0, start
    for ring in range(1, max_rings + 1):
        nxt = []
        for c in frontier:
            for n in grid.neighbours(c):
                if n not in seen:
                    seen.add(n)
                    nxt.append(n)
                    yield ring, n
        frontier = nxt


def best_cell(grid, owner, cell, x, y, state, taken=frozenset(), max_rings=8):
    """Nearest land cell of `state` (else any Korean land) to (x, y) that is not taken: first ring with one, plus one."""
    found, best = None, None
    for ring, c in ring_search(grid, cell, max_rings):
        if found is not None and ring > found + 1:
            break
        if owner[c] < 0 or c in taken:
            continue
        found = ring if found is None else found
        cx, cy = grid.center(*grid.col_row(c))
        score = (owner[c] != state, math.hypot(cx - x, cy - y))
        if best is None or score < best[0]:
            best = (score, c)
    return best[1] if best else None


def south_groups(kr: dict, codes: dict) -> list[dict]:
    """[{id, name, state, members, metro}] for the South (see the module docstring)."""
    last = codes["months"][max(codes["months"])]
    old_name = {}  # today's 구 → the 시도 it belonged to before the latest reorganisation
    for code, where in last["sgg"].items():
        if len(where) == 1 and code in last["names"]:
            old_name[next(iter(where))] = last["names"][code].split(" ")[0]
    by_state: dict[str, list[dict]] = {}
    for c in kr["counties"]:
        by_state.setdefault(c["state_fips"], []).append(c)
    out = []
    for s in kr["states"]:
        members = by_state[s["fips"]]
        cities = [c for c in members if c["name"].endswith("시")]
        if not cities or len(members) == 1:
            out.append({"id": s["fips"], "name": s["name"], "state": s["fips"], "members": [c["geoid"] for c in members],
                        "metro": True})
            continue
        gu = [c for c in members if c["name"].endswith("구")]
        if gu:
            former = {old_name.get(c["geoid"]) for c in gu}
            name = SIDO_SUFFIX.sub("", former.pop()) if len(former) == 1 and None not in former else s["abbr"]
            out.append({"id": None, "name": name, "state": s["fips"], "members": [c["geoid"] for c in gu], "metro": True})
        for c in members:
            if c not in gu:
                out.append({"id": c["geoid"], "name": c["name"], "state": s["fips"], "members": [c["geoid"]],
                            "metro": c["name"].endswith("시")})
    return out


def footprints(world: dict, members: dict[str, list[str]]) -> dict[str, set[int]]:
    """City id → land cells where at least FOOTPRINT_MAJORITY of the 7 county samples are member counties."""
    city_of = {g: cid for cid, geoids in members.items() for g in geoids}
    by_index = [city_of.get(g) for g in world["counties"]]
    out: dict[str, set[int]] = {}
    for cell, s in enumerate(world["county_samples"]):
        if not s or world["owner"][cell] < 0:
            continue
        votes: dict[str, int] = {}
        for k in s:
            cid = by_index[k] if k >= 0 else None
            if cid:
                votes[cid] = votes.get(cid, 0) + 1
        for cid, n in votes.items():
            if n >= FOOTPRINT_MAJORITY:
                out.setdefault(cid, set()).add(cell)
    return out


def hex_people(world: dict, ghs: dict) -> list[float]:
    """GHS-POP people per hex (cell centres of the 30" grid dropped into hexes)."""
    proj, grid = MapProjection(**world["projection"]), HexGrid(**world["grid"])
    people = [0.0] * grid.size
    lon0, lat0, px = ghs["lon0"], ghs["lat0"], ghs["px"]
    for r, row in enumerate(ghs["rows"]):
        lat = lat0 - r * px
        for c, v in enumerate(row):
            if v:
                i = grid.cell_at(*proj(lon0 + c * px, lat))
                if i >= 0:
                    people[i] += v
    return people


def add_ranks(cities: list[dict]) -> None:
    """ranks: 1 = highest among all cities, null where the value is null. peers: the PEERS closest in population."""
    def value(c, key):
        if key == "gdp_per_capita":
            return c["gdp"] / c["population"] if c.get("gdp") is not None and c.get("population") else None
        if key in ("population", "gdp", "growth"):
            return c.get(key)
        return c["yields"].get(key)

    for c in cities:
        c["ranks"] = {}
    for key in RANK_KEYS:
        have = sorted((c for c in cities if value(c, key) is not None), key=lambda c: -value(c, key))
        for r, c in enumerate(have, 1):
            c["ranks"][key] = r
        for c in cities:
            c["ranks"].setdefault(key, None)
    for i, c in enumerate(cities):
        lp = math.log(c["population"])
        near = sorted((abs(math.log(o["population"]) - lp), j) for j, o in enumerate(cities) if j != i)
        c["peers"] = [cities[j]["id"] for _, j in near[:PEERS]]


def build() -> None:
    world = load_interim("_world")
    kr = load_interim("kr_boundaries")
    kp = north_boundaries(load_interim("kp_boundaries"), load_interim("kp_names"), {s["abbr"] for s in kr["states"]})
    codes = load_interim("kr_codes")
    pop = KrPopulation(load_interim("kr_population"), codes)
    census = load_interim("kp_census_2008")
    grid = HexGrid(**world["grid"])
    owner, county = world["owner"], world["county"]
    state_index = {fips: i for i, fips in enumerate(world["states"])}
    abbr = {s["fips"]: s["abbr"] for s in kr["states"] + kp["states"]}
    county_index = {g: k for k, g in enumerate(world["counties"])}
    people = hex_people(world, load_interim("ghs_pop"))

    groups = south_groups(kr, codes)
    for g in groups:
        series = pop.series(g["members"])
        latest = series[str(pop.year_of(pop.latest))]
        if g["id"] is None:  # a group of 구: named by its most populous member
            g["id"] = max(g["members"], key=lambda m: pop.total(pop.latest, [m]) or 0)
        g.update(nation="KR", pop_year=pop.year_of(pop.latest),
                 econ=econ(latest, KrPopulation.growth(series), pop.growth_years, series))
    kp_pop, unmatched = census_by_county(census, kp)
    for c in kp["counties"]:
        if c["name_en"].endswith(" City") or c["name_en"] == "Pyongyang":
            groups.append({"id": c["geoid"], "name": c["name"], "name_en": c["name_en"], "state": c["state_fips"], "members": [c["geoid"]],
                           "metro": True, "nation": "KP", "pop_year": census["year"], "econ": econ(kp_pop.get(c["geoid"]))})

    cities = []
    for g in groups:
        member_idx = {county_index[m] for m in g["members"]}
        cells = [i for i, k in enumerate(county) if k in member_idx and owner[i] >= 0]
        w = sum(people[i] for i in cells)
        if w > 0:
            x = sum(grid.center(*grid.col_row(i))[0] * people[i] for i in cells) / w
            y = sum(grid.center(*grid.col_row(i))[1] * people[i] for i in cells) / w
        elif cells:
            x = sum(grid.center(*grid.col_row(i))[0] for i in cells) / len(cells)
            y = sum(grid.center(*grid.col_row(i))[1] for i in cells) / len(cells)
        else:
            print(f"    ! {g['name']}: no hexes, left out")
            continue
        seat = max(g["members"], key=lambda m: sum(people[i] for i in cells if county[i] == county_index[m]))
        seat_name = next(c["name"] for c in kr["counties"] + kp["counties"] if c["geoid"] == seat)
        e = g["econ"]
        if not e["population"]:
            print(f"    ! {g['name']}: no population, left out")
            continue
        cities.append({
            "id": g["id"], "name": g["name"], "full": g["name"], "name_en": g.get("name_en"), "seat": seat_name,
            "states": [abbr[g["state"]]], "metro": g["metro"], "capital": g["id"] == CAPITAL,
            "x": round(x, 1), "y": round(y, 1), "cell": grid.cell_at(x, y), "nation": g["nation"],
            "pop_year": g["pop_year"], **e, "counties": sorted(g["members"]), "_state": g["state"],
        })
    cities.sort(key=lambda c: -c["population"])

    taken: set[int] = set()
    snapped = moved = 0
    for c in cities:
        state = state_index[c.pop("_state")]
        cell = c["cell"]
        if cell < 0 or owner[cell] != state:
            cell = best_cell(grid, owner, max(cell, 0), c["x"], c["y"], state)
            snapped += 1
        if cell in taken:
            alt = best_cell(grid, owner, cell, c["x"], c["y"], state, taken, max_rings=2)
            if alt is not None:
                cell, moved = alt, moved + 1
        taken.add(cell)
        c["cell"] = cell
    feet = footprints(world, {c["id"]: c["counties"] for c in cities})
    for c in cities:
        c["footprint"] = sorted(feet.get(c["id"], set()) | {c["cell"]})
    add_ranks(cities)

    south = [c for c in cities if c["nation"] == "KR"]
    print(f"    {len(south)} South cities ({sum(c['metro'] for c in south)} 시/광역시, {sum(not c['metro'] for c in south)} 군), "
          f"{len(cities) - len(south)} North cities (2008); {snapped} snapped onto land, {moved} moved off a taken cell")
    if unmatched:
        print(f"    ! census units matching no OCHA county: {', '.join(unmatched)}")
    write_web("cities.json", cities)

    year = pop.year_of(pop.latest)
    month = int(pop.latest[5:])
    series = pop.nation()
    write_web("nation.json", {
        "vintage": f"주민등록 인구 {year}년 {month}월 말 (증감은 {pop.growth_years[0]}년 12월부터)",
        "year": year,
        "gdp_vintage": None,
        "nation": econ(series[str(year)], KrPopulation.growth(series), pop.growth_years, series),
        "yields": YIELDS,
        "industries": {},
        "gdp_industries": {},
        "income_year": None,
        "currency": "KRW",
        "country": {"name": "대한민국", "name_en": "Republic of Korea", "abbr": "KR"},
        "north": {"population": census["nation"]["total"], "year": census["year"],
                  "note": "북한 2008년 인구조사(군 막사 등 시설 거주자 제외). 남한 합계에 더하지 않는다."},
    })
