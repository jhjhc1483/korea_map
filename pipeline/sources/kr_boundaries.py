"""South Korea: 행정동 outlines (Statistics Korea SGIS, packaged by vuski/admdongkor), dissolved by code into 시군구 and 시도.

The file carries both code systems for every 행정동: `adm_cd2` (행정안전부 행정기관코드, 10 digits) and `adm_cd`
(통계청 한국행정구역분류, 8 digits). Their first five digits give the two 시군구 codes, so the code table that links
KOSIS (통계청 codes) to the map (행정안전부 codes) comes out of the same file.

No polygons are dissolved: every 행정동 keeps its own rings and points to its 시군구 and 시도, which is all the hex
lookup needs. 일반구 (e.g. 수원시 장안구) are merged into their 시, as most statistics only exist for the 시.
"""

from __future__ import annotations

import json
import math
import re

from ..core.geo import MAP_WINDOW, geojson_rings
from ..core.source import Source, SourceInfo

# Pinned to the commit that published ver20261001, so the content (and sha256) cannot change under the URL.
COMMIT = "3bc00489b76696db864bdbea4b19985cdfa8b403"
VERSION = "ver20261001"
FILE = f"HangJeongDong_{VERSION}.geojson"
URL = f"https://raw.githubusercontent.com/vuski/admdongkor/{COMMIT}/{VERSION}/{FILE}"
REFERENCE_DATE = "2026-10-01"  # 기준일: the administrative divisions the map shows

THIN_DEG = 0.0005  # drop ring vertices closer than this to the last kept one (~50 m; hexes are 3 km)
GENERAL_GU = re.compile(r"^(?P<city>.+시)(?P<gu>.+구)$")  # 일반구 names are written "수원시장안구"
# 시도 short names (약칭): drop the suffix, then two-character abbreviations for 충청/전라/경상 + 북/남 provinces.
SIDO_SUFFIX = re.compile(r"(통합특별시|특별자치시|특별자치도|특별시|광역시|직할시|시|도)$")


def short_name(sido: str) -> str:
    """서울특별시 → 서울, 충청북도 → 충북, 전남광주통합특별시 → 전남광주, 강원특별자치도 → 강원, 평양시 → 평양."""
    s = SIDO_SUFFIX.sub("", sido)
    plain_do = sido.endswith("도") and not sido.endswith("특별자치도")
    return s[0] + s[2] if plain_do and len(s) == 3 else s


def thin(ring: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out = [ring[0]]
    for p in ring[1:-1]:
        if math.dist(p, out[-1]) >= THIN_DEG:
            out.append(p)
    out.append(ring[-1])
    return out if len(out) >= 4 else ring


def in_window(ring: list[tuple[float, float]]) -> bool:
    x0, y0, x1, y1 = MAP_WINDOW
    return any(x0 <= lon <= x1 and y0 <= lat <= y1 for lon, lat in ring)


class KrBoundaries(Source):
    info = SourceInfo(
        id="kr_boundaries",
        title=f"행정동 경계 ({VERSION}, 기준일 {REFERENCE_DATE})",
        publisher="통계청 통계지리정보서비스(SGIS); 가공 vuski/admdongkor",
        homepage="https://github.com/vuski/admdongkor",
        license="CC BY 4.0 (vuski/admdongkor). 원자료: 통계청 SGIS 행정동 경계, 공공누리 제1유형(출처표시)",
        description="남한 행정동 3,500여 개의 경계(WGS84 GeoJSON)와 두 코드 체계(행정안전부 행정기관코드, 통계청 "
        "한국행정구역분류). 행정동을 코드로 묶어 시군구와 시도를 만들고, 일반구는 소속 시로 합친다. 헥스마다 어느 "
        "시도·시군구에 속하는지를 정하고, 두 코드 체계를 잇는 대응표가 된다.",
        used_for=["헥스의 소속 시도·시군구", "시도 경계", "행정안전부·통계청 시군구 코드 대응표"],
    )

    def fetch(self, force=False):
        self.download(URL, FILE, force=force)

    def process(self):
        doc = json.loads((self.raw_dir / FILE).read_text(encoding="utf-8"))
        areas, counties, states = [], {}, {}
        code_pairs: dict[str, str] = {}  # 행정안전부 시군구 (incl. 일반구) → 통계청 시군구
        for f in doc["features"]:
            p = f["properties"]
            mois_sgg, stat_sgg = p["sgg"], p["adm_cd"][:5]
            if code_pairs.setdefault(mois_sgg, stat_sgg) != stat_sgg:
                raise ValueError(f"{mois_sgg}: two 통계청 codes ({code_pairs[mois_sgg]}, {stat_sgg})")
            m = GENERAL_GU.match(p["sggnm"])
            if m:  # 일반구 → its 시: same codes with the last digit 0 (41111 → 41110, 31011 → 31010)
                geoid, stat, name = mois_sgg[:4] + "0", stat_sgg[:4] + "0", m["city"]
            else:
                geoid, stat, name = mois_sgg, stat_sgg, p["sggnm"]
            c = counties.setdefault(geoid, {
                "geoid": geoid, "stat_code": stat, "state_fips": p["sido"], "name": name,
                "name_full": f"{p['sidonm']} {name}", "name_en": None, "merged": [],
            })
            if c["stat_code"] != stat or c["state_fips"] != p["sido"]:
                raise ValueError(f"{geoid}: inconsistent codes across its 행정동")
            if m and mois_sgg not in c["merged"]:
                c["merged"].append(mois_sgg)
            states.setdefault(p["sido"], {"fips": p["sido"], "abbr": short_name(p["sidonm"]), "name": p["sidonm"],
                                          "name_en": None, "nation": "KR"})
            rings = [thin(r) for r in geojson_rings(f["geometry"]) if in_window(r)]
            areas.append({"code": p["adm_cd2"], "stat_code": p["adm_cd"], "name": p["adm_nm"], "county": geoid,
                          "rings": rings})
        abbrs = [s["abbr"] for s in states.values()]
        if len(set(abbrs)) != len(abbrs):
            raise ValueError(f"시도 short names collide: {abbrs}")
        for c in counties.values():
            c["merged"].sort()
        return {
            "vintage": f"admdongkor {VERSION} (SGIS 행정동 경계, 기준일 {REFERENCE_DATE})",
            "reference_date": REFERENCE_DATE,
            "_files": [FILE],
            "states": sorted(states.values(), key=lambda s: s["fips"]),
            "counties": sorted(counties.values(), key=lambda c: c["geoid"]),
            "areas": areas,
            "codes": {"sgg_mois_to_stat": dict(sorted(code_pairs.items()))},
            "rules": {
                "general_gu": "일반구(이름이 '…시…구', 예: 수원시장안구)는 코드 끝자리를 0으로 바꾼 소속 시로 합친다.",
                "abbr": "시도 약칭: 접미사(특별시·광역시·특별자치시·특별자치도·통합특별시·직할시·시·도)를 떼고, 「…도」에서 세 "
                        "글자가 남으면 첫째·셋째 글자(충청북 → 충북).",
            },
        }
