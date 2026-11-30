"""South Korea: registered population (주민등록 인구) by 시도 and 시군구, from the Ministry of the Interior's statistics site.

jumin.mois.go.kr answers a form POST with a CSV of every 시군구 for one month (CP949). We take December of each year
from BASELINE_YEAR on, plus the latest month the site offers. Codes are the ones in force that month (행정기관코드), so a
row of December 2023 may carry a code that no longer exists (광주광역시 동구 2914000000); the builders map them through
kr_codes. Rows are kept as published except: 출장소 rows (always 0), and 일반구 rows whose 시 has its own row.
"""

from __future__ import annotations

import csv
import io
import re
import urllib.parse

from ..core import fetch
from ..core.source import Source, SourceInfo

BASE = "https://jumin.mois.go.kr"
PAGE = f"{BASE}/statMonth.do"
CSV_URL = f"{BASE}/downloadCsv.do?searchYearMonth=month&xlsStats=2"  # xlsStats=2: 전체시군구현황
BASELINE_YEAR = 2021  # the growth window starts at the end of this year
NAME_CODE = re.compile(r"^(?P<name>.*?)\s*\((?P<code>\d{10})\)$")


def form(year: int, month: int) -> dict:
    return {
        "sltOrgType": "1", "sltOrgLvl1": "A", "sltOrgLvl2": "", "gender": "gender", "genderPer": "genderPer",
        "generation": "generation", "sltUndefType": "", "searchYearStart": str(year), "searchMonthStart": f"{month:02d}",
        "searchYearEnd": str(year), "searchMonthEnd": f"{month:02d}", "sltOrderType": "1", "sltOrderValue": "ASC",
        "category": "month",
    }


def file_name(year: int, month: int) -> str:
    return f"sgg_{year}{month:02d}.csv"


class KrPopulation(Source):
    info = SourceInfo(
        id="kr_population",
        title="주민등록 인구통계: 행정구역별 인구 (전체 시군구, 월간)",
        publisher="행정안전부",
        homepage=PAGE,
        license="공공누리 제1유형(출처표시)",
        description=f"시도·시군구별 주민등록 인구(거주자·거주불명자·재외국민 포함 총인구). {BASELINE_YEAR}년부터 해마다 12월 말과 "
        "가장 최근 달의 표를 받는다. 각 달의 행정기관코드 그대로라, 그 뒤에 바뀐 코드는 행정구역 대응표(kr_codes)로 현행 "
        "시군구에 옮긴다.",
        used_for=["도시와 시도 인구", "인구 증감", "인구 연도별 추이"],
    )

    def cached_latest(self) -> tuple[int, int]:
        cached = sorted(p.name for p in self.raw_dir.glob("sgg_*.csv"))
        if not cached:
            raise FileNotFoundError("no kr_population months cached – run: python -m pipeline fetch kr_population")
        ym = cached[-1][4:10]
        return int(ym[:4]), int(ym[4:])

    def latest(self) -> tuple[int, int]:
        """The month the statistics page offers by default (its selected search month)."""
        if self.offline:
            return self.cached_latest()
        page = self.download(PAGE, "statMonth.html", force=True)
        html = page.read_text(encoding="utf-8", errors="replace")
        year = re.search(r'name="searchYearStart".*?<option value="(\d{4})"\s+selected', html, re.S)
        month = re.search(r'name="searchMonthStart".*?<option value="(\d{2})"\s+selected', html, re.S)
        if not (year and month):
            raise RuntimeError("cannot find the latest month on the statistics page")
        return int(year[1]), int(month[1])

    @staticmethod
    def months_to(y: int, m: int) -> list[tuple[int, int]]:
        """December of every year from BASELINE_YEAR, then the latest month (y, m)."""
        return [(year, 12) for year in range(BASELINE_YEAR, y + 1) if (year, 12) < (y, m)] + [(y, m)]

    def fetch(self, force=False):
        for year, month in self.months_to(*self.latest()):
            data = urllib.parse.urlencode(form(year, month)).encode()
            path = self.raw_dir / file_name(year, month)
            if path.exists() and not force:
                continue
            fetch.download_post(self.id, CSV_URL, file_name(year, month), data, force=force)

    def process(self):
        months = self.months_to(*self.cached_latest())
        out, files = {}, []
        for year, month in months:
            name = file_name(year, month)
            files.append(name)
            text = (self.raw_dir / name).read_bytes().decode("cp949")
            rows = list(csv.reader(io.StringIO(text)))
            header, body = rows[0], rows[1:]
            if not header[1].endswith("총인구수"):
                raise ValueError(f"{name}: unexpected header {header[:2]}")
            sido, sgg, names = {}, {}, {}
            for r in body:
                m = NAME_CODE.match(r[0].strip())
                if not m:
                    raise ValueError(f"{name}: unexpected row name {r[0]!r}")
                code, pop = m["code"], int(r[1].replace(",", ""))
                if "출장소" in m["name"]:
                    continue
                if code[2:] == "00000000":
                    sido[code[:2]] = pop
                else:
                    sgg[code[:5]] = pop
                    names[code[:5]] = re.sub(r"\s+", " ", m["name"])
            # 일반구 rows repeat part of their 시's row (수원시 4111000000 = 장안구 + 권선구 + …): keep the 시's.
            for code in [c for c in sgg if c[4] != "0" and c[:4] + "0" in sgg and names[c].startswith(names[c[:4] + "0"] + " ")]:
                del sgg[code]
            if sum(sgg.values()) != sum(sido.values()):
                raise ValueError(f"{name}: 시군구 rows sum to {sum(sgg.values()):,}, 시도 rows to {sum(sido.values()):,}")
            out[f"{year}-{month:02d}"] = {"nation": sum(sido.values()), "sido": sido, "sgg": sgg, "names": names}
        latest = f"{months[-1][0]}-{months[-1][1]:02d}"
        return {
            "vintage": f"주민등록 인구 {months[0][0]}년 12월 ~ {months[-1][0]}년 {months[-1][1]}월",
            "_files": files,
            "baseline_year": BASELINE_YEAR,
            "latest": latest,
            "months": out,
        }
