"""GHS-POP R2023A: modelled residential population for 2025 on a 30 arc-second WGS84 grid (EU JRC).

The same method on both sides of the 군사분계선: census and register counts spread over the built-up area seen from
space. The 10° tiles are BigTIFF, float64, LZW-compressed in 256 × 256 blocks; this module reads them with the
standard library (a TIFF LZW decoder below), crops the map window and keeps people per cell. 30" (~0.9 × 0.7 km) is
plenty for 3 km hexes; the 3" product would be a hundred times bigger.
"""

from __future__ import annotations

import math
import struct
import zipfile

from ..core.geo import MAP_WINDOW
from ..core.source import Source, SourceInfo

PRODUCT = "GHS_POP_E2025_GLOBE_R2023A_4326_30ss"
BASE = f"https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_POP_GLOBE_R2023A/{PRODUCT}/V1-0/tiles"
TILE_DEG = 10
PX = 1 / 120  # 30 arc-seconds
# GHSL's WGS84 tiles: row 1 starts at ~89.1N, column 1 at 180W (row r covers [89.1 - 10r, 99.1 - 10r)).
TOP, LEFT = 89.0996, -180.0


def tiles() -> list[tuple[int, int]]:
    lon0, lat0, lon1, lat1 = MAP_WINDOW
    rows = range(math.floor((TOP - lat1) / TILE_DEG) + 1, math.floor((TOP - lat0) / TILE_DEG) + 2)
    cols = range(math.floor((lon0 - LEFT) / TILE_DEG) + 1, math.floor((lon1 - LEFT) / TILE_DEG) + 2)
    return [(r, c) for r in rows for c in cols]


def tile_name(r: int, c: int) -> str:
    return f"{PRODUCT}_V1_0_R{r}_C{c}"


def lzw_decode(data: bytes) -> bytes:
    """TIFF LZW (MSB-first codes, 9-12 bits, 'early change')."""
    out = bytearray()
    table = [bytes([i]) for i in range(256)] + [b"", b""]  # 256 = clear, 257 = end of information
    bits, nbits, width, prev = 0, 0, 9, None
    pos = 0
    n = len(data)
    while True:
        while nbits < width and pos < n:
            bits = (bits << 8) | data[pos]
            pos += 1
            nbits += 8
        if nbits < width:
            break
        nbits -= width
        code = (bits >> nbits) & ((1 << width) - 1)
        bits &= (1 << nbits) - 1
        if code == 256:
            table = table[:258]
            width, prev = 9, None
            continue
        if code == 257:
            break
        if prev is None:
            entry = table[code]
        elif code < len(table):
            entry = table[code]
            table.append(prev + entry[:1])
        else:
            entry = prev + prev[:1]
            table.append(entry)
        out += entry
        prev = entry
        if len(table) + 1 >= (1 << width) and width < 12:
            width += 1
    return bytes(out)


def read_bigtiff(b: bytes) -> tuple[dict, dict]:
    """(tags, georeference) of the first image of a little-endian BigTIFF."""
    if b[:4] != b"II+\x00":
        raise ValueError("not a little-endian BigTIFF")
    off = struct.unpack_from("<Q", b, 8)[0]
    n = struct.unpack_from("<Q", b, off)[0]
    sizes = {3: (2, "H"), 4: (4, "I"), 12: (8, "d"), 16: (8, "Q"), 2: (1, "c")}
    tags = {}
    for k in range(n):
        tag, typ, cnt = struct.unpack_from("<HHQ", b, off + 8 + 20 * k)
        size, fmt = sizes.get(typ, (1, "B"))
        pos = off + 8 + 20 * k + 12 if size * cnt <= 8 else struct.unpack_from("<Q", b, off + 8 + 20 * k + 12)[0]
        vals = struct.unpack_from(f"<{cnt}{fmt}", b, pos) if typ != 2 else (b[pos:pos + cnt],)
        tags[tag] = vals[0] if cnt == 1 else list(vals)
    return tags, {"scale": tags[33550], "tie": tags[33922]}


