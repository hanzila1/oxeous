"""
Fields of the World (FTW) — 2nd Edition (2017–2025) Cloud-Native Client.

Queries the live Fields of the World 2nd Edition global dataset (1.82 billion
2.5 m BoundaryVote field polygons across 2017–2025, CC-BY-4.0) directly from
Source Cooperative via HTTP Range requests on its PMTiles v3 vector archives:
  https://data.source.coop/ftw/global-data-2e/vector/{year}/fields-{year}.pmtiles

Why PMTiles HTTP Range streaming:
  - Zero extra heavy C++/Parquet dependencies (pure Python + httpx + Shapely)
  - Fetches only ~10–60 KB per z13 tile (~250–700 ms) instead of gigabyte files
  - Supports multi-year EUDR 2020 statutory cutoff vs. 2025 field expansion checks
  - Stitches cross-tile polygons cleanly by their official fiboa `id`
"""
from __future__ import annotations

import gzip
import logging
import math
import struct
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional

import httpx
from shapely.geometry import Point as ShpPoint, Polygon, box as shp_box, mapping, shape
from shapely.ops import unary_union
from shapely.validation import make_valid

from .spatial_jurisdiction import compute_geodesic_metrics

logger = logging.getLogger(__name__)

FTW_V2_BASE_URL = "https://data.source.coop/ftw/global-data-2e/vector"
FTW_V2_CATALOG_URL = "https://data.source.coop/ftw/global-data-2e/catalog.json"
FTW_V2_DEFAULT_YEAR = 2025
FTW_V2_BASELINE_YEAR = 2020
FTW_V2_USER_AGENT = "Oxeous-EUDR/2.0 (Z_GIS University of Salzburg; +https://app.oxeous.tech)"

# Per-year cached PMTiles headers, root dirs, leaf dirs, and decoded tiles
_ARCHIVE_LOCK = threading.Lock()
_ARCHIVE_META: dict[int, dict[str, Any]] = {}
_LEAF_CACHE: dict[tuple[int, int, int], list[tuple[int, int, int, int]]] = {}
_TILE_CACHE: dict[tuple[int, int, int, int], list[dict[str, Any]]] = {}
_MAX_TILE_CACHE = 256

_HTTP_CLIENT: Optional[httpx.Client] = None


def _get_client() -> httpx.Client:
    global _HTTP_CLIENT
    if _HTTP_CLIENT is None or _HTTP_CLIENT.is_closed:
        _HTTP_CLIENT = httpx.Client(
            headers={"User-Agent": FTW_V2_USER_AGENT},
            timeout=httpx.Timeout(10.0, connect=5.0),
            follow_redirects=True,
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
        )
    return _HTTP_CLIENT


# ---------------------------------------------------------------------------
# PMTiles v3 Binary Directory & Hilbert Tile ID Decoding
# ---------------------------------------------------------------------------

def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    val = 0
    shift = 0
    n = len(buf)
    while pos < n:
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, pos
        shift += 7
    raise ValueError("Truncated varint in PMTiles/MVT stream")


def _zigzag_decode(v: int) -> int:
    return (v >> 1) ^ -(v & 1)


def _decode_pmtiles_directory(data: bytes) -> list[tuple[int, int, int, int]]:
    pos = 0
    num_entries, pos = _read_varint(data, pos)
    tile_ids: list[int] = []
    last_id = 0
    for _ in range(num_entries):
        delta, pos = _read_varint(data, pos)
        last_id += delta
        tile_ids.append(last_id)

    run_lengths: list[int] = []
    for _ in range(num_entries):
        rl, pos = _read_varint(data, pos)
        run_lengths.append(rl)

    lengths: list[int] = []
    for _ in range(num_entries):
        ln, pos = _read_varint(data, pos)
        lengths.append(ln)

    offsets: list[int] = []
    for i in range(num_entries):
        off, pos = _read_varint(data, pos)
        if off == 0 and i > 0:
            offsets.append(offsets[-1] + lengths[i - 1])
        else:
            offsets.append(off - 1)

    return list(zip(tile_ids, offsets, lengths, run_lengths))


