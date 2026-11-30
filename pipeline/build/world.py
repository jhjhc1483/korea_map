"""The map itself: hex grid, land/water, relief, land cover, states, counties, rivers.

Also saves interim "_world" (grid + projection + per-cell state/county/water/cover)
so the other builders can drop their data onto the same hexes.
"""

from __future__ import annotations

import math
from collections import Counter

from ..core.geo import HEX_KM, HEX_RADIUS, MAP_WINDOW, SCALE, MapProjection, Shape, ShapeIndex
from ..core.hexgrid import SQRT3, HexGrid
from ..core.store import load_interim, save_interim, write_web
from .korea import north_boundaries

REQUIRES = ["kr_boundaries", "kp_boundaries", "kp_names", "natural_earth", "srtm15", "worldcover", "osm_rivers"]
PRODUCES = ["_world", "world.json"]

# Map units, not km: the map is real km × SCALE (core/geo.py), so a 25-unit hex is HEX_KM km across its corners.
HEX_RADIUS_KM = HEX_RADIUS
MARGIN_KM = 0.0  # MAP_WINDOW already has sea around the peninsula

# Islands smaller than a hex (or too narrow to win the 7-point vote) that the map always shows: which ones is a
# choice; where they are comes from the boundary file. Each names its 행정동 (행정기관코드) and which of that
# 행정동's rings is the island: "largest", or "farthest" from the largest (Dokdo from Ulleungdo, Marado from Jeju).
ISLANDS_ALWAYS = [
    ("독도", "4794025000", "farthest"),  # 경상북도 울릉군 울릉읍
    ("마라도", "5013025000", "farthest"),  # 제주특별자치도 서귀포시 대정읍
    ("가거도", "1287036000", "farthest"),  # 전남광주통합특별시 신안군 흑산면
    ("백령도", "2872033000", "largest"),  # 인천광역시 옹진군 백령면
    ("연평도", "2872038000", "largest"),  # 인천광역시 옹진군 연평면
]

# Cell owner codes (besides state index >= 0)
WATER, FOREIGN = -1, -2

# --- tables (written to world.json so the frontend and Almanac read one definition) ---------

LAND, OCEAN, COAST, LAKE = range(4)
TIDAL_SEA_SHARE = 0.5  # share of ETOPO samples below 0 m that keeps a sea-centred hex as water
COAST_DEPTH_M = -200
WATER_TABLE = [
    {"id": LAND, "name": "육지", "rule": "헥스의 표본점 7개(중심 + 6개) 중 4개 이상이 남북 행정구역 경계나 Natural Earth 국경 안에 든다. 단, 중심이 바다이고 SRTM15+ 평균 고도가 해수면 이하이거나 SRTM15+ 표본의 절반 이상이 해수면 아래면 물로 둔다(갯벌과 만)."},
    {"id": OCEAN, "name": "먼바다", "color": "#1b4266", "rule": "수심이 200 m보다 깊고 육지와 맞닿지 않은 바다."},
    {"id": COAST, "name": "연안", "color": "#2d6d97", "rule": "육지 헥스와 맞닿았거나 수심이 200 m보다 얕은(SRTM15+ 평균) 바다."},
    {"id": LAKE, "name": "호수", "color": "#3a80b0", "rule": "물 헥스(표본점 대부분이 육지 밖)이면서 Natural Earth 1:10m 호수 안의 점이 바다 점보다 많거나 해수면보다 높은 곳."},
]

WATER_NOTE = (
    "남한 행정동 경계(SGIS, admdongkor), 북한 행정구역 경계(OCHA COD-AB), Natural Earth 1:10m 국경(중국·러시아·일본)은 "
    "서로 꼭 맞물리지 않는다. SRTM15+ 평균 고도가 해수면보다 높고(표본의 절반 미만이 해수면 아래) 이웃 6칸 중 4칸 이상이 "
    "육지이거나 국내 땅과 외국 땅에 함께 닿은 바다 헥스는 육지로 바꾸고, 이웃 육지의 다수 소속을 따른다. 폭이 반 칸이 안 되는 "
    "저수지는 육지로 친다. 중심이 바다이고 평균 고도가 해수면 이하이거나 표본의 절반 이상이 해수면 아래인 헥스는 물로 둔다"
    "(갯벌과 만). 바다 헥스의 고도는 해수면 아래 SRTM15+ 표본의 평균(수심)이다. 헥스보다 작은 섬은 보통 육지가 되지 못하므로, "
    f"고른 섬({', '.join(n for n, _, _ in ISLANDS_ALWAYS)})은 경계 파일에서 위치를 구해 그 헥스를 섬으로 만든다. "
    "해상 경계선은 그리지 않는다."
)

