"""Population on today's map, for both Koreas. Helper module (no build()): used by cities.py, states.py, lenses.py.

South: registered population (kr_population) by month. The latest month uses today's codes; earlier Decembers use the
codes of their time, which kr_codes maps onto today's 시군구. A total over a set of today's 시군구 is the sum of the
old rows that fall wholly inside the set; if an old row is split across the set's edge (인천 서구 → 서해구 + 검단구,
asked for 서해구 alone) the total is null, never a guess. The same rule makes the whole of 인천 fine in every year.

North: the 2008 census (kp_census_2008) joined to the 2019 OCHA counties (kp_boundaries) by romanised name within the
province, with the few spellings that differ listed in CENSUS_ALIASES. A district goes to its own county if one has
its name (Unjong Dist.), else to its city's (Pyongyang). A unit outside its 2008 province (Kangdong moved from
Pyongyang to North Hwanghae; Nampho City became its own province) is matched across provinces when exactly one
county has its name and no unit of that county's own province claims it.
"""

from __future__ import annotations

import re
from collections import defaultdict

from .growth import rate

# (2008 province, 2008 name) → the 2019 OCHA county's name, where the romanisations differ or the unit was merged.
CENSUS_ALIASES = {
    ("South Hamgyong", "Hungnam"): "Hamhung City",  # 흥남: part of 함흥시 in the 2019 boundaries
    ("South Hwanghae", "Jaeryong"): "Jaerong",  # 재령군
    ("North Phyongan", "Cholwon"): "Cholsan",  # 철산군 (the report's "Cholwon" sits between Yomju and Tongrim)
    ("South Hwanghae", "Ryongchon"): "Ryongyon",  # 룡연군 (North Phyongan has its own Ryongchon, 룡천군)
}


def norm(name: str) -> str:
    """A romanised name stripped to compare across spellings: no City/Dist./County, ph → p, th → t, no spaces."""
    s = name.lower().replace("*", "")
    s = re.sub(r"\b(city|dist\.?|district|county)\b", "", s)
    for a, b in (("ph", "p"), ("th", "t"), ("kh", "k"), ("'", ""), ("-", ""), (" ", "")):
        s = s.replace(a, b)
    return s


# ---------------------------------------------------------------- South


class KrPopulation:
    """Registered population of sets of today's 시군구, for every month kr_population fetched."""

    def __init__(self, pop: dict, codes: dict):
        self.months = sorted(pop["months"])
        self.latest = pop["latest"]
        self.pop = pop["months"]
        self.codes = codes["months"]
        self.unmapped: dict[str, list[str]] = {}
        for m in self.months:
            if m != self.latest:
                table = self.codes[m]["sgg"]
                self.unmapped[m] = [c for c, v in self.pop[m]["sgg"].items() if c not in table and v]

    def year_of(self, month: str) -> int:
        return int(month[:4])

    def total(self, month: str, geoids) -> int | None:
        """Population of today's 시군구 `geoids` at `month`, or None when an old row is split across their edge."""
        want = set(geoids)
        rows = self.pop[month]["sgg"]
        if month == self.latest:
            return sum(v for c, v in rows.items() if c in want)
        table = self.codes[month]["sgg"]
        total = 0
        for code, v in rows.items():
            where = set(table.get(code, {}))
            if not where:
                continue  # reported as unmapped
            if where <= want:
                total += v
            elif where & want:
                return None
        return total

    def series(self, geoids) -> dict[str, int | None]:
        """{year: population} for each December, and the latest month under its own year."""
        return {str(self.year_of(m)): self.total(m, geoids) for m in self.months}

    def nation(self) -> dict[str, int]:
        return {str(self.year_of(m)): self.pop[m]["nation"] for m in self.months}

    @property
    def growth_years(self) -> list[int]:
        return [self.year_of(self.months[0]), self.year_of(self.latest)]

    @staticmethod
    def growth(series: dict | None) -> float | None:
        if not series:
            return None
        ys = sorted(series)
        return rate(series[ys[-1]], series[ys[0]])


# ---------------------------------------------------------------- North


def north_boundaries(kp: dict, names: dict, south_abbrs: set[str]) -> dict:
    """kp_boundaries with Korean names from kp_names where there is one (name_en keeps the romanisation).

    Province abbreviations follow the South's 약칭 rule (황해북도 → 황북); one that a South 시도 already uses gets
    "(북)" (강원도 → 강원(북)).
    """
    from ..sources.kr_boundaries import short_name

    states = []
    for s in kp["states"]:
        ko = (names["provinces"].get(s["fips"]) or {}).get("ko")
        abbr = short_name(ko) if ko else s["name_en"]
        if abbr in south_abbrs:
            abbr += "(북)"
        states.append({**s, "name": ko or s["name"], "abbr": abbr})
    counties = []
    for c in kp["counties"]:
        ko = (names["counties"].get(c["geoid"]) or {}).get("ko")
        prov = next(x for x in states if x["fips"] == c["state_fips"])
        counties.append({**c, "name": ko or c["name"], "name_full": f"{prov['name']} {ko or c['name']}"})
    return {**kp, "states": states, "counties": counties}


def census_by_county(census: dict, kp: dict) -> tuple[dict[str, int], list[str]]:
    """({OCHA county geoid: 2008 population}, [census units that match no county])."""
    provinces = {s["fips"]: norm(s["name_en"]) for s in kp["states"]}  # romanised names, as in the census
    by_name = defaultdict(list)
    for c in kp["counties"]:
        by_name[norm(c["name_en"])].append(c)
    units = census["units"]

    def same_province(u, name):
        return [c for c in by_name.get(norm(name), []) if provinces[c["state_fips"]] == norm(u["province"])]

    # Counties that a unit of their own province claims by name (cross-province matches must not take them).
    claimed = {c["geoid"] for u in units for c in same_province(u, CENSUS_ALIASES.get((u["province"], u["name"]), u["name"]))}
    pop: dict[str, int] = defaultdict(int)
    unmatched = []

    def match(u):
        name = CENSUS_ALIASES.get((u["province"], u["name"]), u["name"])
        hits = same_province(u, name)
        if len(hits) == 1:
            return hits[0]["geoid"]
        anywhere = [c for c in by_name.get(norm(name), []) if c["geoid"] not in claimed or u["kind"] == "district"]
        if len(anywhere) == 1:
            return anywhere[0]["geoid"]
        if u["kind"] == "district" and u["parent"]:
            return match({**u, "name": u["parent"], "kind": "city"})
        return None

    for u in units:
        g = match(u)
        if g is None:
            unmatched.append(f"{u['province']} {u['name']}")
        else:
            pop[g] += u["total"]
    return dict(pop), unmatched
