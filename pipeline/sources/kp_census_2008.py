"""North Korea: population by city, district and county from the 2008 Census of Population (national report, Table 2).

The Central Bureau of Statistics' last census (1-15 October 2008, with UNFPA support). Table 2 lists every 시·구역·군
under its province with both sexes / male / female, all areas / urban / rural. Its national total, 23,349,859, leaves
out the 702,372 people living in military quarters (Table 1's 24,052,231 includes them), and so do all the units.

Rows are read from the PDF's text: a province name on its own line, its "Total" line, then one line per unit. A
district row marked * belongs to the city its footnote names (*Part of Chongjin city); Pyongyang's districts belong
to Pyongyang. Units are given as printed (romanised); joining them to today's boundaries is the builders' job.
"""

from __future__ import annotations

import re

from ..core.source import Source, SourceInfo
from ._pdf_text import Pdf

URL = "https://dprk.un.org/sites/default/files/2019-07/Census-2008.pdf"
FILE = "Census-2008.pdf"
TABLE = "Table 2.  Population by Sex and by Urban-Rural"
NUM = re.compile(r"^-$|^\d{1,3}( \d{3})*$")
FOOTNOTE = re.compile(r"^\*\s*part of (?P<city>.+?) city$", re.I)
NAME_X = 60  # the name column ends here (points)
COLUMNS = ["total", "male", "female", "urban", "urban_male", "urban_female", "rural", "rural_male", "rural_female"]


def number(s: str) -> int:
    s = s.strip()
    return 0 if s == "-" else int(s.replace(" ", ""))


def lines(pdf: Pdf, page: int) -> list[tuple[str, list[str]]]:
    """(name, number cells) for each text line of a page, top to bottom."""
    rows: dict[int, list[tuple[float, str]]] = {}
    for x, y, t in pdf.page_text(page):
        rows.setdefault(round(y), []).append((x, t))
    out = []
    for y in sorted(rows, reverse=True):
        cells = sorted(rows[y])
        name = " ".join(t.strip() for x, t in cells if x < NAME_X).strip()
        nums = [t.strip() for x, t in cells if x >= NAME_X and t.strip()]
        while nums and not NUM.match(nums[0]):  # the end of a long name spilling past the column ("Pothonggang Dist" ".")
            name = name + nums.pop(0)
        out.append((name, nums))
    return out


def parse(pdf: Pdf) -> tuple[dict, list[dict]]:
    pages = [p for p in pdf.pages() if any(TABLE in t for _, _, t in pdf.page_text(p))]
    nation, provinces, units = None, [], []
    province, pending = None, ""
    for page in pages:
        page_lines = lines(pdf, page)
        for k, (name, nums) in enumerate(page_lines):
            if not name or name.startswith(("Table", "Province", "City/", "County", "Note", "2008 Census")) or name.isdigit():
                continue
            if m := FOOTNOTE.match(name):
                city = m["city"].strip().title()
                for u in units:
                    if u["province"] == province and u["kind"] == "district" and u["parent"] is None and u["starred"]:
                        u["parent"] = f"{city} City"
                continue
            if not nums:
                nxt = next((n for n, _ in page_lines[k + 1:] if n), "")
                if nxt == "Total":
                    province = name
                elif nxt.startswith("Dist"):
                    pending = name  # a name that wraps onto the next line ("Songchongang" / "Dist.*")
                continue  # otherwise a column heading
            full = f"{pending} {name}".strip() if pending else name
            pending = ""
            if len(nums) != len(COLUMNS) or not all(NUM.match(n) for n in nums):
                raise ValueError(f"page {page}: cannot read the row {full!r}: {nums}")
            values = dict(zip(COLUMNS, map(number, nums)))
            if full == "DPR Korea":
                nation = values
            elif full == "Total":
                provinces.append({"province": province, **values})
            else:
                starred = full.endswith("*")
                clean = full.rstrip("*").strip()
                district = bool(re.search(r"\bDist\.?$", clean))
                units.append({
                    "province": province, "name": clean, "starred": starred,
                    "kind": "district" if district else "city" if clean.endswith(" City") else "county",
                    # Pyongyang's districts make up Pyongyang; starred ones get their city from the footnote.
                    "parent": "Pyongyang" if district and province == "Pyongyang" else None,
                    **values,
                })
    orphans = [u["name"] for u in units if u["kind"] == "district" and not u["parent"]]
    if orphans:
        raise ValueError(f"districts without a city: {orphans}")
    for p in provinces:
        got = sum(u["total"] for u in units if u["province"] == p["province"])
        if got != p["total"]:
            raise ValueError(f"{p['province']}: units sum to {got:,}, Total row says {p['total']:,}")
    if nation is None or sum(p["total"] for p in provinces) != nation["total"]:
        raise ValueError("province totals do not add up to the national total")
    return nation, provinces, units


class KpCensus2008(Source):
    info = SourceInfo(
        id="kp_census_2008",
        title="2008 Census of Population of DPR Korea: national report (Table 2)",
        publisher="DPR Korea Central Bureau of Statistics, with UNFPA; via the United Nations in DPR Korea",
        homepage="https://dprk.un.org/en/resources/publications",
        license="Published report (United Nations DPR Korea); figures cited with attribution",
        description="북한의 마지막 인구조사(2008년 10월 1~15일)의 표 2: 도별 시·구역·군의 인구(성별, 도시·농촌). 전국 합계 "
        "23,349,859명은 군 막사 등 시설 거주자 702,372명을 뺀 수(표 1의 24,052,231명에는 들어 있다)이고, 시·군 수치도 "
        "마찬가지다. 북한 도시 배너의 인구(2008년)로 쓴다.",
        used_for=["북한 도시 인구(2008년)", "북한 도·시군 인구(2008년)"],
    )

    def fetch(self, force=False):
        self.download(URL, FILE, force=force, expect_binary=True)

    def process(self):
        nation, provinces, units = parse(Pdf((self.raw_dir / FILE).read_bytes()))
        for u in units:
            u.pop("starred")
        return {
            "vintage": "2008 Census of Population (1-15 October 2008), Table 2",
            "_files": [FILE],
            "year": 2008,
            "nation": nation,
            "provinces": provinces,
            "units": units,
        }