class GhsPop(Source):
    info = SourceInfo(
        id="ghs_pop",
        title="GHS-POP R2023A: 2025년 인구 격자 (30초, WGS84)",
        publisher="European Commission, Joint Research Centre (JRC)",
        homepage="https://ghsl.jrc.ec.europa.eu/ghs_pop2023.php",
        license="CC BY 4.0. Schiavina M. et al. (2023): GHS-POP R2023A, European Commission, JRC",
        description="인구조사·주민등록 인구를 위성으로 본 건물 분포에 나눠 실은 모델 추정치(2025년 시점). 남북을 같은 방법으로 "
        "그리므로 군사분계선 양쪽을 나란히 볼 수 있다. 30초 격자(약 0.9 × 0.7 km)를 헥스마다 더해 인구밀도 렌즈를 만든다. "
        "남한 도시 배너와 수확량에는 쓰지 않는다(공식 통계가 있다).",
        used_for=["인구밀도 렌즈(남북 공통)"],
    )

    def fetch(self, force=False):
        for r, c in tiles():
            name = tile_name(r, c)
            self.download(f"{BASE}/{name}.zip", f"{name}.zip", force=force, expect_binary=True)

    def process(self):
        lon0, lat0, lon1, lat1 = MAP_WINDOW
        # Output grid: rows north → south, columns west → east, cell centres at the GHSL grid's own centres.
        files, blocks = [], {}
        for r, c in tiles():
            name = tile_name(r, c)
            files.append(f"{name}.zip")
            with zipfile.ZipFile(self.raw_dir / f"{name}.zip") as z:
                b = z.read(f"{name}.tif")
            tags, geo = read_bigtiff(b)
            if tags[259] != 5 or tags[258] != 64 or tags[339] != 3:
                raise ValueError(f"{name}: expected LZW float64, got compression {tags[259]}, bits {tags[258]}")
            blocks[(r, c)] = (b, tags, geo)
        any_geo = next(iter(blocks.values()))[2]
        px = any_geo["scale"][0]
        top = max(g["tie"][4] for _, _, g in blocks.values())
        left = min(g["tie"][3] for _, _, g in blocks.values())
        row0 = math.floor((top - lat1) / px)
        col0 = math.floor((lon0 - left) / px)
        nrow = math.ceil((lat1 - lat0) / px)
        ncol = math.ceil((lon1 - lon0) / px)
        grid = [[0.0] * ncol for _ in range(nrow)]
        for (r, c), (b, tags, geo) in blocks.items():
            w, h, tw, th = tags[256], tags[257], tags[322], tags[323]
            across = -(-w // tw)
            t_row = round((top - geo["tie"][4]) / px)  # this tile's first row in the mosaic
            t_col = round((geo["tie"][3] - left) / px)
            offs, counts = tags[324], tags[325]
            for k, (o, n) in enumerate(zip(offs, counts)):
                ty, tx = divmod(k, across)
                data = lzw_decode(b[o:o + n])
                vals = struct.unpack(f"<{tw * th}d", data[: tw * th * 8].ljust(tw * th * 8, b"\0"))
                for yy in range(th):
                    gy = t_row + ty * th + yy - row0
                    if ty * th + yy >= h or not 0 <= gy < nrow:
                        continue
                    for xx in range(tw):
                        gx = t_col + tx * tw + xx - col0
                        if tx * tw + xx >= w or not 0 <= gx < ncol:
                            continue
                        v = vals[yy * tw + xx]
                        if v > 0:  # nodata is a large negative number
                            grid[gy][gx] = v
        total = sum(map(sum, grid))
        return {
            "vintage": "GHS-POP R2023A, epoch 2025, 30 arc-second",
            "_files": files,
            # Cell centre of column 0 / row 0 and cell size in degrees (rows go south). Values: people per cell.
            "lon0": left + (col0 + 0.5) * px, "lat0": top - (row0 + 0.5) * px, "px": px,
            "cols": ncol, "rows": [[round(v, 1) for v in row] for row in grid],
            "window_total": round(total),
        }
