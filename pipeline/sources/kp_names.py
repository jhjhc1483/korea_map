"""Korean names of North Korea's provinces and counties, from Wikidata, joined to the OCHA boundaries by place.

The OCHA boundaries (kp_boundaries) are romanised. Wikidata's items for North Korean counties, 구역, cities and
first-level divisions carry Korean labels and coordinates. A county gets the Korean name of the item that lies inside
its polygon and whose English name is the same once spelled alike (Phyongsong = Pyongsong); a province, of the
first-level item with the same name. Counties left without a match keep their romanised name, and are counted.

The spec named 통일부 북한정보포털 for this table; the portal has no downloadable list of units, so Wikidata (CC0) is
used instead. Names are a lookup (which word to print), not data on the map.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse

from ..core.geo import Shape, ShapeIndex
from ..core.source import Source, SourceInfo
from ..core.store import load_interim

ENDPOINT = "https://query.wikidata.org/sparql"
API = "https://www.wikidata.org/w/api.php"
COUNTRY = "Q423"  # North Korea
TYPES = ["Q18534049", "Q18544917", "Q28659128", "Q12357832", "Q1549591"]  # county, 구역, city of NK; 2nd-level; big city
LABELS = '?item rdfs:label ?ko FILTER(LANG(?ko) = "ko") OPTIONAL { ?item rdfs:label ?en FILTER(LANG(?en) = "en") }'
COUNTIES = "wikidata_kp_counties.json"
QUERY = ("SELECT ?item ?ko ?en ?coord WHERE { VALUES ?type { " + " ".join(f"wd:{t}" for t in TYPES)
         + " } ?item wdt:P31 ?type; wdt:P17 wd:Q423; wdt:P625 ?coord. " + LABELS + " }")
# Provinces through the plain API (the query service rate-limits hard): the country's P150 ("contains administrative
# territorial entity") claims, then those items' labels.
COUNTRY_FILE = "wikidata_Q423_claims.json"
PROVINCES = "wikidata_kp_provinces.json"
POINT = re.compile(r"Point\(([-\d.]+) ([-\d.]+)\)")


def norm(name: str) -> str:
    s = name.lower()
    s = re.sub(r"\b(city|county|district|dist\.?|province|special|directly governed|of north korea|-guyok|guyok)\b", "", s)
    for a, b in (("ph", "p"), ("th", "t"), ("kh", "k"), ("'", ""), ("’", ""), ("-", ""), (" ", ""), ("ŏ", "o"), ("ŭ", "u")):
        s = s.replace(a, b)
    # McCune-Reischauer (Wikidata) vs the OCHA spelling: Chagang/Jagang, Kapsan/Kabsan, Paegam/Paekam.
    for a, b in (("j", "ch"), ("b", "p"), ("g", "k"), ("d", "t")):
        s = s.replace(a, b)
    return s


class KpNames(Source):
    info = SourceInfo(
        id="kp_names",
        title="북한 행정구역 한글 이름 (Wikidata)",
        publisher="Wikidata (Wikimedia Foundation)",
        homepage="https://www.wikidata.org/",
        license="CC0 1.0 (public domain dedication)",
        description="Wikidata의 북한 군·구역·시·도 항목에서 한글 이름과 좌표를 받아, 좌표가 OCHA 시군 경계 안에 있고 영문 "
        "이름이 같은(표기 차이를 맞춘 뒤) 항목, 또는 그 안의 유일한 항목의 한글 이름을 붙인다. 못 붙인 시군은 로마자 이름을 그대로 쓴다.",
        used_for=["북한 도·시군의 한글 이름"],
    )

    def fetch(self, force=False):
        url = f"{ENDPOINT}?format=json&query={urllib.parse.quote(QUERY)}"
        for attempt in range(3):
            try:
                self.download(url, COUNTIES, force=force, headers={"Accept": "application/sparql-results+json"})
                break
            except urllib.error.HTTPError as exc:  # the query service rate-limits (at times to 1 query a minute)
                if exc.code != 429 or attempt == 2:
                    raise
                exc.close()
                print("      rate-limited by Wikidata; waiting 65 s")
                time.sleep(65)
        p = self.download(f"{API}?action=wbgetentities&ids={COUNTRY}&props=claims&format=json", COUNTRY_FILE, force=force)
        ids = [c["mainsnak"]["datavalue"]["value"]["id"]
               for c in json.loads(p.read_text(encoding="utf-8"))["entities"][COUNTRY]["claims"].get("P150", [])
               if c["mainsnak"].get("datavalue")]
        self.download(f"{API}?action=wbgetentities&ids={'|'.join(ids)}&props=labels&languages=ko|en&format=json",
                      PROVINCES, force=force)

    def process(self):
        items = []
        for r in json.loads((self.raw_dir / COUNTIES).read_text(encoding="utf-8"))["results"]["bindings"]:
            m = POINT.match(r.get("coord", {}).get("value", ""))
            items.append({"q": r["item"]["value"].rsplit("/", 1)[-1], "ko": r["ko"]["value"],
                          "en": r.get("en", {}).get("value", ""), "level": 2,
                          "lonlat": (float(m[1]), float(m[2])) if m else None})
        for q, e in json.loads((self.raw_dir / PROVINCES).read_text(encoding="utf-8"))["entities"].items():
            labels = e.get("labels", {})
            if "ko" in labels:
                items.append({"q": q, "ko": labels["ko"]["value"], "en": labels.get("en", {}).get("value", ""),
                              "level": 1, "lonlat": None})
        kp = load_interim("kp_boundaries")
        areas = kp["areas"]
        index = ShapeIndex([Shape(a["rings"]) for a in areas], cell_km=0.2)  # lon/lat degrees here
        inside: dict[str, list[dict]] = {}
        for it in items:
            if it["level"] == 2 and it["lonlat"]:
                k = index.locate(*it["lonlat"])
                if k >= 0:
                    inside.setdefault(areas[k]["county"], []).append(it)
        counties, missing = {}, []
        for c in kp["counties"]:
            here = inside.get(c["geoid"], [])
            hits = {it["ko"]: it for it in here if norm(it["en"]) == norm(c["name"])}
            if not hits and len({it["ko"] for it in here}) == 1:  # the only unit inside: a spelling the rule misses
                hits = {here[0]["ko"]: here[0]}
            if len(hits) == 1:
                it = next(iter(hits.values()))
                counties[c["geoid"]] = {"ko": it["ko"], "wikidata": it["q"]}
            else:
                missing.append(c["name"])
        provinces = {}
        for s in kp["states"]:
            hits = {it["ko"]: it for it in items if it["level"] == 1 and norm(it["en"]) == norm(s["name"])}
            if len(hits) == 1:
                it = next(iter(hits.values()))
                provinces[s["fips"]] = {"ko": it["ko"], "wikidata": it["q"]}
            else:
                missing.append(s["name"])
        return {
            "vintage": "Wikidata (retrieved with the raw file; see manifest)",
            "_files": [COUNTIES, COUNTRY_FILE, PROVINCES],
            "counties": counties,
            "provinces": provinces,
            "missing": missing,
        }
