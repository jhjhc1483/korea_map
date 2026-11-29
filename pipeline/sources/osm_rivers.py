"""Named rivers of North and South Korea from OpenStreetMap (river relations with their geometry, via Overpass).

Only relations inside the two countries' areas are asked for; a border river (the Amnok/Yalu, the Duman/Tumen)
comes with its whole length and is clipped to the map later. No military-tagged object can be a river relation,
but the query keeps to waterway=river anyway.
"""

from __future__ import annotations

import json
import math
import urllib.parse

from ..core.source import Source, SourceInfo

ENDPOINT = "https://overpass-api.de/api/interpreter"  # needs area support (the private.coffee mirror answered empty)
QUERY = (
    "[out:json][timeout:900];"
    'area["ISO3166-1"="KR"]["admin_level"="2"]->.kr;'
    'area["ISO3166-1"="KP"]["admin_level"="2"]->.kp;'
    '(relation["waterway"="river"]["name"](area.kr);relation["waterway"="river"]["name"](area.kp););'
    "out geom;"
)
FILE = "rivers_relations.json"
MIN_KM = 25.0  # rivers shorter than this (main stem) are left off the map (a hex is 3 km)
# rank like Natural Earth's scalerank (lower = bigger): by main-stem length in km
RANKS = [(300, 1), (200, 2), (120, 3), (80, 4), (55, 5), (40, 6), (MIN_KM, 7)]


def length_km(line: list[tuple[float, float]]) -> float:
    total = 0.0
    for (lo1, la1), (lo2, la2) in zip(line, line[1:]):
        x = math.radians(lo2 - lo1) * math.cos(math.radians((la1 + la2) / 2))
        y = math.radians(la2 - la1)
        total += 6371.0088 * math.hypot(x, y)
    return total


class OsmRivers(Source):
    info = SourceInfo(
        id="osm_rivers",
        title="남북한 하천 (OpenStreetMap 하천 관계)",
        publisher="OpenStreetMap contributors, via the Overpass API",
        homepage="https://www.openstreetmap.org/",
        license="Open Database License (ODbL) 1.0. © OpenStreetMap contributors",
        description=f"남한과 북한 영역 안의 이름 있는 하천 관계(waterway=river) 전부, 본류만. 본류가 {MIN_KM:g} km보다 "
        "짧은 하천은 빼고, 나머지는 길이로 등급을 매겨(1등급은 300 km 이상: 압록강·두만강·낙동강·한강·대동강 등) "
        "짧을수록 가늘게 그린다.",
        used_for=["하천"],
    )

    def fetch(self, force=False):
        url = f"{ENDPOINT}?data={urllib.parse.quote(QUERY)}"
        path = self.download(url, FILE, force=force)
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not doc.get("elements"):  # an Overpass error or a server without areas answers 200 with nothing in it
            self.discard(FILE)
            raise RuntimeError(f"Overpass returned no rivers ({doc.get('remark') or 'empty result'}); try again later")

    def process(self):
        data = json.loads((self.raw_dir / FILE).read_text(encoding="utf-8"))
        rivers = []
        for rel in data.get("elements", []):
            name = rel.get("tags", {}).get("name")
            lines = []
            for m in rel.get("members", []):
                if m.get("type") != "way" or m.get("role", "") not in ("", "main_stream") or not m.get("geometry"):
                    continue
                lines.append([(round(g["lon"], 5), round(g["lat"], 5)) for g in m["geometry"]])
            if not lines:
                continue
            total = sum(length_km(l) for l in lines)
            if total < MIN_KM:
                continue
            rank = next(r for km, r in RANKS if total >= km)
            for line in lines:
                rivers.append({"name": name, "rank": rank, "featurecla": "River", "km": round(total, 1), "line": line})
        names = {r["name"] for r in rivers}
        print(f"    {len(names)} rivers ≥ {MIN_KM:g} km, {len(rivers)} pieces")
        return {
            "vintage": "OpenStreetMap via Overpass (retrieved with the raw file; see manifest)",
            "_files": [FILE],
            "rivers": rivers,
        }
