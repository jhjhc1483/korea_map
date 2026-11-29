"""North Korea: province (도) and county (시·군·구역) outlines from the OCHA common operational dataset (COD-AB).

WFP and OCHA ROAP's boundaries, valid on 2019-06-24: 11 first-level units and 179 counties, each with an OCHA
P-code (KP09 South Hwanghae, KP0910 Anak) and its parent's. Names are romanised; Korean names are joined later
through the `kp_names` table (통일부 북한정보포털).
"""

from __future__ import annotations

import json
import zipfile

from ..core.geo import MAP_WINDOW, geojson_rings
from ..core.source import Source, SourceInfo

URL = ("https://data.humdata.org/dataset/0cd9579f-ca75-4af4-88e1-9c5fa0bbb7ab/resource/"
       "3481e99e-bf95-45d1-a057-46c7b2d46726/download/prk_admin_boundaries.geojson.zip")
FILE = "prk_admin_boundaries.geojson.zip"


def state_fips(pcode: str) -> str:
    """KP09 → KP-09 (the role 시도코드 plays in the south; KR-11 is its counterpart there)."""
    return f"KP-{pcode[2:]}"


def in_window(ring: list[tuple[float, float]]) -> bool:
    x0, y0, x1, y1 = MAP_WINDOW
    return any(x0 <= lon <= x1 and y0 <= lat <= y1 for lon, lat in ring)


class KpBoundaries(Source):
    info = SourceInfo(
        id="kp_boundaries",
        title="북한 행정구역 경계 (COD-AB, 2019-06-24 기준)",
        publisher="World Food Programme, OCHA Regional Office for Asia and the Pacific (ROAP); via HDX",
        homepage="https://data.humdata.org/dataset/cod-ab-prk",
        license="Creative Commons Attribution for Intergovernmental Organisations (CC BY-IGO)",
        description="북한의 도·직할시 11개와 시·군·구역 179개 경계, OCHA P-code와 상위 단위 코드. 2019년 6월 24일 기준이라 "
        "그 뒤의 행정구역 개편은 반영되지 않았다. 헥스마다 어느 도·시군에 속하는지를 정한다.",
        used_for=["헥스의 소속 도·시군(북한)", "도 경계(북한)"],
    )

    def fetch(self, force=False):
        self.download(URL, FILE, force=force, expect_binary=True)

    def process(self):
        with zipfile.ZipFile(self.raw_dir / FILE) as z:
            adm1 = json.loads(z.read("prk_admin1.geojson"))["features"]
            adm2 = json.loads(z.read("prk_admin2.geojson"))["features"]
        valid = {f["properties"]["valid_on"] for f in adm1 + adm2}
        states = [{
            "fips": state_fips(p["adm1_pcode"]), "abbr": p["adm1_name"], "name": p["adm1_name"],
            "name_en": p["adm1_name"], "pcode": p["adm1_pcode"], "nation": "KP",
        } for p in (f["properties"] for f in adm1)]
        counties, areas = [], []
        for f in adm2:
            p = f["properties"]
            counties.append({
                "geoid": p["adm2_pcode"], "state_fips": state_fips(p["adm1_pcode"]), "name": p["adm2_name"],
                "name_full": f"{p['adm1_name']} {p['adm2_name']}", "name_en": p["adm2_name"],
            })
            rings = [r for r in geojson_rings(f["geometry"]) if in_window(r)]
            areas.append({"code": p["adm2_pcode"], "name": p["adm2_name"], "county": p["adm2_pcode"], "rings": rings})
        if len(states) != 11 or len(counties) != 179:
            raise ValueError(f"expected 11 provinces and 179 counties, got {len(states)} and {len(counties)}")
        return {
            "vintage": f"OCHA COD-AB PRK (valid on {', '.join(sorted(valid))})",
            "_files": [FILE],
            "states": sorted(states, key=lambda s: s["fips"]),
            "counties": sorted(counties, key=lambda c: c["geoid"]),
            "areas": areas,
        }