FLAT, HILLS, MOUNTAINS, PEAKS = range(4)
LAND_MIN_ALT_M = -100  # ETOPO samples below this inside a land hex are treated as sea floor
MOUNTAIN_MIN_M = 1000
PEAK_MIN_M = 1600  # the 개마고원 and the 백두산·관모봉 ranges; no 3 km hex in the south averages this high
RELIEF_TABLE = [
    {"id": FLAT, "name": "평지", "rule": "구릉도 산지도 아닌 곳: 평야, 그리고 높지만 평평한(고도 퍼짐 30 m 미만) 고원."},
    {"id": HILLS, "name": "구릉", "rule": "헥스 안 고도 표준편차 ≥ 85 m, 또는 평균 고도 ≥ 100 m이면서 표준편차 ≥ 30 m."},
    {"id": MOUNTAINS, "name": "산지", "rule": f"평균 고도 ≥ {MOUNTAIN_MIN_M:,} m, 또는 고도 표준편차 ≥ 260 m."},
    {"id": PEAKS, "name": "고산", "rule": f"평균 고도 ≥ {PEAK_MIN_M:,} m(개마고원, 백두산·관모봉 일대)."},
]
RELIEF_NOTE = (
    f"SRTM15+ 표본(15초 격자를 한 칸씩 건너 30초 간격, 헥스마다 약 {round(2.598 * HEX_KM**2 / (0.926 * 0.73))}개)에서 "
    "고도 -100 m 이상인 표본만 쓴다(만과 해저는 빼고, 맞는 표본이 없으면 전부 쓴다). 물 헥스는 모두 평지다."
)

URBAN_MIN_PCT = 30
BROADLEAF_MAX_M, MIXED_MAX_M = 700, 1300  # a stylised altitude split of WorldCover's one tree class (see COVER_NOTE)
# id, key, name, colour, WorldCover codes, rule. Ids are fixed by docs/DATA_CONTRACTS.md (the frontend draws them).
COVER = [
    (1, "forest_deciduous", "활엽수림", "#4f7a35", [10], f"수목(10)이 가장 큰 부류이고 헥스 평균 고도가 {BROADLEAF_MAX_M:,} m 미만."),
    (2, "forest_evergreen", "침엽수림", "#2f5a3a", [10], f"수목이 가장 큰 부류이고 평균 고도가 {MIXED_MAX_M:,} m 이상: 아고산대와 개마고원의 침엽수림."),
    (3, "forest_mixed", "혼효림", "#43703f", [10], f"수목이 가장 큰 부류이고 평균 고도가 {BROADLEAF_MAX_M:,}–{MIXED_MAX_M:,} m."),
    (4, "scrub", "관목지", "#c9b07a", [20], "관목(20)이 가장 큰 부류."),
    (5, "grassland", "초지", "#a9b35a", [30], "초지(30)가 가장 큰 부류: 고산 초원, 하천변 풀밭, 공원과 잔디밭."),
    (6, "pasture", "목초지", "#8fb04e", [], "그리지 않는다: WorldCover에는 목초지 부류가 없다(방목지는 초지나 농지에 들어간다)."),
    (7, "cropland", "농지", "#c2b84e", [40], "농지(40)가 가장 큰 부류: 논, 밭, 과수원."),
    (8, "wetland", "습지", "#4f8a6e", [90, 95], "초본 습지(90)와 맹그로브(95)를 합친 것이 가장 큰 부류: 갯벌 가장자리와 하구 습지."),
    (9, "urban", "시가지", "#8a8378", [50], f"건물·포장지(50)가 헥스 육지의 {URBAN_MIN_PCT}% 이상, 다른 부류와 상관없이."),
    (10, "barren", "나지", "#bfae95", [60, 100], "나지·희소 식생(60)과 이끼·지의류(100)를 합친 것이 가장 큰 부류: 높은 산마루, 채석장, 넓은 자갈 하상."),
    (11, "ice", "빙설", "#e8eef2", [70], "눈·얼음(70)이 가장 큰 부류."),
]
COVER_NOTE = (
    "ESA WorldCover 2021(10 m, 1/32 개요를 읽어 화소 약 300 m)에서 헥스마다 격자점 270개 안팎을 고른다. 영구 수역(80)과 "
    "자료 없음 화소는 빼고 나머지 육지 점으로 비율을 구해 정수 백분율로 반올림하며, 시가지 문턱은 반올림한 비율에 적용한다. "
    "WorldCover에는 수목 부류가 하나뿐이라, 숲의 종류는 헥스 평균 고도로 나눈 양식화다(활엽수림 "
    f"{BROADLEAF_MAX_M:,} m 미만, 혼효림 {MIXED_MAX_M:,} m까지, 그 위는 침엽수림). 실제 숲은 다르다: 남한 낮은 산의 소나무숲은 "
    "침엽수인데도 활엽수림으로 칠해진다. WorldCover에 목초지 부류가 없어 목초지는 어디서나 0이다. 외국 땅 헥스의 토지피복은 0(없음)이다."
)
# Groups competing for the dominant cover (urban is decided by its threshold first).
GROUPS = {
    "forest": (10,), "scrub": (20,), "grassland": (30,), "cropland": (40,),
    "wetland": (90, 95), "barren": (60, 100), "ice": (70,),
}
GROUP_ID = {"scrub": 4, "grassland": 5, "cropland": 7, "wetland": 8, "barren": 10, "ice": 11}
URBAN_ID = 9
PCT = {
    "forest": (10,), "crop": (40,), "pasture": (), "grass": (30,), "shrub": (20,),
    "wetland": (90, 95), "developed": (50,),
}
WC_STEP = 0.28 * SCALE  # lattice spacing in map units (~280 m real, a little under the ~300 m pixel)


