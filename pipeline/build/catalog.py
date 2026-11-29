"""sources.json – the Almanac's bibliography, generated from the registry + manifests.

Each source cites only the raw files its latest process() used (interim "files"),
or every manifest entry if it did not say. Korean sources write their SourceInfo in Korean; the Taiwan build's
繁中 overlay (catalog_zh.py) is parked in pipeline/build_tw/, and the remaining English titles and licences get
a Korean overlay in M6 (docs/PORTING_KO.md).
"""

from ..core.fetch import read_manifest
from ..core.store import load_interim_payload, write_web
from ..sources import SOURCES

REQUIRES: list[str] = []
PRODUCES = ["sources.json"]
RUN_LAST = True
CORE = ["kr_boundaries", "kp_boundaries", "srtm15", "worldcover", "natural_earth"]


def build() -> None:
    out = []
    for s in SOURCES:
        try:
            payload = load_interim_payload(s.id)
        except FileNotFoundError:
            payload = {}
        manifest = read_manifest(s.id)
        used = payload.get("files")  # raw files the latest process() said it used, else cite them all
        names = sorted(manifest) if used is None else [f for f in sorted(used) if f in manifest]
        if used is not None and len(names) < len(used):
            print(f"    ! {s.id}: {len(used) - len(names)} used file(s) missing from manifest")
        files = [
            {"file": name, "url": m["url"], "retrieved": m["retrieved"], "sha256": m["sha256"], "bytes": m["bytes"]}
            for name in names
            for m in [manifest[name]]
        ]
        out.append({**s.info.to_dict(), "vintage": payload.get("vintage"), "files": files})
    # The core sources lead (the Almanac lists them in this order and the share image credits the first publishers);
    # the rest keep registry order.
    rank = {sid: i for i, sid in enumerate(CORE)}
    out.sort(key=lambda s: rank.get(s["id"], len(CORE)))
    write_web("sources.json", out)