def _zxy_to_tile_id(z: int, x: int, y: int) -> int:
    acc = 0
    for i in range(z):
        acc += (1 << i) * (1 << i)
    n = 1 << z
    d = 0
    s = n >> 1
    tx, ty = x, y
    while s > 0:
        rx = 1 if (tx & s) > 0 else 0
        ry = 1 if (ty & s) > 0 else 0
        d += s * s * ((3 * rx) ^ ry)
        if ry == 0:
            if rx == 1:
                tx = s - 1 - tx
                ty = s - 1 - ty
            tx, ty = ty, tx
        s >>= 1
    return acc + d


def _lonlat_to_tile_xy(lon: float, lat: float, z: int) -> tuple[int, int]:
    lat_clamped = max(-85.05112878, min(85.05112878, lat))
    n = 1 << z
    x = int(math.floor((lon + 180.0) / 360.0 * n))
    lat_rad = math.radians(lat_clamped)
    y = int(math.floor((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n))
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))


def _tile_px_to_lonlat(z: int, x: int, y: int, px: float, py: float, extent: float) -> tuple[float, float]:
    n = float(1 << z)
    lon = ((x + px / extent) / n) * 360.0 - 180.0
    merc_y = math.pi * (1.0 - 2.0 * (y + py / extent) / n)
    lat = math.degrees(math.atan(math.sinh(merc_y)))
    return round(lon, 6), round(lat, 6)


def _find_dir_entry(
    entries: list[tuple[int, int, int, int]],
    tile_id: int,
) -> Optional[tuple[int, int, int, int]]:
    lo, hi = 0, len(entries) - 1
    while lo <= hi:
        mid = (lo + hi) >> 1
        e_tid, off, ln, rl = entries[mid]
        if tile_id < e_tid:
            hi = mid - 1
        elif rl > 0 and tile_id < e_tid + rl:
            return (e_tid, off, ln, rl)
        elif rl == 0 and (mid + 1 == len(entries) or tile_id < entries[mid + 1][0]):
            return (e_tid, off, ln, rl)
        else:
            lo = mid + 1
    return None


def _get_archive_meta(year: int) -> Optional[dict[str, Any]]:
    with _ARCHIVE_LOCK:
        cached = _ARCHIVE_META.get(year)
        if cached is not None:
            return cached

    url = f"{FTW_V2_BASE_URL}/{year}/fields-{year}.pmtiles"
    try:
        client = _get_client()
        r_hdr = client.get(url, headers={"Range": "bytes=0-126"})
        if r_hdr.status_code not in (200, 206) or len(r_hdr.content) < 102:
            logger.warning("FTW 2e %s PMTiles header unavailable (HTTP %s)", year, r_hdr.status_code)
            return None
        b = r_hdr.content
        if b[:7] != b"PMTiles":
            return None
        (
            root_off,
            root_len,
            _meta_off,
            _meta_len,
            leaf_off,
            _leaf_len,
            tile_off,
            _tile_len,
            _,
            _,
            _,
        ) = struct.unpack("<QQQQQQQQQQQ", b[8:96])
        _clustered, int_comp, tile_comp, _tile_type, _min_z, max_z = struct.unpack("<BBBBBB", b[96:102])

        r_root = client.get(url, headers={"Range": f"bytes={root_off}-{root_off + root_len - 1}"})
        if r_root.status_code not in (200, 206):
            return None
        root_raw = gzip.decompress(r_root.content) if int_comp == 2 else r_root.content
        root_dir = _decode_pmtiles_directory(root_raw)

        meta = {
            "url": url,
            "leaf_off": leaf_off,
            "tile_off": tile_off,
            "int_comp": int_comp,
            "tile_comp": tile_comp,
            "max_z": max_z,
            "root_dir": root_dir,
        }
        with _ARCHIVE_LOCK:
            _ARCHIVE_META[year] = meta
        return meta
    except Exception as exc:
        logger.warning("FTW 2e %s archive init skipped: %s", year, exc)
        return None


# ---------------------------------------------------------------------------
# Pure-Python Mapbox Vector Tile (MVT v2) Polygon Decoder
# ---------------------------------------------------------------------------

