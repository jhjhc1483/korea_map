"""SRTM15+ land elevation and sea depth (15 arc-seconds, ~460 m) via NOAA ERDDAP."""

from __future__ import annotations

import csv

from ..core.geo import MAP_WINDOW
from ..core.source import Source, SourceInfo

LAT, LON = (MAP_WINDOW[1], MAP_WINDOW[3]), (MAP_WINDOW[0], MAP_WINDOW[2])
STRIDE = 2  # every other grid point (30 arc-seconds, ~0.9 × 0.7 km): ~30 samples in a 3 km hex, a quarter of the file
URL = (
    "https://coastwatch.pfeg.noaa.gov/erddap/griddap/srtm15plus.csv"
    f"?z%5B({LAT[0]}):{STRIDE}:({LAT[1]})%5D%5B({LON[0]}):{STRIDE}:({LON[1]})%5D"
)
FILE = f"srtm15plus_lat{LAT[0]}_{LAT[1]}_lon{LON[0]}_{LON[1]}_s{STRIDE}.csv"


class Srtm15(Source):
    info = SourceInfo(
        id="srtm15",
        title="SRTM15+ global relief model (V2)",
        publisher="Scripps Institution of Oceanography; served by NOAA NMFS SWFSC ERDDAP",
        homepage="https://topex.ucsd.edu/WWW_html/srtm15_plus.html",
        license="Public domain (U.S. Government-supported research data; cite Tozer et al. 2019)",
        description="15초 격자(약 460 m)의 육지 고도와 바다 수심. 지도 창 전체를 한 칸씩 건너(30초 간격, 약 0.9 × 0.7 km) "
        "받는다. 헥스마다 안에 든 육지 표본 30개 안팎의 평균과 퍼짐으로 지형(평지·구릉·산지·고산)을 정하고, 바다 헥스는 "
        "평균 수심을 쓴다.",
        used_for=["지형(구릉·산지·고산)", "음영 기복", "바다 수심"],
    )

    def fetch(self, force=False):
        self.download(URL, FILE, force=force)

    def process(self):
        lats: dict[float, int] = {}
        lons: dict[float, int] = {}
        cells: list[tuple[float, float, int]] = []
        with open(self.raw_dir / FILE, newline="") as f:
            rows = csv.reader(f)
            next(rows)  # header
            next(rows)  # units
            for la, lo, z in rows:
                if z == "NaN":
                    continue
                la, lo = round(float(la), 5), round(float(lo), 5)
                lats.setdefault(la, 0)
                lons.setdefault(lo, 0)
                cells.append((la, lo, int(round(float(z)))))
        lat_list, lon_list = sorted(lats), sorted(lons)
        li = {v: k for k, v in enumerate(lat_list)}
        oi = {v: k for k, v in enumerate(lon_list)}
        grid: list[list[int | None]] = [[None] * len(lon_list) for _ in lat_list]
        for la, lo, z in cells:
            grid[li[la]][oi[lo]] = z
        return {
            "vintage": f"SRTM15+ V2, 15 arc-second grid, every {STRIDE}nd point",
            "_files": [FILE],
            # A regular lat/lon grid: row r is latitude lat0 + r*dlat (south to north), column c is lon0 + c*dlon.
            "lat0": lat_list[0], "dlat": (lat_list[-1] - lat_list[0]) / (len(lat_list) - 1),
            "lon0": lon_list[0], "dlon": (lon_list[-1] - lon_list[0]) / (len(lon_list) - 1),
            "alt": grid,
        }
