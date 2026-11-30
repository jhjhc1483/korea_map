"""Lenses: hex-level choropleths. M2 has the ones both Koreas share; the South's statistical lenses come in M3.

* density: GHS-POP 2025 people per km² of land, the same model on both sides of the 군사분계선;
* forest, farmland, developed: WorldCover shares of each hex (the numbers the map's biomes come from).

Every lens covers Korean land hexes only (foreign and water hexes are null). Each says in its description what it
measures and, in `note`, its limit. The colour domain is the 2nd-98th percentile of the hex values.
"""

from __future__ import annotations

import math

from ..core.geo import MapProjection
from ..core.hexgrid import HexGrid
from ..core.store import load_interim, write_web
from .cities import hex_people

REQUIRES = ["_world", "ghs_pop"]
PRODUCES = ["lenses.json"]

GROUPS = [
    {"id": "people", "name": "인구"},
    {"id": "land", "name": "땅"},
]
RAMP = {
    "density": ["#1b1035", "#4b2377", "#9a3b8a", "#e0645e", "#f9b24a", "#fff3a8"],
    "forest": ["#0b1f0f", "#14401c", "#1f6b2b", "#3a9443", "#7fc07a", "#d5efcd"],
    "farmland": ["#141d05", "#2f4510", "#557019", "#84a02a", "#b8cf55", "#eef7b8"],
    "developed": ["#121218", "#2c2c3c", "#4b4b66", "#727294", "#a3a3c2", "#e2e2f0"],
}
DOMAIN_NOTE = "색 범위는 헥스 값의 2~98번째 백분위이고, 벗어난 값은 양 끝 색으로 칠한다."


def nice(v: float, up: bool) -> float:
    """v rounded outward (up or down) to 2 significant digits."""
    if v == 0:
        return 0
    mag = 10 ** (math.floor(math.log10(abs(v))) - 1)
    return round((math.ceil if up else math.floor)(v / mag) * mag, 10)


def percentile_domain(values: list, log: bool) -> list[float] | None:
    """[2nd, 98th] percentile of the non-null hex values, rounded outward; positive values only on a log scale."""
    vals = sorted(v for v in values if v is not None and (v > 0 or not log))
    if not vals:
        return None
    lo, hi = vals[int(0.02 * (len(vals) - 1))], vals[int(0.98 * (len(vals) - 1))]
    lo, hi = nice(lo, False), nice(hi, True)
    return [lo, hi] if hi > lo else [lo, nice(vals[-1], True) if vals[-1] > lo else lo + 1]


def build() -> None:
    world = load_interim("_world")
    ghs = load_interim("ghs_pop")
    proj, grid = MapProjection(**world["projection"]), HexGrid(**world["grid"])
    owner, samples, pct = world["owner"], world["county_samples"], world["pct"]
    korean = [o >= 0 for o in owner]
    hex_km2 = 1.5 * math.sqrt(3) * proj.km(grid.radius) ** 2

    people = hex_people(world, ghs)
    density = [None] * grid.size
    for i, s in enumerate(samples):
        if korean[i]:
            land = sum(1 for k in s if k >= 0) or 1  # share of the 7 sample points on Korean land
            density[i] = round(people[i] / (hex_km2 * land / len(s)), 1)
    on_korea = sum(people[i] for i in range(grid.size) if korean[i])
    print(f"    GHS-POP on Korean hexes: {on_korea / 1e6:.1f}M of {ghs['window_total'] / 1e6:.1f}M in the window")

    def share(key):
        return [round(pct[key][i] / 100, 2) if korean[i] and world["cover"][i] else None for i in range(grid.size)]

    lenses = [
        {"id": "density", "group": "people", "name": "인구밀도", "icon": "l-people", "emoji": "👥", "unit": "명/km²",
         "format": "int", "scale": "log", "higher_is": "neutral", "values": density, "source": "ghs_pop",
         "description": "육지 1 km²당 인구. GHS-POP 2025(30초 격자)의 인구를 헥스마다 더해 헥스의 육지 면적(표본점 7개 중 "
                        "국내 땅에 든 비율)으로 나눴다. 남북 모두 같은 모델이라 군사분계선 양쪽을 나란히 비교할 수 있다. " + DOMAIN_NOTE,
         "note": "위성으로 본 건물 분포에 인구조사·주민등록 인구를 나눠 실은 모델 추정치다. 북한은 오래된 인구조사(2008)에 기대므로 "
                 "더 거칠다. 도시 배너의 공식 인구와는 다를 수 있다."},
        {"id": "forest", "group": "land", "name": "산림", "icon": "l-forest", "emoji": "🌲", "unit": "헥스 육지 중 비율",
         "format": "pct", "scale": "linear", "higher_is": "neutral", "values": share("forest"), "source": "worldcover",
         "description": "ESA WorldCover 2021의 수목 화소가 헥스 육지에서 차지하는 비율. 지도의 숲 타일과 같은 값이다. " + DOMAIN_NOTE,
         "note": "약 300 m 화소로 본 위성 분류라 산림청 임상도나 지적의 임야 면적과는 다르다."},
        {"id": "farmland", "group": "land", "name": "농지", "icon": "l-farmland", "emoji": "🚜", "unit": "헥스 육지 중 비율",
         "format": "pct", "scale": "linear", "higher_is": "neutral", "values": share("crop"), "source": "worldcover",
         "description": "ESA WorldCover 2021의 농지 화소(논·밭·과수원)가 헥스 육지에서 차지하는 비율. " + DOMAIN_NOTE,
         "note": "위성 분류라 비닐하우스·휴경지·목초지가 섞여 들거나 빠질 수 있다."},
        {"id": "developed", "group": "land", "name": "시가지", "icon": "l-developed", "emoji": "🏙️", "unit": "헥스 육지 중 비율",
         "format": "pct", "scale": "linear", "higher_is": "neutral", "values": share("developed"), "source": "worldcover",
         "description": "ESA WorldCover 2021의 건물·포장지 화소가 헥스 육지에서 차지하는 비율. " + DOMAIN_NOTE,
         "note": "약 300 m 화소라 작은 마을과 도로는 잘 잡히지 않는다."},
    ]
    for lens in lenses:
        lens["ramp"] = RAMP[lens["id"]]
        lens["domain"] = percentile_domain(lens["values"], lens["scale"] == "log")
        if lens["format"] == "pct" and lens["domain"][1] > 1:
            lens["domain"][1] = 1
        print(f"    {lens['id']:10s} hexes {sum(v is not None for v in lens['values'])}  domain {lens['domain']}")
    write_web("lenses.json", {"vintage": "GHS-POP 2025; ESA WorldCover 2021", "groups": GROUPS, "lenses": lenses})