def _skip_proto_field(buf: bytes, pos: int, wire_type: int) -> int:
    if wire_type == 0:
        _, pos = _read_varint(buf, pos)
        return pos
    if wire_type == 1:
        return pos + 8
    if wire_type == 2:
        ln, pos = _read_varint(buf, pos)
        return pos + ln
    if wire_type == 5:
        return pos + 4
    raise ValueError(f"Unsupported protobuf wire type {wire_type}")


def _decode_mvt_value(buf: bytes, start: int, end: int) -> Any:
    pos = start
    while pos < end:
        tag, pos = _read_varint(buf, pos)
        fn, wt = tag >> 3, tag & 7
        if fn == 1 and wt == 2:  # string_value
            ln, pos = _read_varint(buf, pos)
            return buf[pos : pos + ln].decode("utf-8", errors="replace")
        if fn == 2 and wt == 5:  # float_value
            return struct.unpack("<f", buf[pos : pos + 4])[0]
        if fn == 3 and wt == 1:  # double_value
            return struct.unpack("<d", buf[pos : pos + 8])[0]
        if fn == 4 and wt == 0:  # int_value
            val, pos = _read_varint(buf, pos)
            return val if val < (1 << 63) else val - (1 << 64)
        if fn == 5 and wt == 0:  # uint_value
            val, pos = _read_varint(buf, pos)
            return val
        if fn == 6 and wt == 0:  # sint_value
            val, pos = _read_varint(buf, pos)
            return _zigzag_decode(val)
        if fn == 7 and wt == 0:  # bool_value
            val, pos = _read_varint(buf, pos)
            return bool(val)
        pos = _skip_proto_field(buf, pos, wt)
    return None


def _decode_packed_uint32(buf: bytes, start: int, end: int) -> list[int]:
    out: list[int] = []
    pos = start
    while pos < end:
        v, pos = _read_varint(buf, pos)
        out.append(v)
    return out


def _ring_signed_area_px(ring: list[tuple[int, int]]) -> float:
    area = 0.0
    n = len(ring)
    for i in range(n - 1):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        area += (x1 * y2) - (x2 * y1)
    return 0.5 * area


def _decode_mvt_polygon_geom(
    geom_ints: list[int],
    z: int,
    x: int,
    y: int,
    extent: int,
) -> Optional[Any]:
    """Decode MVT v2 POLYGON command integers into a valid EPSG:4326 Shapely geometry."""
    rings_px: list[list[tuple[int, int]]] = []
    cur_ring: list[tuple[int, int]] = []
    cx, cy = 0, 0
    idx = 0
    n = len(geom_ints)

    while idx < n:
        cmd_int = geom_ints[idx]
        idx += 1
        cmd_id = cmd_int & 0x7
        cmd_cnt = cmd_int >> 3
        if cmd_id == 1:  # MoveTo
            for _ in range(cmd_cnt):
                if idx + 1 >= n:
                    break
                cx += _zigzag_decode(geom_ints[idx])
                cy += _zigzag_decode(geom_ints[idx + 1])
                idx += 2
                if cur_ring:
                    rings_px.append(cur_ring)
                cur_ring = [(cx, cy)]
        elif cmd_id == 2:  # LineTo
            for _ in range(cmd_cnt):
                if idx + 1 >= n:
                    break
                cx += _zigzag_decode(geom_ints[idx])
                cy += _zigzag_decode(geom_ints[idx + 1])
                idx += 2
                cur_ring.append((cx, cy))
        elif cmd_id == 7:  # ClosePath
            if cur_ring:
                if cur_ring[0] != cur_ring[-1]:
                    cur_ring.append(cur_ring[0])
                if len(cur_ring) >= 4:
                    rings_px.append(cur_ring)
                cur_ring = []
        else:
            break

    if cur_ring and len(cur_ring) >= 3:
        if cur_ring[0] != cur_ring[-1]:
            cur_ring.append(cur_ring[0])
        if len(cur_ring) >= 4:
            rings_px.append(cur_ring)

    if not rings_px:
        return None

    # In MVT v2 (screen coords y-down): exterior rings have positive shoelace area,
    # interior holes have negative shoelace area.
    ext_f = float(extent)
    polys: list[Polygon] = []
    cur_ext: Optional[list[tuple[float, float]]] = None
    cur_holes: list[list[tuple[float, float]]] = []

    for rpx in rings_px:
        area_px = _ring_signed_area_px(rpx)
        wgs_ring = [_tile_px_to_lonlat(z, x, y, float(px), float(py), ext_f) for px, py in rpx]
        if wgs_ring[0] != wgs_ring[-1]:
            wgs_ring.append(wgs_ring[0])
        if area_px >= 0 or cur_ext is None:
            if cur_ext is not None:
                try:
                    p = make_valid(Polygon(cur_ext, cur_holes))
                    if not p.is_empty:
                        polys.append(p)
                except Exception:
                    pass
            cur_ext = wgs_ring
            cur_holes = []
        else:
            cur_holes.append(wgs_ring)

    if cur_ext is not None:
        try:
            p = make_valid(Polygon(cur_ext, cur_holes))
            if not p.is_empty:
                polys.append(p)
        except Exception:
            pass

    if not polys:
        return None
    if len(polys) == 1:
        return polys[0]
    try:
        return make_valid(unary_union(polys))
    except Exception:
        return max(polys, key=lambda g: g.area)