def classify_relief(mean: float, std: float) -> int:
    if mean >= PEAK_MIN_M:
        return PEAKS
    if std >= 260 or mean >= MOUNTAIN_MIN_M:
        return MOUNTAINS
    if std >= 85 or (mean >= 100 and std >= 30):
        return HILLS
    return FLAT


def is_valley_floor(samples: list) -> bool:
    """True when the lower 60% of a hex's land samples is flat lowland (within 60 m, under 400 m): the hex is mostly
    valley floor even if a range at its edge makes the whole hex's spread look hilly or mountainous."""
    if len(samples) < 6:
        return False
    v = sorted(samples)
    lo = v[: max(3, int(len(v) * 0.6))]
    return lo[-1] < 400 and lo[-1] - lo[0] < 60


def forest_id(elev_m: float) -> int:
    if elev_m < BROADLEAF_MAX_M:
        return 1
    return 3 if elev_m < MIXED_MAX_M else 2


def dominant_cover(counts: Counter, land: int, elev_m: float = 0.0) -> int:
    """Cover id for a hex from its WorldCover class counts (land = points that are not water or no-data)."""
    if not land:
        return 0
    if round(100 * counts[50] / land) >= URBAN_MIN_PCT:  # same rounding as pct.developed
        return URBAN_ID
    best, best_n = None, 0
    for g, codes in GROUPS.items():  # dict order breaks ties
        n = sum(counts[c] for c in codes)
        if n > best_n:
            best, best_n = g, n
    if best is None:
        return 0  # only developed land below the urban threshold
    if best == "forest":
        return forest_id(elev_m)
    return GROUP_ID[best]


def simplify(points: list[tuple[float, float]], min_km: float) -> list[tuple[float, float]]:
    out = [points[0]]
    for p in points[1:-1]:
        if math.dist(p, out[-1]) >= min_km:
            out.append(p)
    out.append(points[-1])
    return out


def clip_segment(p, q, w, h):
    """Liang–Barsky: the part of segment p→q inside [0,w]×[0,h], or None."""
    (x0, y0), (x1, y1) = p, q
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for pk, qk in ((-dx, x0), (dx, w - x0), (-dy, y0), (dy, h - y0)):
        if pk == 0:
            if qk < 0:
                return None
            continue
        t = qk / pk
        if pk < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return None
    return (x0 + t0 * dx, y0 + t0 * dy), (x0 + t1 * dx, y0 + t1 * dy)


