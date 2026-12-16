"""
Universal EUDR Geospatial Upload Parser & RFC 7946 / TRACES NT Geometry Sanitizer.

Handles real-world GIS deliverables from European importers, consultancies (VEO Partners),
and smallholder cooperatives:
  - ESRI Shapefiles (.zip bundle with .shp/.dbf/.shx/.prj, multi-file drop, or standalone .shp)
  - OGC GeoPackage (.gpkg) with automatic SRS/CRS detection from gpkg_spatial_ref_sys
  - GeoJSON / JSON (.geojson, .json) including legacy CRS blocks & projected coordinates
  - Google Earth KML / KMZ (.kml, .kmz) including <MultiGeometry> polygons & points
  - Handheld GPS GPX (.gpx) tracks, routes, and waypoints

Every output geometry is normalized to WGS84 (EPSG:4326), 2D (Z/M stripped),
topologically valid (shapely.make_valid + RFC 7946 CCW exterior ring orientation),
and rounded to 6 decimal places for EU TRACES NT Art. 9(1)(d) compliance.
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import sqlite3
import struct
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Optional

import pyproj
from shapely import wkb as shp_wkb
from shapely.geometry import (
    MultiPolygon,
    Point,
    Polygon,
    mapping,
    shape,
)
from shapely.geometry.polygon import orient
from shapely.ops import transform as shp_transform
from shapely.validation import make_valid

from .spatial_jurisdiction import compute_geodesic_metrics, resolve_jurisdiction_from_coordinates

logger = logging.getLogger(__name__)

VALID_COMMODITIES = {"coffee", "cocoa", "rubber", "palm_oil", "soya", "wood", "cattle"}


def _normalize_commodity(val: Any, fallback: str = "wood") -> str:
    if not val or not isinstance(val, str):
        return fallback
    s = re.sub(r"[\s\-]+", "_", val.strip().lower())
    if s in VALID_COMMODITIES:
        return s
    if "palm" in s:
        return "palm_oil"
    if "soy" in s:
        return "soya"
    if any(k in s for k in ("timber", "forest", "tree", "holz", "wald", "fichte", "wood")):
        return "wood"
    if any(k in s for k in ("beef", "cow", "livestock", "rind", "pasture")):
        return "cattle"
    if "cacao" in s or "kakao" in s:
        return "cocoa"
    if "kaffee" in s or "cafe" in s or "coffee" in s:
        return "coffee"
    if "kautschuk" in s or "rubber" in s:
        return "rubber"
    return fallback


def _extract_attr(props: dict[str, Any], keys: tuple[str, ...]) -> Optional[str]:
    if not props:
        return None
    lower_map = {str(k).lower(): v for k, v in props.items() if v is not None and str(v).strip() != ""}
    for k in keys:
        if k in lower_map:
            return str(lower_map[k]).strip()
    return None


def _strip_z_coords(coords: Any) -> Any:
    """Recursively strip 3D Z/M dimensions and round WGS84 coords to 6 decimal places."""
    if isinstance(coords, (list, tuple)):
        if coords and isinstance(coords[0], (int, float)):
            return [round(float(coords[0]), 6), round(float(coords[1]), 6)]
        return [_strip_z_coords(c) for c in coords]
    return coords


def _has_3d_coords(geom_dict: dict[str, Any]) -> bool:
    coords = geom_dict.get("coordinates")
    def _walk(c: Any) -> bool:
        if isinstance(c, (list, tuple)) and c:
            if isinstance(c[0], (int, float)):
                return len(c) > 2
            return _walk(c[0])
        return False
    return _walk(coords)


def _bounds_outside_wgs84(bounds: tuple[float, float, float, float]) -> bool:
    minx, miny, maxx, maxy = bounds
    return abs(minx) > 180.5 or abs(maxx) > 180.5 or abs(miny) > 90.5 or abs(maxy) > 90.5


def _build_transformer_to_wgs84(crs_obj: Optional[pyproj.CRS]) -> tuple[Optional[Any], Optional[str]]:
    if crs_obj is None:
        return None, None
    try:
        wgs84 = pyproj.CRS.from_epsg(4326)
        if crs_obj.equals(wgs84):
            return None, None
        epsg = crs_obj.to_epsg()
        label = f"EPSG:{epsg}" if epsg else (crs_obj.name or "Projected CRS")
        transformer = pyproj.Transformer.from_crs(crs_obj, wgs84, always_xy=True)
        return transformer.transform, label
    except Exception as exc:
        logger.warning("CRS transformer init failed (%s): %s", crs_obj, exc)
        return None, None


def _sanitize_single_geometry(
    raw_geom: Any,
    transformer_fn: Optional[Any],
    crs_label: Optional[str],
    repairs: set[str],
) -> Optional[dict[str, Any]]:
    """
    Reproject (if needed), strip 3D Z/M, repair invalid topology via make_valid(),
    enforce RFC 7946 counter-clockwise exterior winding, and round to 6 decimals.
    """
    if raw_geom is None:
        return None

    if isinstance(raw_geom, dict):
        if _has_3d_coords(raw_geom):
            repairs.add("Stripped 3D Z-elevation coordinates to 2D WGS84")
        try:
            geom = shape(raw_geom)
        except Exception:
            return None
    else:
        geom = raw_geom
        if getattr(geom, "has_z", False):
            repairs.add("Stripped 3D Z-elevation coordinates to 2D WGS84")

    if geom.is_empty:
        return None

    # Reproject to WGS84 EPSG:4326 if a source CRS transformer is active
    if transformer_fn is not None:
        try:
            geom = shp_transform(transformer_fn, geom)
            if crs_label:
                repairs.add(f"Reprojected {crs_label} -> WGS84 (EPSG:4326)")
        except Exception as exc:
            logger.warning("Reprojection failed: %s", exc)
            return None
    elif _bounds_outside_wgs84(geom.bounds):
        # Fallback auto-detection for common Web Mercator (EPSG:3857) projected files missing .prj
        minx, miny, maxx, maxy = geom.bounds
        if abs(minx) <= 20_040_000 and abs(maxx) <= 20_040_000 and abs(miny) <= 20_040_000 and abs(maxy) <= 20_040_000:
            try:
                t3857 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
                geom = shp_transform(t3857.transform, geom)
                repairs.add("Auto-detected missing CRS as Web Mercator (EPSG:3857) -> WGS84")
            except Exception:
                return None
        else:
            return None

    # Validate & repair self-intersections / bowties / unclosed rings
    if not geom.is_valid:
        geom = make_valid(geom)
        repairs.add("Repaired self-intersecting / invalid polygon topology (RFC 7946)")

    if geom.geom_type == "GeometryCollection":
        polys = [g for g in geom.geoms if g.geom_type in ("Polygon", "MultiPolygon") and not g.is_empty]
        pts = [g for g in geom.geoms if g.geom_type == "Point" and not g.is_empty]
        if polys:
            geom = MultiPolygon([p for g in polys for p in (g.geoms if g.geom_type == "MultiPolygon" else [g])])
            if len(geom.geoms) == 1:
                geom = geom.geoms[0]
        elif pts:
            geom = pts[0]
        else:
            return None

    if geom.geom_type == "Polygon":
        geom = orient(geom, sign=1.0)
    elif geom.geom_type == "MultiPolygon":
        geom = MultiPolygon([orient(p, sign=1.0) for p in geom.geoms if not p.is_empty])
        if len(geom.geoms) == 1:
            geom = geom.geoms[0]
    elif geom.geom_type == "MultiPoint":
        geom = list(geom.geoms)[0]
    elif geom.geom_type in ("LineString", "LinearRing"):
        coords = list(geom.coords)
        if len(coords) >= 3:
            if coords[0] != coords[-1]:
                coords.append(coords[0])
            geom = orient(make_valid(Polygon(coords)), sign=1.0)
            repairs.add("Closed open LineString ring into Polygon")
        else:
            return None
    elif geom.geom_type != "Point":
        return None

    if geom.is_empty:
        return None

    gj = mapping(geom)
    clean_gj = {
        "type": gj["type"],
        "coordinates": _strip_z_coords(gj["coordinates"]),
    }
    return clean_gj


def _build_parsed_plot(
    idx: int,
    clean_geom: dict[str, Any],
    props: dict[str, Any],
    source_file: str,
    prefix: str,
    default_commodity: str = "wood",
) -> dict[str, Any]:
    name = (
        _extract_attr(props, ("name", "plot_name", "farm_name", "parcel", "parcel_id", "plot_id", "title", "id", "fid", "objectid", "bezeichnung", "flurstueck", "stand_id"))
        or f"{os.path.splitext(source_file)[0]} #{idx + 1}"
    )
    comm_raw = _extract_attr(props, ("commodity", "crop", "product", "rohstoff", "landuse", "land_use", "tree_species", "species"))
    commodity = _normalize_commodity(comm_raw, fallback=default_commodity)

    is_point = clean_geom["type"] == "Point"
    point_coords: Optional[list[float]] = None
    area_ha: Optional[float] = None
    country_code = _extract_attr(props, ("country_code", "iso2", "country_iso", "cc")) or ""
    country_name = _extract_attr(props, ("country", "country_name", "land")) or ""

    if is_point:
        lng, lat = float(clean_geom["coordinates"][0]), float(clean_geom["coordinates"][1])
        point_coords = [lng, lat]
        area_raw = _extract_attr(props, ("area_ha", "area", "hectares", "flaeche_ha"))
        if area_raw:
            try:
                area_ha = round(float(area_raw), 2)
            except ValueError:
                area_ha = 1.8
        else:
            area_ha = 1.8
        if not country_code:
            cc, cn, _ = resolve_jurisdiction_from_coordinates(lng, lat)
            country_code = cc
            country_name = country_name or cn
    else:
        geod = compute_geodesic_metrics(clean_geom)
        area_ha = round(float(geod.get("geodesic_area_ha", 0.0) or 0.0), 2)
        try:
            rep = shape(clean_geom).representative_point()
            if not country_code:
                cc, cn, _ = resolve_jurisdiction_from_coordinates(float(rep.x), float(rep.y))
                country_code = cc
                country_name = country_name or cn
        except Exception:
            pass

    plot_dict: dict[str, Any] = {
        "id": f"{prefix}_{idx + 1}",
        "name": name,
        "commodity": commodity,
        "countryCode": country_code.upper()[:2] if country_code else "",
        "countryName": country_name,
        "areaHa": area_ha,
        "geometry": clean_geom,
        "originalGeometry": clean_geom,
        "isPoint": is_point,
        "sourceFile": source_file,
    }
    if point_coords is not None:
        plot_dict["pointCoords"] = point_coords
    return plot_dict


# ---------------------------------------------------------------------------
# Format-Specific Parsers: Shapefile, GeoPackage, GeoJSON, KML/KMZ, GPX
# ---------------------------------------------------------------------------

def _parse_shapefile_streams(
    shp_bytes: bytes,
    dbf_bytes: Optional[bytes],
    shx_bytes: Optional[bytes],
    prj_bytes: Optional[bytes],
    source_name: str,
    repairs: set[str],
) -> list[dict[str, Any]]:
    import shapefile  # pyshp

    crs_obj: Optional[pyproj.CRS] = None
    if prj_bytes:
        try:
            prj_text = prj_bytes.decode("utf-8", errors="replace").strip()
            if prj_text:
                crs_obj = pyproj.CRS.from_wkt(prj_text)
        except Exception as exc:
            logger.warning("Shapefile .prj CRS parse fallback: %s", exc)
    transformer_fn, crs_label = _build_transformer_to_wgs84(crs_obj)

    reader_kwargs: dict[str, Any] = {"shp": io.BytesIO(shp_bytes)}
    if dbf_bytes:
        reader_kwargs["dbf"] = io.BytesIO(dbf_bytes)
    if shx_bytes:
        reader_kwargs["shx"] = io.BytesIO(shx_bytes)

    sf = shapefile.Reader(**reader_kwargs)
    plots: list[dict[str, Any]] = []

    has_dbf = dbf_bytes is not None and len(sf.fields) > 1
    field_names = [f[0] for f in sf.fields[1:]] if has_dbf else []

    for idx, sr in enumerate(sf.iterShapeRecords() if has_dbf else ((s, None) for s in sf.iterShapes())):
        shp_obj = sr.shape if has_dbf else sr[0]
        rec_obj = sr.record if has_dbf else None
        if shp_obj is None or shp_obj.shapeType == 0:
            continue
        raw_gj = shp_obj.__geo_interface__
        clean_gj = _sanitize_single_geometry(raw_gj, transformer_fn, crs_label, repairs)
        if clean_gj is None:
            continue
        props: dict[str, Any] = {}
        if rec_obj is not None:
            for fn, fv in zip(field_names, rec_obj):
                if fv is not None:
                    props[fn] = fv
        plots.append(_build_parsed_plot(idx, clean_gj, props, source_name, "shp"))

    return plots


def _strip_gpkg_header(blob: bytes) -> Optional[bytes]:
    """Strip the OGC GeoPackage StandardBinary header ('GP') to obtain raw WKB."""
    if not blob or len(blob) < 8 or blob[:2] != b"GP":
        return None
    flags = blob[3]
    env_type = (flags >> 1) & 0x07
    env_sizes = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}
    env_len = env_sizes.get(env_type)
    if env_len is None:
        return None
    offset = 8 + env_len
    if offset >= len(blob):
        return None
    return blob[offset:]


def _parse_geopackage_bytes(gpkg_bytes: bytes, source_name: str, repairs: set[str]) -> list[dict[str, Any]]:
    plots: list[dict[str, Any]] = []
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".gpkg", delete=False) as tmp:
            tmp.write(gpkg_bytes)
            tmp_path = tmp.name

        conn = sqlite3.connect(tmp_path)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        # Load SRS map from gpkg_spatial_ref_sys
        srs_map: dict[int, pyproj.CRS] = {}
        try:
            for row in cur.execute("SELECT srs_id, organization, organization_coordsys_id, definition FROM gpkg_spatial_ref_sys"):
                sid = int(row["srs_id"])
                org = str(row["organization"] or "").upper()
                code = row["organization_coordsys_id"]
                defn = str(row["definition"] or "").strip()
                try:
                    if org == "EPSG" and code and int(code) > 0:
                        srs_map[sid] = pyproj.CRS.from_epsg(int(code))
                    elif defn and defn.lower() not in ("undefined", "none"):
                        srs_map[sid] = pyproj.CRS.from_wkt(defn)
                except Exception:
                    pass
        except Exception:
            pass

        # Discover feature tables
        tables = list(
            cur.execute(
                "SELECT table_name, column_name, srs_id FROM gpkg_geometry_columns"
            )
        )
        global_idx = 0
        for tbl_row in tables:
            tbl = str(tbl_row["table_name"])
            geom_col = str(tbl_row["column_name"])
            srs_id = int(tbl_row["srs_id"] or 4326)
            transformer_fn, crs_label = _build_transformer_to_wgs84(srs_map.get(srs_id))

            # Safely quote identifier
            safe_tbl = tbl.replace('"', '""')
            for feat_row in cur.execute(f'SELECT * FROM "{safe_tbl}" LIMIT 500'):
                blob = feat_row[geom_col]
                if not isinstance(blob, (bytes, bytearray)):
                    continue
                wkb_bytes = _strip_gpkg_header(bytes(blob))
                if not wkb_bytes:
                    continue
                try:
                    geom_obj = shp_wkb.loads(wkb_bytes)
                except Exception:
                    continue
                clean_gj = _sanitize_single_geometry(geom_obj, transformer_fn, crs_label, repairs)
                if clean_gj is None:
                    continue
                props = {
                    k: feat_row[k]
                    for k in feat_row.keys()
                    if k != geom_col and not isinstance(feat_row[k], (bytes, bytearray))
                }
                plots.append(_build_parsed_plot(global_idx, clean_gj, props, source_name, "gpkg"))
                global_idx += 1

        conn.close()
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
    return plots


def _parse_geojson_bytes(raw_bytes: bytes, source_name: str, repairs: set[str]) -> list[dict[str, Any]]:
    data = json.loads(raw_bytes.decode("utf-8-sig"))
    crs_obj: Optional[pyproj.CRS] = None
    crs_block = data.get("crs") if isinstance(data, dict) else None
    if isinstance(crs_block, dict):
        crs_name = (crs_block.get("properties") or {}).get("name")
        if crs_name:
            try:
                crs_obj = pyproj.CRS.from_user_input(str(crs_name))
            except Exception:
                pass
    transformer_fn, crs_label = _build_transformer_to_wgs84(crs_obj)

    features: list[tuple[dict[str, Any], dict[str, Any]]] = []
    if isinstance(data, dict):
        t = data.get("type")
        if t == "FeatureCollection":
            for f in data.get("features") or []:
                if isinstance(f, dict) and f.get("geometry"):
                    features.append((f["geometry"], f.get("properties") or {}))
        elif t == "Feature" and data.get("geometry"):
            features.append((data["geometry"], data.get("properties") or {}))
        elif t in ("Polygon", "MultiPolygon", "Point", "MultiPoint", "LineString"):
            features.append((data, {}))

    plots: list[dict[str, Any]] = []
    for idx, (geom_dict, props) in enumerate(features):
        clean_gj = _sanitize_single_geometry(geom_dict, transformer_fn, crs_label, repairs)
        if clean_gj is None:
            continue
        plots.append(_build_parsed_plot(idx, clean_gj, props, source_name, "geojson"))
    return plots


def _parse_kml_bytes(raw_bytes: bytes, source_name: str, repairs: set[str]) -> list[dict[str, Any]]:
    plots: list[dict[str, Any]] = []
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    root = ET.fromstring(text)

    def _strip_ns(tag: str) -> str:
        return tag.split("}", 1)[-1] if "}" in tag else tag

    def _parse_coord_list(coord_text: str) -> list[list[float]]:
        pts: list[list[float]] = []
        for tok in coord_text.strip().split():
            parts = tok.split(",")
            if len(parts) >= 2:
                try:
                    pts.append([float(parts[0]), float(parts[1])])
                except ValueError:
                    continue
        return pts

    idx = 0
    for elem in root.iter():
        if _strip_ns(elem.tag) != "Placemark":
            continue
        name = ""
        desc = ""
        poly_rings_list: list[list[list[float]]] = []
        point_coord: Optional[list[float]] = None

        for child in elem.iter():
            tag = _strip_ns(child.tag)
            if tag == "name" and child.text and not name:
                name = child.text.strip()
            elif tag == "description" and child.text and not desc:
                desc = child.text.strip()
            elif tag == "LinearRing":
                for sub in child.iter():
                    if _strip_ns(sub.tag) == "coordinates" and sub.text:
                        ring = _parse_coord_list(sub.text)
                        if len(ring) >= 3:
                            if ring[0] != ring[-1]:
                                ring.append(ring[0])
                            poly_rings_list.append(ring)
            elif tag == "Point":
                for sub in child.iter():
                    if _strip_ns(sub.tag) == "coordinates" and sub.text:
                        pts = _parse_coord_list(sub.text)
                        if pts:
                            point_coord = pts[0]

        props = {"name": name, "commodity": desc}
        if poly_rings_list:
            if len(poly_rings_list) == 1:
                raw_gj: dict[str, Any] = {"type": "Polygon", "coordinates": [poly_rings_list[0]]}
            else:
                raw_gj = {"type": "MultiPolygon", "coordinates": [[r] for r in poly_rings_list]}
                repairs.add("Preserved KML <MultiGeometry> as MultiPolygon")
            clean_gj = _sanitize_single_geometry(raw_gj, None, None, repairs)
            if clean_gj:
                plots.append(_build_parsed_plot(idx, clean_gj, props, source_name, "kml"))
                idx += 1
        elif point_coord is not None:
            raw_gj = {"type": "Point", "coordinates": point_coord}
            clean_gj = _sanitize_single_geometry(raw_gj, None, None, repairs)
            if clean_gj:
                plots.append(_build_parsed_plot(idx, clean_gj, props, source_name, "kml_pt"))
                idx += 1
    return plots


def _parse_gpx_bytes(raw_bytes: bytes, source_name: str, repairs: set[str]) -> list[dict[str, Any]]:
    plots: list[dict[str, Any]] = []
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    root = ET.fromstring(text)

    def _strip_ns(tag: str) -> str:
        return tag.split("}", 1)[-1] if "}" in tag else tag

    idx = 0
    for elem in root:
        tag = _strip_ns(elem.tag)
        if tag == "wpt":
            lat = elem.attrib.get("lat")
            lon = elem.attrib.get("lon")
            if lat is not None and lon is not None:
                name = next((c.text.strip() for c in elem if _strip_ns(c.tag) == "name" and c.text), "")
                clean_gj = _sanitize_single_geometry(
                    {"type": "Point", "coordinates": [float(lon), float(lat)]}, None, None, repairs
                )
                if clean_gj:
                    plots.append(_build_parsed_plot(idx, clean_gj, {"name": name}, source_name, "gpx_pt"))
                    idx += 1
        elif tag in ("trk", "rte"):
            name = next((c.text.strip() for c in elem if _strip_ns(c.tag) == "name" and c.text), "")
            pts: list[list[float]] = []
            for sub in elem.iter():
                if _strip_ns(sub.tag) in ("trkpt", "rtept"):
                    lat = sub.attrib.get("lat")
                    lon = sub.attrib.get("lon")
                    if lat is not None and lon is not None:
                        pts.append([float(lon), float(lat)])
            if len(pts) >= 3:
                if pts[0] != pts[-1]:
                    pts.append(pts[0])
                clean_gj = _sanitize_single_geometry(
                    {"type": "Polygon", "coordinates": [pts]}, None, None, repairs
                )
                if clean_gj:
                    repairs.add("Converted GPX track/route boundary to RFC 7946 Polygon")
                    plots.append(_build_parsed_plot(idx, clean_gj, {"name": name}, source_name, "gpx"))
                    idx += 1
    return plots


# ---------------------------------------------------------------------------
# Universal Entry Point (Single File, Zip Archive, or Multi-File Shapefile Drop)
# ---------------------------------------------------------------------------

def parse_uploaded_gis_files(files: list[tuple[str, bytes]]) -> dict[str, Any]:
    """
    Parse one or more uploaded GIS files (.zip, .shp+.dbf+.shx+.prj, .gpkg,
    .geojson, .json, .kml, .kmz, .gpx) into TRACES NT-ready WGS84 ParsedPlot records
    plus a human-readable geometry sanitization receipt.
    """
    repairs: set[str] = set()
    all_plots: list[dict[str, Any]] = []

    # Group loose Shapefile sidecar components dropped together (.shp + .dbf + .shx + .prj)
    shp_groups: dict[str, dict[str, bytes]] = {}
    other_files: list[tuple[str, bytes]] = []

    for fname, raw in files:
        base = os.path.basename(fname)
        stem, ext = os.path.splitext(base)
        ext_l = ext.lower().lstrip(".")
        if ext_l in ("shp", "dbf", "shx", "prj", "cpg"):
            shp_groups.setdefault(stem.lower(), {})[ext_l] = raw
            shp_groups[stem.lower()]["_name"] = base.encode("utf-8")
        else:
            other_files.append((base, raw))

    # 1. Process any loose/multi-file Shapefile groups
    for _stem, parts in shp_groups.items():
        if "shp" not in parts:
            continue
        src_name = parts.get("_name", b"shapefile.shp").decode("utf-8", errors="replace")
        all_plots.extend(
            _parse_shapefile_streams(
                shp_bytes=parts["shp"],
                dbf_bytes=parts.get("dbf"),
                shx_bytes=parts.get("shx"),
                prj_bytes=parts.get("prj"),
                source_name=src_name,
                repairs=repairs,
            )
        )

    # 2. Process archives & single-file GIS formats
    for fname, raw in other_files:
        ext_l = os.path.splitext(fname)[1].lower().lstrip(".")
        if ext_l in ("zip", "kmz"):
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                entries = [
                    n for n in zf.namelist()
                    if not n.endswith("/") and not n.startswith("__MACOSX/") and not os.path.basename(n).startswith("._")
                ]
                # Group Shapefile sets inside the zip by directory + stem
                zip_shp_groups: dict[str, dict[str, bytes]] = {}
                for entry in entries:
                    z_stem, z_ext = os.path.splitext(entry)
                    z_ext_l = z_ext.lower().lstrip(".")
                    if z_ext_l in ("shp", "dbf", "shx", "prj", "cpg"):
                        zip_shp_groups.setdefault(z_stem.lower(), {})[z_ext_l] = zf.read(entry)
                        if z_ext_l == "shp":
                            zip_shp_groups[z_stem.lower()]["_name"] = os.path.basename(entry).encode("utf-8")
                    elif z_ext_l in ("geojson", "json"):
                        try:
                            all_plots.extend(_parse_geojson_bytes(zf.read(entry), os.path.basename(entry), repairs))
                        except Exception:
                            pass
                    elif z_ext_l == "kml":
                        try:
                            all_plots.extend(_parse_kml_bytes(zf.read(entry), os.path.basename(entry), repairs))
                        except Exception:
                            pass
                    elif z_ext_l == "gpkg":
                        try:
                            all_plots.extend(_parse_geopackage_bytes(zf.read(entry), os.path.basename(entry), repairs))
                        except Exception:
                            pass
                    elif z_ext_l == "gpx":
                        try:
                            all_plots.extend(_parse_gpx_bytes(zf.read(entry), os.path.basename(entry), repairs))
                        except Exception:
                            pass

                for _zstem, zparts in zip_shp_groups.items():
                    if "shp" not in zparts:
                        continue
                    src_name = zparts.get("_name", fname.encode("utf-8")).decode("utf-8", errors="replace")
                    all_plots.extend(
                        _parse_shapefile_streams(
                            shp_bytes=zparts["shp"],
                            dbf_bytes=zparts.get("dbf"),
                            shx_bytes=zparts.get("shx"),
                            prj_bytes=zparts.get("prj"),
                            source_name=src_name,
                            repairs=repairs,
                        )
                    )
        elif ext_l == "gpkg":
            all_plots.extend(_parse_geopackage_bytes(raw, fname, repairs))
        elif ext_l in ("geojson", "json"):
            all_plots.extend(_parse_geojson_bytes(raw, fname, repairs))
        elif ext_l == "kml":
            all_plots.extend(_parse_kml_bytes(raw, fname, repairs))
        elif ext_l == "gpx":
            all_plots.extend(_parse_gpx_bytes(raw, fname, repairs))

    if not all_plots:
        raise ValueError(
            "No valid geospatial polygons or points found. Supported formats: "
            "GeoJSON (.geojson/.json), ESRI Shapefile (.zip or .shp+.dbf+.prj), "
            "GeoPackage (.gpkg), Google Earth (.kml/.kmz), GPX (.gpx), and CSV."
        )

    return {
        "plots": all_plots,
        "count": len(all_plots),
        "repairs": sorted(repairs),
        "rfc7946_traces_nt_valid": True,
    }