def _decode_mvt_fields_layer(pbf: bytes, z: int, x: int, y: int) -> list[dict[str, Any]]:
    """Decode all polygon features from the `fields` layer of an FTW 2e MVT tile."""
    pos = 0
    total = len(pbf)
    features_out: list[dict[str, Any]] = []

    while pos < total:
        tag, pos = _read_varint(pbf, pos)
        fn, wt = tag >> 3, tag & 7
        if fn != 3 or wt != 2:
            pos = _skip_proto_field(pbf, pos, wt)
            continue

        lyr_len, pos = _read_varint(pbf, pos)
        lyr_end = pos + lyr_len
        lpos = pos

        layer_name = ""
        extent = 4096
        keys: list[str] = []
        values: list[Any] = []
        raw_features: list[tuple[int, int]] = []

        while lpos < lyr_end:
            ltag, lpos = _read_varint(pbf, lpos)
            lfn, lwt = ltag >> 3, ltag & 7
            if lfn == 1 and lwt == 2:  # name
                nln, lpos = _read_varint(pbf, lpos)
                layer_name = pbf[lpos : lpos + nln].decode("utf-8", errors="replace")
                lpos += nln
            elif lfn == 2 and lwt == 2:  # features
                fln, lpos = _read_varint(pbf, lpos)
                raw_features.append((lpos, lpos + fln))
                lpos += fln
            elif lfn == 3 and lwt == 2:  # keys
                kln, lpos = _read_varint(pbf, lpos)
                keys.append(pbf[lpos : lpos + kln].decode("utf-8", errors="replace"))
                lpos += kln
            elif lfn == 4 and lwt == 2:  # values
                vln, lpos = _read_varint(pbf, lpos)
                values.append(_decode_mvt_value(pbf, lpos, lpos + vln))
                lpos += vln
            elif lfn == 5 and lwt == 0:  # extent
                extent, lpos = _read_varint(pbf, lpos)
            else:
                lpos = _skip_proto_field(pbf, lpos, lwt)

        pos = lyr_end
        if layer_name != "fields":
            continue

        for f_start, f_end in raw_features:
            fpos = f_start
            feat_id = None
            geom_type = 0
            tag_ints: list[int] = []
            geom_ints: list[int] = []

            while fpos < f_end:
                ftag, fpos = _read_varint(pbf, fpos)
                ffn, fwt = ftag >> 3, ftag & 7
                if ffn == 1 and fwt == 0:
                    feat_id, fpos = _read_varint(pbf, fpos)
                elif ffn == 2 and fwt == 2:
                    tln, fpos = _read_varint(pbf, fpos)
                    tag_ints = _decode_packed_uint32(pbf, fpos, fpos + tln)
                    fpos += tln
                elif ffn == 3 and fwt == 0:
                    geom_type, fpos = _read_varint(pbf, fpos)
                elif ffn == 4 and fwt == 2:
                    gln, fpos = _read_varint(pbf, fpos)
                    geom_ints = _decode_packed_uint32(pbf, fpos, fpos + gln)
                    fpos += gln
                else:
                    fpos = _skip_proto_field(pbf, fpos, fwt)

            if geom_type != 3 or not geom_ints:  # 3 = POLYGON
                continue

            props: dict[str, Any] = {}
            for i in range(0, len(tag_ints) - 1, 2):
                ki, vi = tag_ints[i], tag_ints[i + 1]
                if ki < len(keys) and vi < len(values):
                    props[keys[ki]] = values[vi]

            geom = _decode_mvt_polygon_geom(geom_ints, z, x, y, extent)
            if geom is None or geom.is_empty:
                continue

            pid = str(props.get("id") or feat_id or f"ftw2e_{z}_{x}_{y}_{len(features_out)}")
            features_out.append({
                "id": pid,
                "geometry": geom,
                "score": int(props.get("score") or 0),
                "area_m2": float(props.get("metrics:area") or 0.0),
                "perimeter_m": float(props.get("metrics:perimeter") or 0.0),
                "zone": str(props.get("zone") or ""),
            })

    return features_out


