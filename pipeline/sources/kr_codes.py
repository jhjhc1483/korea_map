"""Old 시군구 codes → today's 시군구 (기준일 of kr_boundaries), by laying the old 행정동 on today's map.

Statistics come with the codes in force when they were compiled: the December 2023 population of 광주광역시 동구 is
filed under 29140, today's code is 12210; 강원도 was 42 until June 2023, 전라북도 45 until January 2024. For each
December from kr_population's BASELINE_YEAR we take the admdongkor 행정동 file in force then (the newest version dated
on or before the 1st of the next month), put each old 행정동's centre into today's 행정동 polygons (kr_boundaries) and
count, for every old code, how many of its 행정동 fall in each current 시군구.

An old code whose 행정동 all land in one current 시군구 maps to it whole; one that is split (인천 서구 → 서해구 +
검단구) maps to several, and the builders decide what that means (a total for the whole city still works). Both code
systems are mapped: 행정안전부 (`sgg`, what 주민등록 uses) and 통계청 (`stat`, what KOSIS uses). 일반구 also count
towards their 시 (41111 → 41110), because publishers give either.
"""

from __future__ import annotations

import json
import math
import re

from ..core.geo import Shape, ShapeIndex, geojson_rings
from ..core.source import Source, SourceInfo
from ..core.store import load_interim
from .kr_boundaries import COMMIT, GENERAL_GU, REFERENCE_DATE, VERSION as CURRENT
from .kr_population import BASELINE_YEAR

API = "https://api.github.com/repos/vuski/admdongkor/contents"
RAW = "https://raw.githubusercontent.com/vuski/admdongkor/{commit}/{v}/HangJeongDong_{v}.geojson"
VERSIONS = "versions.json"
VER = re.compile(r"^ver(\d{8})$")


def months() -> list[str]:
    """December of each year from BASELINE_YEAR up to the year before the reference date."""
    return [f"{y}-12" for y in range(BASELINE_YEAR, int(REFERENCE_DATE[:4]))]


def version_for(month: str, versions: list[str]) -> str:
    """The newest version dated on or before the 1st of the month after `month` (YYYY-12 → YYYY+1-01-01)."""
    y, m = int(month[:4]), int(month[5:])
    cutoff = f"{y + 1}0101" if m == 12 else f"{y}{m + 1:02d}01"
    dated = sorted(v for v in versions if VER.match(v) and v[3:] <= cutoff)
    if not dated:
        raise ValueError(f"no admdongkor version on or before {cutoff}")
    return dated[-1]


def centre(rings: list) -> tuple[float, float]:
    """A point inside the 행정동's largest ring: the middle of the widest run of a horizontal line through the ring's
    vertical middle (a vertex mean can fall outside a crescent-shaped 동 and land in its neighbour)."""
    def area(r):
        return abs(sum(r[k][0] * r[k + 1][1] - r[k + 1][0] * r[k][1] for k in range(len(r) - 1))) / 2
    r = max(rings, key=area)
    ys = [p[1] for p in r]
    for frac in (0.5, 0.4, 0.6, 0.3, 0.7):
        y = min(ys) + frac * (max(ys) - min(ys))
        xs = sorted(x0 + (y - y0) * (x1 - x0) / (y1 - y0)
                    for (x0, y0), (x1, y1) in zip(r, r[1:]) if (y0 > y) != (y1 > y))
        runs = [(xs[k + 1] - xs[k], (xs[k] + xs[k + 1]) / 2) for k in range(0, len(xs) - 1, 2)]
        if runs:
            return max(runs)[1], y
    pts = r[:-1] if r[0] == r[-1] else r
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