def clip_polyline(pts, w, h) -> list[list[tuple[float, float]]]:
    """Split a polyline into the pieces that lie inside the map rectangle."""
    pieces, cur = [], []
    for p, q in zip(pts, pts[1:]):
        seg = clip_segment(p, q, w, h)
        if seg is None:
            if len(cur) >= 2:
                pieces.append(cur)
            cur = []
            continue
        a, b = seg
        if cur and math.dist(cur[-1], a) < 1e-9:
            cur.append(b)
        else:
            if len(cur) >= 2:
                pieces.append(cur)
            cur = [a, b]
        if b != q:  # left the map inside this segment
            pieces.append(cur)
            cur = []
    if len(cur) >= 2:
        pieces.append(cur)
    return pieces


def land_runs(pts, is_land, step: float = 2.0) -> list[list[tuple[float, float]]]:
    """Split a projected polyline (densified every `step` km) into the runs whose points satisfy is_land."""
    runs, cur = [], []
    for k, (p, q) in enumerate(zip(pts, pts[1:])):
        n = max(1, math.ceil(math.dist(p, q) / step))
        for j in range(0 if k == 0 else 1, n + 1):
            t = j / n
            pt = (p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1]))
            if is_land(pt):
                cur.append(pt)
            else:
                if len(cur) >= 2:
                    runs.append(cur)
                cur = []
    if len(cur) >= 2:
        runs.append(cur)
    return runs


def join_lines(lines: list[list[tuple[float, float]]], tol: float = 0.5) -> list[list[tuple[float, float]]]:
    """Greedily join polylines whose ends meet (within `tol` km), reversing pieces as needed."""
    lines = [list(l) for l in lines]
    joined = True
    while joined:
        joined = False
        for a in range(len(lines)):
            for b in range(len(lines)):
                if a == b or not lines[a] or not lines[b]:
                    continue
                la, lb = lines[a], lines[b]
                for la2, lb2 in ((la, lb), (la, lb[::-1]), (la[::-1], lb), (la[::-1], lb[::-1])):
                    if math.dist(la2[-1], lb2[0]) <= tol:
                        lines[a] = la2 + lb2[1:]
                        lines[b] = []
                        joined = True
                        break
        lines = [l for l in lines if l]
    return lines