def _fetch_decoded_tile_sync(year: int, z: int, x: int, y: int) -> list[dict[str, Any]]:
    cache_key = (year, z, x, y)
    with _ARCHIVE_LOCK:
        if cache_key in _TILE_CACHE:
            return _TILE_CACHE[cache_key]

    meta = _get_archive_meta(year)
    if meta is None:
        return []

    tile_id = _zxy_to_tile_id(z, x, y)
    entry = _find_dir_entry(meta["root_dir"], tile_id)
    if entry is None:
        return []

    url = meta["url"]
    client = _get_client()
    _, off, ln, rl = entry

    if rl == 0:
        leaf_key = (year, off, ln)
        with _ARCHIVE_LOCK:
            leaf_dir = _LEAF_CACHE.get(leaf_key)
        if leaf_dir is None:
            try:
                r_leaf = client.get(
                    url,
                    headers={"Range": f"bytes={meta['leaf_off'] + off}-{meta['leaf_off'] + off + ln - 1}"},
                )
                if r_leaf.status_code not in (200, 206):
                    return []
                leaf_raw = gzip.decompress(r_leaf.content) if meta["int_comp"] == 2 else r_leaf.content
                leaf_dir = _decode_pmtiles_directory(leaf_raw)
                with _ARCHIVE_LOCK:
                    if len(_LEAF_CACHE) > 256:
                        _LEAF_CACHE.clear()
                    _LEAF_CACHE[leaf_key] = leaf_dir
            except Exception as exc:
                logger.debug("FTW 2e leaf fetch failed (%s): %s", year, exc)
                return []

        entry = _find_dir_entry(leaf_dir, tile_id)
        if entry is None or entry[3] == 0:
            return []
        _, off, ln, rl = entry

    try:
        r_tile = client.get(
            url,
            headers={"Range": f"bytes={meta['tile_off'] + off}-{meta['tile_off'] + off + ln - 1}"},
        )
        if r_tile.status_code not in (200, 206):
            return []
        raw = gzip.decompress(r_tile.content) if meta["tile_comp"] == 2 else r_tile.content
        feats = _decode_mvt_fields_layer(raw, z, x, y)
    except Exception as exc:
        logger.debug("FTW 2e tile %s/%s/%s/%s decode failed: %s", year, z, x, y, exc)
        return []

    with _ARCHIVE_LOCK:
        if len(_TILE_CACHE) >= _MAX_TILE_CACHE:
            # Evict oldest quarter
            for old_k in list(_TILE_CACHE.keys())[: _MAX_TILE_CACHE // 4]:
                _TILE_CACHE.pop(old_k, None)
        _TILE_CACHE[cache_key] = feats
    return feats


# ---------------------------------------------------------------------------
# Public Query API: Bbox Fetch, Stitching & 2020 vs. 2025 EUDR Cross-Check
# ---------------------------------------------------------------------------

def fetch_ftw_v2_fields_in_bbox_sync(
    bbox: tuple[float, float, float, float],
    year: int = FTW_V2_DEFAULT_YEAR,
    max_tiles: int = 4,
) -> list[dict[str, Any]]:
    """
    Fetch and stitch FTW 2nd Edition field polygons intersecting `bbox`
    for a given year (2018–2025). Polygons split across z13 tile edges are
    merged seamlessly by their official fiboa `id`.
    """
    meta = _get_archive_meta(year)
    if meta is None:
        return []

    max_z = int(meta["max_z"])
    min_lng, min_lat, max_lng, max_lat = bbox
    x_min, y_min = _lonlat_to_tile_xy(min_lng, max_lat, max_z)
    x_max, y_max = _lonlat_to_tile_xy(max_lng, min_lat, max_z)

    tile_coords: list[tuple[int, int]] = []
    for tx in range(x_min, x_max + 1):
        for ty in range(y_min, y_max + 1):
            tile_coords.append((tx, ty))
    # Cap tile fan-out so huge polygons stay fast and bounded
    if len(tile_coords) > max_tiles:
        cx_t, cy_t = _lonlat_to_tile_xy((min_lng + max_lng) * 0.5, (min_lat + max_lat) * 0.5, max_z)
        tile_coords.sort(key=lambda t: abs(t[0] - cx_t) + abs(t[1] - cy_t))
        tile_coords = tile_coords[:max_tiles]

    raw_items: list[dict[str, Any]] = []
    if len(tile_coords) == 1:
        tx, ty = tile_coords[0]
        raw_items.extend(_fetch_decoded_tile_sync(year, max_z, tx, ty))
    else:
        with ThreadPoolExecutor(max_workers=min(4, len(tile_coords))) as pool:
            futs = [pool.submit(_fetch_decoded_tile_sync, year, max_z, tx, ty) for tx, ty in tile_coords]
            for fut in futs:
                try:
                    raw_items.extend(fut.result(timeout=12.0))
                except Exception:
                    pass

    if not raw_items:
        return []

    win_poly = shp_box(min_lng, min_lat, max_lng, max_lat)
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in raw_items:
        g = item["geometry"]
        if g.intersects(win_poly):
            grouped[item["id"]].append(item)

    stitched: list[dict[str, Any]] = []
    for pid, parts in grouped.items():
        if len(parts) == 1:
            geom = parts[0]["geometry"]
        else:
            try:
                geom = make_valid(unary_union([p["geometry"] for p in parts]))
            except Exception:
                geom = max((p["geometry"] for p in parts), key=lambda g: g.area)
        if geom.geom_type == "MultiPolygon":
            geom = max(geom.geoms, key=lambda g: g.area)
        elif geom.geom_type == "GeometryCollection":
            polys = [g for g in geom.geoms if g.geom_type == "Polygon"]
            if not polys:
                continue
            geom = max(polys, key=lambda g: g.area)
        if geom.geom_type != "Polygon" or geom.is_empty:
            continue

        ref = parts[0]
        area_m2 = ref["area_m2"]
        if area_m2 <= 0:
            geod = compute_geodesic_metrics(mapping(geom))
            area_ha = round(float(geod.get("geodesic_area_ha", 0.0) or 0.0), 2)
            perim_m = round(float(geod.get("perimeter_m", 0.0) or 0.0), 1)
        else:
            area_ha = round(area_m2 / 10_000.0, 2)
            perim_m = round(ref["perimeter_m"], 1)

        if area_ha < 0.09:  # FTW 2e minimum field area = 900 m²
            continue

        stitched.append({
            "id": pid,
            "geometry": geom,
            "score": ref["score"],
            "area_ha": area_ha,
            "perimeter_m": perim_m,
            "zone": ref["zone"],
            "year": year,
        })

    return stitched


def _polygon_to_wgs84_geojson(poly: Polygon) -> Optional[dict[str, Any]]:
    if poly.is_empty or poly.exterior is None:
        return None
    ring = [[round(float(x), 6), round(float(y), 6)] for x, y in poly.exterior.coords]
    if len(ring) < 4:
        return None
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}


