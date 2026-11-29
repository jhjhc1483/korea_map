"""Stand-ins for the required files whose Korean builders come in later milestones (docs/PORTING_KO.md).

M1 builds only the map (world.json). The frontend also needs cities.json, nation.json, states.json and
lenses.json, so this builder writes them with the right shape and no numbers: no cities yet (M2), every
statistic null (M2-M3), no lenses (M2-M3). Only what world.json already knows is filled in: the names of the
시도 and 도, and each one's land-cover shares from WorldCover. Each file's vintage says so.

Delete this module (and its PRODUCES one by one) as the real builders are ported from pipeline/build_tw/.
"""

from __future__ import annotations

from ..core.store import load_interim, write_web

REQUIRES = ["_world", "kr_boundaries", "kp_boundaries"]
PRODUCES = ["cities.json", "nation.json", "states.json", "lenses.json"]

VINTAGE = "자료 준비 중: 지도 바탕(M1)만 있다. 인구는 M2, 수확량은 M3에서 채운다"
YIELD_KEYS = ["food", "production", "gold", "science", "culture"]
# The yield definitions of docs/DATA_CONTRACTS.md (icons and colours as in the original); their numbers come in M3.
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
PCT_KEYS = ["forest", "crop", "pasture", "grass", "shrub", "wetland", "developed"]


def econ_nulls() -> dict:
    return {
        "population": None, "yields": {k: None for k in YIELD_KEYS}, "employed": None, "jobs": {},
        "median_income": None, "median_rent": None, "home_value": None, "unemployment": None, "rent_burden": None,
        "gdp": None, "gdp_year": None, "gdp_undisclosed": None, "gdp_estimated": None,
        "growth": None, "growth_years": None, "pop_series": None,
    }


def build() -> None:
    world = load_interim("_world")
    kr, kp = load_interim("kr_boundaries"), load_interim("kp_boundaries")
    meta = {s["fips"]: s for s in kr["states"] + kp["states"]}
    year = int(kr["reference_date"][:4])

    # Land-cover shares of each 시도 / 도: the mean of its hexes' WorldCover shares (the same numbers the map draws).
    sums = [[0] * len(PCT_KEYS) for _ in world["states"]]
    n = [0] * len(world["states"])
    for i, o in enumerate(world["owner"]):
        if o >= 0:
            n[o] += 1
            for k, key in enumerate(PCT_KEYS):
                sums[o][k] += world["pct"][key][i]
    states = []
    for idx, fips in enumerate(world["states"]):
        s = meta[fips]
        land = {key: round(sums[idx][k] / n[idx] / 100, 3) for k, key in enumerate(PCT_KEYS)} if n[idx] else None
        states.append({"fips": fips, "abbr": s["abbr"], "name": s["name"], "name_en": s["name_en"], **econ_nulls(),
                       "gdp_by_industry": None, "ranks": {k: None for k in YIELD_KEYS}, "land": land, "energy": None})

    write_web("cities.json", [])
    write_web("states.json", states)
    write_web("nation.json", {
        "vintage": VINTAGE, "year": year, "gdp_vintage": None,
        "nation": econ_nulls(), "yields": YIELDS, "industries": {}, "gdp_industries": {},
        "income_year": None, "currency": "KRW",
        "country": {"name": "대한민국", "name_en": "Republic of Korea", "abbr": "KR"},
    })
    write_web("lenses.json", {"vintage": VINTAGE, "groups": [], "lenses": []})