class KrCodes(Source):
    info = SourceInfo(
        id="kr_codes",
        title="행정구역 코드 대응표 (옛 시군구 코드 → 기준일 시군구)",
        publisher="통계청 통계지리정보서비스(SGIS); 가공 vuski/admdongkor",
        homepage="https://github.com/vuski/admdongkor",
        license="CC BY 4.0 (vuski/admdongkor). 원자료: 통계청 SGIS 행정동 경계, 공공누리 제1유형(출처표시)",
        description=f"{BASELINE_YEAR}년부터 해마다 12월 시점의 행정동 경계를 기준일({REFERENCE_DATE}) 경계 위에 얹어, 그때의 "
        "시군구 코드(행정안전부·통계청)가 지금의 어느 시군구에 해당하는지 행정동 수로 센다. 강원(42→51), 전북(45→52), "
        "군위군(경북→대구), 광주·전남 통합(29·46→12), 인천 자치구 재편처럼 바뀐 코드의 통계를 현행 시군구로 옮기는 데 쓴다.",
        used_for=["옛 코드 통계를 현행 시군구로 옮기기"],
    )

    def _versions(self, force: bool) -> list[str]:
        p = self.download(f"{API}?ref={COMMIT}", VERSIONS, force=force)
        return [x["name"] for x in json.loads(p.read_text(encoding="utf-8")) if VER.match(x["name"])]

    def fetch(self, force=False):
        versions = self._versions(force)
        for v in sorted({version_for(m, versions) for m in months()}):
            self.download(RAW.format(commit=COMMIT, v=v), f"{v}.geojson", force=force)

    def process(self):
        versions = json.loads((self.raw_dir / VERSIONS).read_text(encoding="utf-8"))
        versions = [x["name"] for x in versions if VER.match(x["name"])]
        kr = load_interim("kr_boundaries")
        areas = kr["areas"]
        index = ShapeIndex([Shape(a["rings"]) for a in areas], cell_km=0.1)  # lon/lat degrees here
        county_of = [a["county"] for a in areas]

        def locate(lon, lat):
            k = index.locate(lon, lat)
            return county_of[k] if k >= 0 else None

        by_month, files, unplaced = {}, [VERSIONS], {}
        for month in months():
            v = version_for(month, versions)
            files.append(f"{v}.geojson")
            doc = json.loads((self.raw_dir / f"{v}.geojson").read_text(encoding="utf-8"))
            sgg: dict[str, dict[str, int]] = {}
            stat: dict[str, dict[str, int]] = {}
            names: dict[str, str] = {}
            missed = 0
            for f in doc["features"]:
                p = f["properties"]
                rings = geojson_rings(f["geometry"])
                if not rings:
                    continue
                lon, lat = centre(rings)
                geoid = locate(lon, lat)
                if geoid is None:  # centre in a bay: try the vertices, nearest first
                    pts = sorted((pt for r in rings for pt in r), key=lambda pt: math.dist(pt, (lon, lat)))
                    geoid = next((g for g in (locate(*pt) for pt in pts[:: max(1, len(pts) // 50)]) if g), None)
                if geoid is None:
                    missed += 1
                    continue
                old_sgg, old_stat = p["sgg"], p["adm_cd"][:5]
                keys_sgg, keys_stat = [old_sgg], [old_stat]
                if GENERAL_GU.match(p["sggnm"]):  # 일반구 also count towards their 시
                    keys_sgg.append(old_sgg[:4] + "0")
                    keys_stat.append(old_stat[:4] + "0")
                for table, keys in ((sgg, keys_sgg), (stat, keys_stat)):
                    for key in keys:
                        table.setdefault(key, {})
                        table[key][geoid] = table[key].get(geoid, 0) + 1
                names[old_sgg] = f"{p['sidonm']} {p['sggnm']}"
            by_month[month] = {"version": v, "sgg": sgg, "stat": stat, "names": names}
            unplaced[month] = missed
        return {
            "vintage": f"admdongkor {', '.join(sorted({m['version'] for m in by_month.values()}))} → {CURRENT}",
            "_files": files,
            "reference_date": REFERENCE_DATE,
            "months": by_month,
            "unplaced": unplaced,
        }