def hex_lattice(radius: float, step: float) -> list[tuple[float, float]]:
    """Offsets of a square lattice (spacing `step`) that fall inside a pointy-top hex."""
    half_w = SQRT3 / 2 * radius
    n = int(radius // step) + 1
    out = []
    for iy in range(-n, n + 1):
        for ix in range(-n, n + 1):
            x, y = (ix + 0.5) * step, (iy + 0.5) * step
            if abs(x) <= half_w and abs(y) <= radius - abs(x) / SQRT3:
                out.append((x, y))
    return out


def ring_centre(ring: list) -> tuple[float, float]:
    """Mean of a ring's vertices (lon, lat): good enough to find the hex of an island a few km across."""
    pts = ring[:-1] if ring[0] == ring[-1] else ring
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def ring_area(ring: list) -> float:
    return abs(sum(ring[k][0] * ring[k + 1][1] - ring[k + 1][0] * ring[k][1] for k in range(len(ring) - 1))) / 2


def pick_ring(rings: list, pick: str) -> list:
    """The 'largest' ring of a 행정동, or the one 'farthest' from its largest (an outlying island)."""
    largest = max(rings, key=ring_area)
    if pick == "largest":
        return largest
    if pick == "farthest":
        c = ring_centre(largest)
        return max(rings, key=lambda r: math.dist(ring_centre(r), c))
    raise ValueError(f"unknown island pick {pick!r}")


def majority(values: list, centre) -> object:
    """Most common value; ties go to `centre` if it is among the tied, else to the first seen."""
    counts = Counter(values)
    top = max(counts.values())
    tied = [v for v in counts if counts[v] == top]
    return centre if centre in tied else tied[0]


def build() -> None:
    kr = load_interim("kr_boundaries")
    kp = north_boundaries(load_interim("kp_boundaries"), load_interim("kp_names"), {s["abbr"] for s in kr["states"]})
    ne = load_interim("natural_earth")
    srtm = load_interim("srtm15")
    wc = load_interim("worldcover")
    osm_rivers = load_interim("osm_rivers")["rivers"]

    # South (시도 "11".."52", 시군구 5 digits) sort before North ("KP-01", "KP0101"): one list of each for both.
    states = sorted(kr["states"] + kp["states"], key=lambda s: s["fips"])
    counties = sorted(kr["counties"] + kp["counties"], key=lambda c: c["geoid"])
    state_of = {s["fips"]: k for k, s in enumerate(states)}
    county_of = {c["geoid"]: k for k, c in enumerate(counties)}
    # The smallest polygons: 행정동 in the south, 시·군·구역 in the north. Each points to its county (and so its state).
    areas = kr["areas"] + kp["areas"]
    area_county = [county_of[a["county"]] for a in areas]
    area_state = [state_of[counties[k]["state_fips"]] for k in area_county]

    # Projection: the bounding box of MAP_WINDOW in Albers (its edges are curves, so sample them).
    probe = MapProjection(0, 0, 0)
    lon0, lat0, lon1, lat1 = MAP_WINDOW
    edge = [(lon0 + (lon1 - lon0) * t / 100, lat) for t in range(101) for lat in (lat0, lat1)]
    edge += [(lon, lat0 + (lat1 - lat0) * t / 100) for t in range(101) for lon in (lon0, lon1)]
    xs, ys = zip(*(probe._albers(lon, lat) for lon, lat in edge))
    proj = MapProjection(min(xs), max(ys), MARGIN_KM)
    width = max(xs) - min(xs) + 2 * MARGIN_KM
    height = max(ys) - min(ys) + 2 * MARGIN_KM
    grid = HexGrid.covering(width, height, HEX_RADIUS_KM)
    print(f"    grid {grid.cols}×{grid.rows} = {grid.size} hexes of {HEX_KM:g} km ({HEX_RADIUS_KM:g} map units)")

    def shape(rings):
        return Shape([[proj(lon, lat) for lon, lat in r] for r in rings])

    area_idx = ShapeIndex([shape(a["rings"]) for a in areas], cell_km=60)

    class _StateIdx:  # locate() → state index, through the area that contains the point
        @staticmethod
        def locate(x, y):
            a = area_idx.locate(x, y)
            return area_state[a] if a >= 0 else -1

    class _CountyIdx:
        @staticmethod
        def locate(x, y):
            a = area_idx.locate(x, y)
            return area_county[a] if a >= 0 else -1

    state_idx, county_idx = _StateIdx(), _CountyIdx()
    foreign_idx = ShapeIndex([shape(c["rings"]) for c in ne["countries"]], cell_km=200)
    lake_idx = ShapeIndex([shape(l["rings"]) for l in ne["lakes"]])

    # --- elevation statistics per hex (land samples and all samples) -----------------------------
    stats_all = [[0, 0.0, 0.0] for _ in range(grid.size)]
    stats_land = [[0, 0.0, 0.0] for _ in range(grid.size)]
    samples_land = [[] for _ in range(grid.size)]  # land altitudes, for the peak height and the valley-floor test
    below_sea = [0] * grid.size  # ETOPO samples below 0 m ...
    below_sum = [0.0] * grid.size  # ... and their altitude sum
    def srtm_points():
        for r, row in enumerate(srtm["alt"]):
            lat = srtm["lat0"] + r * srtm["dlat"]
            for c, alt in enumerate(row):
                if alt is not None:
                    yield lat, srtm["lon0"] + c * srtm["dlon"], alt

    for lat, lon, alt in srtm_points():
        i = grid.cell_at(*proj(lon, lat))
        if i < 0:
            continue
        if alt < 0:
            below_sea[i] += 1
            below_sum[i] += alt
        for st in (stats_all[i], stats_land[i]) if alt >= LAND_MIN_ALT_M else (stats_all[i],):
            st[0] += 1
            st[1] += alt
            st[2] += alt * alt
        if alt >= LAND_MIN_ALT_M:
            samples_land[i].append(alt)

    def sea_share(i):
        return below_sea[i] / stats_all[i][0] if stats_all[i][0] else 0.0

    def mean_std(st):
        n, s1, s2 = st
        if not n:
            return None, None
        m = s1 / n
        return m, math.sqrt(max(0.0, s2 / n - m * m))

    # --- ownership: majority of 7 sample points --------------------------------------------------
    # The centre plus six points 60% of the way to each corner. Each point is lake, a state, foreign
    # land or other water; the majority decides (the centre breaks ties). All seven also give an
    # area-weighted county mix for lenses.
    offsets = [(0.0, 0.0)] + [
        (0.6 * HEX_RADIUS_KM * math.cos(math.radians(60 * k - 30)), 0.6 * HEX_RADIUS_KM * math.sin(math.radians(60 * k - 30)))
        for k in range(6)
    ]
    owner = [WATER] * grid.size
    water = [OCEAN] * grid.size
    for i in range(grid.size):
        cx, cy = grid.center(*grid.col_row(i))
        kinds = []
        for dx, dy in offsets:
            x, y = cx + dx, cy + dy
            if lake_idx.locate(x, y) >= 0:
                kinds.append("lake")
            elif (s := state_idx.locate(x, y)) >= 0:
                kinds.append(s)
            elif foreign_idx.locate(x, y) >= 0:
                kinds.append(FOREIGN)
            else:
                kinds.append("sea")
        land = [k for k in kinds if not isinstance(k, str)]
        m_all, _ = mean_std(stats_all[i])
        # Tidal bays (Chesapeake, Mobile, Biscayne, Puget Sound) are narrower than half a hex; keep them
        # water when the centre is sea and the hex is mostly at or below sea level in ETOPO1.
        tidal = kinds[0] == "sea" and m_all is not None and (m_all <= 0 or sea_share(i) >= TIDAL_SEA_SHARE)
        if len(land) * 2 > len(kinds) and not tidal:
            us = [k for k in land if k >= 0]
            n_foreign = len(land) - len(us)
            if len(us) > n_foreign or (len(us) == n_foreign and kinds[0] != FOREIGN):
                owner[i] = majority(us, kinds[0])
            else:
                owner[i] = FOREIGN
            water[i] = LAND
        else:
            wet = [k for k in kinds if isinstance(k, str)]
            # Points in neither the lake nor the land outlines are usually sea, but next to a lake they are
            # mostly gaps between the two datasets' shorelines, so a lake hex needs only to be above sea level.
            above_sea = m_all is not None and m_all > 0
            lakeish = "lake" in wet and (above_sea or majority(wet, kinds[0] if kinds[0] in wet else "lake") == "lake")
            water[i] = LAKE if lakeish else OCEAN

    # Sliver fix: Census (1:20M) and Natural Earth (1:50m) outlines don't meet exactly, leaving water hexes
    # on land along the 49th parallel and the Rio Grande. A non-lake water hex whose ETOPO mean is above sea
    # level becomes land if at least 4 of its neighbours are land, or if it touches both US and foreign land.
    # It takes its land neighbours' majority owner.
    slivers = []
    for i in range(grid.size):
        if water[i] != OCEAN:
            continue
        m, _ = mean_std(stats_all[i])
        land_nb = [owner[j] for j in grid.neighbours(i) if water[j] == LAND]
        border = FOREIGN in land_nb and any(o >= 0 for o in land_nb)
        if m is not None and m > 0 and sea_share(i) < TIDAL_SEA_SHARE and (len(land_nb) >= 4 or border):
            slivers.append((i, Counter(land_nb).most_common(1)[0][0]))
    for i, o in slivers:
        owner[i], water[i] = o, LAND
    print(f"    {len(slivers)} sliver water hexes turned into land")

    # Islands always shown: the hex under the chosen ring's centre becomes land of that 행정동's 시군구.
    area_by_code = {a["code"]: k for k, a in enumerate(areas)}
    islands, island_county = [], {}
    for name, code, pick in ISLANDS_ALWAYS:
        a = area_by_code[code]
        ring = pick_ring(areas[a]["rings"], pick)
        lon, lat = ring_centre(ring)
        i = grid.cell_at(*proj(lon, lat))
        was_land = water[i] == LAND
        owner[i], water[i] = area_state[a], LAND
        island_county[i] = area_county[a]
        islands.append({"name": name, "cell": i, "lon": round(lon, 4), "lat": round(lat, 4), "forced": not was_land})
    print(f"    islands always shown: {', '.join(f'{x['name']} ({'forced' if x['forced'] else 'already land'})' for x in islands)}")

    # --- 시군구 / 시군 for Korean cells ---------------------------------------------------------------------
    county = [-1] * grid.size
    county_samples: list[list[int]] = [[] for _ in range(grid.size)]
    for i in range(grid.size):
        if owner[i] >= 0:
            cx, cy = grid.center(*grid.col_row(i))
            county_samples[i] = [county_idx.locate(cx + dx, cy + dy) for dx, dy in offsets]
            if i in island_county and max(county_samples[i]) < 0:
                county_samples[i] = [island_county[i]] * len(offsets)  # an island smaller than the sample spacing
    # Hexes whose seven points all miss the county polygons (e.g. reclaimed slivers) borrow the most
    # common county of their same-state neighbours for the centre sample.
    borrowed = 0
    for i in range(grid.size):
        smp = county_samples[i]
        if smp and max(smp) < 0:
            nb = [k for j in grid.neighbours(i) if owner[j] == owner[i] for k in county_samples[j] if k >= 0]
            if nb:
                smp[0] = Counter(nb).most_common(1)[0][0]
                borrowed += 1
    # The hex's county must lie in its owner state (majority ownership can differ from the centre point):
    # the centre if it does, else the most common in-state sample, else any sample. county_samples keep
    # every point, so lenses still area-weight across state lines.
    county_state = [c["state_fips"] for c in counties]
    off_state = 0
    for i, smp in enumerate(county_samples):
        valid = [k for k in smp if k >= 0]
        if not valid:
            continue
        same = [k for k in valid if county_state[k] == states[owner[i]]["fips"]]
        pool = same or valid
        county[i] = smp[0] if smp[0] in pool else Counter(pool).most_common(1)[0][0]
        off_state += not same
    print(f"    {borrowed} hexes borrowed a neighbour's county; {off_state} have no county in their own 시도")

    # --- elevation, water depth classes and relief -------------------------------------------------
    elev = [0] * grid.size
    relief = [FLAT] * grid.size
    elev_max = [0] * grid.size  # highest land sample (m): snow on high ranges whose mean is held down by valleys
    valley_floor = 0
    no_elev = 0
    for i in range(grid.size):
        if water[i] == LAND:
            m, sd = mean_std(stats_land[i])
            if m is None:
                m, sd = mean_std(stats_all[i])
                m = None if m is None else max(m, 0.0)
            if m is None:
                no_elev += 1
                continue  # elev 0, flat
            elev[i] = round(m)
            relief[i] = classify_relief(max(m, 0.0), sd)
            if relief[i] in (HILLS, MOUNTAINS) and is_valley_floor(samples_land[i]):
                relief[i] -= 1  # mostly flat lowland with a range at one edge (the Central Valley's rim)
                valley_floor += 1
            if samples_land[i]:
                elev_max[i] = max(0, round(max(samples_land[i])))
        else:
            m, _ = mean_std(stats_all[i])
            if m is None:
                no_elev += 1
                elev[i] = -4000  # outside the elevation window: assume deep ocean
            elif water[i] != LAKE and below_sea[i]:
                elev[i] = round(below_sum[i] / below_sea[i])  # sea: mean depth of the samples under water
            else:
                elev[i] = min(round(m), 0)
            if water[i] == OCEAN:
                near_land = any(water[j] == LAND for j in grid.neighbours(i))
                water[i] = COAST if near_land or elev[i] > COAST_DEPTH_M else OCEAN
    for x in islands:  # a forced island's samples are mostly sea floor: show it at its highest sample, flat
        if x["forced"]:
            i = x["cell"]
            elev[i], relief[i] = max(0, round(max(samples_land[i], default=0))), FLAT
            elev_max[i] = elev[i]
    print(f"    {no_elev} hexes without elevation samples; {valley_floor} valley-floor hexes eased one relief class")

    # --- land cover from WorldCover --------------------------------------------------------------
    rows, legend = wc["rows"], wc["legend"]
    lon0, lat0, px, ncols, nrows = wc["lon0"], wc["lat0"], wc["px"], wc["cols"], len(rows)
    lattice = hex_lattice(HEX_RADIUS_KM, WC_STEP)
    cover = [0] * grid.size
    pct = {k: [0] * grid.size for k in PCT}
    no_cover = 0
    for i in range(grid.size):
        if owner[i] < 0:
            continue
        cx, cy = grid.center(*grid.col_row(i))
        counts: Counter = Counter()
        for ox, oy in lattice:
            lon, lat = proj.inverse(cx + ox, cy + oy)
            c, r = round((lon - lon0) / px), round((lat0 - lat) / px)
            if 0 <= c < ncols and 0 <= r < nrows:
                counts[rows[r][c]] += 1
        counts = Counter({legend[ch]: n for ch, n in counts.items()})
        land = sum(n for code, n in counts.items() if code not in (0, 80))
        cover[i] = dominant_cover(counts, land, elev[i])
        if not land:
            no_cover += 1
            continue
        for k, codes in PCT.items():
            pct[k][i] = round(100 * sum(counts[c] for c in codes) / land)
    print(f"    {len(lattice)} WorldCover points per hex; {no_cover} Korean hexes without land-cover samples")

    # --- rivers ----------------------------------------------------------------------------------
    # Korean rivers come from OpenStreetMap; Natural Earth's rivers are kept only where they cross foreign land
    # (the Chinese and Russian side), so the Han or the Nakdong is not drawn twice.
    def on_foreign(pt):
        c = grid.cell_at(*pt)
        return c >= 0 and water[c] == LAND and owner[c] == FOREIGN

    by_river: dict[tuple, list] = {}
    for r, korean in [(r, False) for r in ne["rivers"]] + [(r, True) for r in osm_rivers]:
        if r["rank"] > 8:
            continue
        line = [proj(lon, lat) for lon, lat in r["line"]]
        if korean:
            parts = clip_polyline(line, width, height)
        else:  # Natural Earth rivers and lake centerlines: only their runs over foreign land
            parts = [run for p in clip_polyline(line, width, height) for run in land_runs(p, on_foreign)]
        by_river.setdefault((r["name"], r["rank"]), []).extend(parts)
    rivers = []
    for (name, rank), parts in by_river.items():
        for piece in join_lines(parts):
            if sum(math.dist(a, b) for a, b in zip(piece, piece[1:])) < 1.0:
                continue  # a corner clipped down to nothing
            pts = simplify(piece, 4.0)
            if len(pts) >= 2:
                rivers.append({"name": name, "rank": rank, "pts": [round(v, 1) for p in pts for v in p]})

    cover_table = [{"id": 0, "key": "none", "name": "없음", "rule": "물, 외국 땅, 또는 WorldCover 육지 화소가 없는 곳."}] + [
        {"id": cid, "key": key, "name": name, "color": color, "worldcover": codes, "rule": rule}
        for cid, key, name, color, codes, rule in COVER
    ]
    tables = {
        "water": WATER_TABLE,
        "relief": RELIEF_TABLE,
        "cover": cover_table,
        "notes": {"water": WATER_NOTE, "relief": RELIEF_NOTE, "cover": COVER_NOTE},
    }
    states_out = [{"fips": s["fips"], "abbr": s["abbr"], "name": s["name"], "name_en": s["name_en"], "nation": s["nation"]}
                  for s in states]
    write_web(
        "world.json",
        {
            "version": 2,
            "grid": grid.to_dict(),
            "width": round(width, 1),
            "height": round(height, 1),
            "margin": MARGIN_KM,
            "projection": proj.to_dict(),
            "owner": owner,
            "county": county,
            "elev": elev,
            "elev_max": elev_max,
            "water": water,
            "relief": relief,
            "cover": cover,
            "pct": pct,
            "tables": tables,
            "states": states_out,
            "counties": [{"geoid": c["geoid"], "name": c["name"], "name_en": c["name_en"]} for c in counties],
            "rivers": rivers,
            "islands": islands,
        },
    )
    save_interim(
        "_world",
        {
            "grid": grid.to_dict(),
            "projection": proj.to_dict(),
            "owner": owner,
            "county": county,
            "county_samples": county_samples,
            "states": [s["fips"] for s in states],
            "nations": [s["nation"] for s in states],
            "counties": [c["geoid"] for c in counties],
            "water": water,
            "cover": cover,
            "pct": pct,
        },
    )