def query_ftw_v2_network_with_2020_baseline_sync(
    bbox: tuple[float, float, float, float],
    target_geometry: Optional[dict[str, Any]] = None,
    max_features: int = 180,
) -> tuple[Optional[dict[str, Any]], dict[str, Any]]:
    """
    Fetch FTW 2nd Edition 2025 field boundaries AND cross-check each parcel against
    FTW 2nd Edition 2020 (EUDR Dec 31, 2020 statutory baseline) in parallel.

    Returns `(geojson_feature_collection | None, temporal_summary)`.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_2025 = pool.submit(fetch_ftw_v2_fields_in_bbox_sync, bbox, FTW_V2_DEFAULT_YEAR, 4)
        fut_2020 = pool.submit(fetch_ftw_v2_fields_in_bbox_sync, bbox, FTW_V2_BASELINE_YEAR, 4)
        fields_2025 = fut_2025.result()
        fields_2020 = fut_2020.result()

    summary: dict[str, Any] = {
        "edition": "FTW 2nd Edition (2017–2025)",
        "method": "BoundaryVote 2.5m (ESA Quarterly Cloudless S2)",
        "license": "CC-BY-4.0",
        "source_url": FTW_V2_CATALOG_URL,
        "fields_2025_count": len(fields_2025),
        "fields_2020_count": len(fields_2020),
        "pre_2020_established_count": 0,
        "post_2020_new_count": 0,
        "pre_2020_established_pct": 0.0,
        "post_2020_expansion_ha": 0.0,
        "used_ftw_v2": False,
    }

    if not fields_2025:
        return None, summary

    # Prioritize parcels nearest/intersecting target_geometry if provided
    target_shp = None
    center_pt = ShpPoint((bbox[0] + bbox[2]) * 0.5, (bbox[1] + bbox[3]) * 0.5)
    if target_geometry:
        try:
            target_shp = make_valid(shape(target_geometry))
            if not target_shp.is_empty:
                center_pt = target_shp.representative_point()
        except Exception:
            target_shp = None

    if len(fields_2025) > max_features:
        fields_2025.sort(
            key=lambda f: (
                0 if (target_shp is not None and f["geometry"].intersects(target_shp)) else 1,
                f["geometry"].centroid.distance(center_pt),
            )
        )
        fields_2025 = fields_2025[:max_features]

    # Spatial index-free fast bbox prefilter for 2020 overlap comparison
    f20_boxes = [(f["geometry"].bounds, f["geometry"]) for f in fields_2020]
    has_2020_coverage = len(fields_2020) > 0

    features: list[dict[str, Any]] = []
    pre_2020_cnt = 0
    post_2020_cnt = 0
    post_2020_ha = 0.0

    for item in fields_2025:
        poly: Polygon = item["geometry"]
        gj = _polygon_to_wgs84_geojson(poly)
        if gj is None:
            continue

        # Check overlap with 2020 EUDR baseline fields
        overlap_2020_ratio = 0.0
        if has_2020_coverage and poly.area > 0:
            bx0, by0, bx1, by1 = poly.bounds
            inter_area = 0.0
            for (c0, cy0, c1, cy1), g20 in f20_boxes:
                if c1 < bx0 or c0 > bx1 or cy1 < by0 or cy0 > by1:
                    continue
                try:
                    inter_area += poly.intersection(g20).area
                except Exception:
                    continue
            overlap_2020_ratio = min(1.0, inter_area / poly.area)

        if has_2020_coverage and overlap_2020_ratio >= 0.25:
            parcel_class = "pre_2020_established_field"
            exists_in_2020 = True
            pre_2020_cnt += 1
        elif has_2020_coverage and overlap_2020_ratio < 0.10:
            parcel_class = "post_2020_new_field"
            exists_in_2020 = False
            post_2020_cnt += 1
            post_2020_ha += item["area_ha"]
        else:
            parcel_class = "cultivated_field"
            exists_in_2020 = overlap_2020_ratio >= 0.10

        features.append({
            "type": "Feature",
            "geometry": gj,
            "properties": {
                "parcel_id": item["id"],
                "area_ha": item["area_ha"],
                "perimeter_m": item["perimeter_m"],
                "score": item["score"],
                "parcel_class": parcel_class,
                "exists_in_2020": exists_in_2020,
                "overlap_2020_pct": round(overlap_2020_ratio * 100.0, 1),
                "ftw_edition": "FTW-2e (2.5m BoundaryVote)",
                "year": FTW_V2_DEFAULT_YEAR,
                "zone": item["zone"],
            },
        })

    if not features:
        return None, summary

    total_n = len(features)
    summary.update({
        "used_ftw_v2": True,
        "returned_features": total_n,
        "pre_2020_established_count": pre_2020_cnt,
        "post_2020_new_count": post_2020_cnt,
        "pre_2020_established_pct": round((pre_2020_cnt / total_n) * 100.0, 1) if total_n else 0.0,
        "post_2020_expansion_ha": round(post_2020_ha, 2),
    })

    fc = {
        "type": "FeatureCollection",
        "properties": summary,
        "features": features,
    }
    return fc, summary


def find_ftw_v2_seed_parcel_sync(
    seed_lng: float,
    seed_lat: float,
    bbox: tuple[float, float, float, float],
    prior_poly: Optional[Polygon] = None,
) -> Optional[dict[str, Any]]:
    """
    Attempt to snap a GPS waypoint or rough polygon directly onto a real
    Fields of the World 2nd Edition (2.5 m BoundaryVote) field polygon.

    Returns None when FTW 2e has no matching field (e.g., shaded tropical coffee/cocoa
    or closed-canopy forestry), allowing seamless fallback to 10 m Sentinel-2 watershed.
    """
    fc, summary = query_ftw_v2_network_with_2020_baseline_sync(
        bbox=bbox,
        target_geometry=mapping(prior_poly) if prior_poly is not None else {"type": "Point", "coordinates": [seed_lng, seed_lat]},
        max_features=160,
    )
    if not fc or not fc.get("features"):
        return None

    seed_pt = ShpPoint(seed_lng, seed_lat)
    best_feat: Optional[dict[str, Any]] = None
    best_score = -1.0

    # ~35m snap tolerance around a dropped GPS pin (handles smartphone GPS drift)
    snap_tol_deg = 35.0 / 111_320.0

    for feat in fc["features"]:
        try:
            f_shp = make_valid(shape(feat["geometry"]))
        except Exception:
            continue
        if f_shp.is_empty or f_shp.geom_type != "Polygon":
            continue

        props = feat["properties"]
        area_ha = float(props.get("area_ha") or 0.0)
        if area_ha < 0.09 or area_ha > 800.0:
            continue

        if prior_poly is not None and not prior_poly.is_empty:
            inter = f_shp.intersection(prior_poly).area
            if inter <= 0:
                continue
            iou = inter / max(1e-12, f_shp.union(prior_poly).area)
            contains_seed = f_shp.contains(seed_pt)
            rank = iou + (0.35 if contains_seed else 0.0)
            if rank > best_score and (iou >= 0.25 or contains_seed):
                best_score = rank
                best_feat = feat
        else:
            if f_shp.contains(seed_pt):
                rank = 100.0 + float(props.get("score") or 50) * 0.01
                if rank > best_score:
                    best_score = rank
                    best_feat = feat
            else:
                dist = f_shp.distance(seed_pt)
                if dist <= snap_tol_deg:
                    rank = 10.0 - (dist / snap_tol_deg) * 5.0 + float(props.get("score") or 50) * 0.01
                    if rank > best_score:
                        best_score = rank
                        best_feat = feat

    if best_feat is None:
        return None

    props = best_feat["properties"]
    raw_score = int(props.get("score") or 75)
    # Map FTW 2e BoundaryVote score (0-100) into Oxeous confidence (0.82-0.98)
    confidence = round(min(0.98, max(0.82, 0.78 + (raw_score / 100.0) * 0.20)), 2)

    return {
        "geometry": best_feat["geometry"],
        "ftw_geojson": fc,
        "confidence": confidence,
        "ftw_parcel_id": props.get("parcel_id"),
        "ftw_score": raw_score,
        "exists_in_2020": props.get("exists_in_2020"),
        "overlap_2020_pct": props.get("overlap_2020_pct"),
        "parcel_class": props.get("parcel_class"),
        "ftw_temporal_summary": summary,
    }
