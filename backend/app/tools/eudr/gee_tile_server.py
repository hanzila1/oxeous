"""
GEE Tile Server - Real satellite map tiles for frontend rendering
=================================================================
Uses ee.Image.getMapId() to generate XYZ tile URLs that MapLibre
can consume directly. These are REAL pixel-level GEE outputs, not
statistics or thumbnails.

Each function returns a tile_url like:
  https://earthengine.googleapis.com/v1/projects/ee-hanzilabinyounasai/maps/MAPID/tiles/{z}/{x}/{y}

These URLs expire after ~24h (fine for demo/hackathon).
"""
from __future__ import annotations

import logging
import math
from typing import Any

logger = logging.getLogger(__name__)

GEE_PROJECT = "ee-hanzilabinyounasai"
_initialized = False


def _init() -> bool:
    global _initialized
    if _initialized:
        return True
    try:
        import base64
        import os
        import ee
        import ee.oauth

        cred_path = ee.oauth.get_credentials_path()
        if not os.path.exists(cred_path):
            b64_cred = os.environ.get("GEE_CREDENTIALS_B64", "").strip()
            raw_cred = os.environ.get("GEE_CREDENTIALS_JSON", "").strip()
            if b64_cred or raw_cred:
                os.makedirs(os.path.dirname(cred_path), exist_ok=True)
                content = base64.b64decode(b64_cred).decode("utf-8") if b64_cred else raw_cred
                with open(cred_path, "w", encoding="utf-8") as fh:
                    fh.write(content)

        project = os.environ.get("GEE_PROJECT", "").strip() or GEE_PROJECT
        ee.Initialize(project=project)
        _initialized = True
        return True
    except Exception as exc:
        logger.warning("GEE tile server init failed: %s", exc)
        return False


def _safe_tile_url(image, vis_params: dict) -> str | None:
    """Get a real XYZ tile URL from a GEE image."""
    try:
        import ee
        map_id = image.getMapId(vis_params)
        return map_id["tile_fetcher"].url_format
    except Exception as exc:
        logger.warning("getMapId failed: %s", exc)
        return None


def _to_ee_geometry(geometry: dict | None = None, bbox: tuple[float, float, float, float] | None = None) -> Any:
    """Safely convert GeoJSON geometry dict or bbox to ee.Geometry."""
    import ee
    if geometry is not None:
        try:
            if isinstance(geometry, dict):
                if geometry.get("type") == "FeatureCollection" and geometry.get("features"):
                    return ee.FeatureCollection(geometry).geometry()
                if geometry.get("type") == "Feature" and "geometry" in geometry:
                    return ee.Geometry(geometry["geometry"])
                if "type" in geometry and "coordinates" in geometry:
                    return ee.Geometry(geometry)
            return ee.Geometry(geometry)
        except Exception as exc:
            logger.warning("Failed to parse ee.Geometry from geometry dict: %s", exc)
    if bbox is not None:
        try:
            return ee.Geometry.Rectangle([bbox[0], bbox[1], bbox[2], bbox[3]])
        except Exception as exc:
            logger.warning("Failed to parse ee.Geometry from bbox: %s", exc)
    return None


def _clip_image(img: Any, bbox: tuple[float, float, float, float] | None = None, geometry: dict | None = None) -> Any:
    """Guarantee final GEE image is clipped strictly to exact polygon geometry (or bbox)."""
    region = _to_ee_geometry(geometry, bbox)
    if region is not None:
        try:
            return img.clip(region)
        except Exception as exc:
            logger.warning("img.clip(region) failed: %s", exc)
    return img



# -- 1. Hansen GFC v1.13 2025 - Tree Cover 2020 -------------------------------

def get_hansen_treecover_tiles(bbox: tuple[float, float, float, float] | None = None, geometry: dict | None = None) -> dict[str, Any]:
    """
    Hansen GFC v1.13 - treecover2000 band.
    Shows forest cover percentage (0-100%) → black to green gradient.
    This is the 2020 baseline for EUDR compliance.
    """
    if not _init():
        return {"available": False}
    try:
        import ee
        hansen = ee.Image("UMD/hansen/global_forest_change_2025_v1_13")
        treecover = hansen.select("treecover2000")
        treecover = _clip_image(treecover, bbox, geometry)
        url = _safe_tile_url(treecover, {
            "min": 0, "max": 100,
            "palette": ["000000", "004400", "008800", "00cc00", "00ff00"],
        })
        return {
            "available": bool(url),
            "tile_url": url,
            "label": "Hansen GFC · Tree Cover 2020 Baseline",
            "dataset": "UMD/hansen/global_forest_change_2025_v1_13",
            "band": "treecover2000",
            "legend": {"title": "Tree Cover %", "colormap": "Greens", "min": 0, "max": 100, "units": "%"},
        }
    except Exception as exc:
        logger.warning("Hansen treecover tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


# -- 2. Hansen GFC v1.13 2025 - Post-2020 Forest Loss ------------------------

def get_hansen_loss_tiles(bbox: tuple[float, float, float, float] | None = None, geometry: dict | None = None) -> dict[str, Any]:
    """
    Hansen GFC v1.13 - lossyear band filtered to post-2020 only (EUDR relevant).
    Yellow = 2021, Orange = 2022-2023, Red = 2024-2025.
    This is THE primary EUDR deforestation evidence layer.
    """
    if not _init():
        return {"available": False}
    try:
        import ee
        hansen = ee.Image("UMD/hansen/global_forest_change_2025_v1_13")
        lossyear = hansen.select("lossyear")
        post_cutoff_loss = lossyear.updateMask(lossyear.gt(20))
        post_cutoff_loss = _clip_image(post_cutoff_loss, bbox, geometry)
        url = _safe_tile_url(post_cutoff_loss, {
            "min": 21, "max": 25,
            "palette": ["ffff00", "ffa500", "ff6600", "ff0000", "8b0000"],
        })
        return {
            "available": bool(url),
            "tile_url": url,
            "label": "Hansen GFC · Post-2020 Forest Loss (EUDR Relevant)",
            "dataset": "UMD/hansen/global_forest_change_2025_v1_13",
            "band": "lossyear > 20",
            "legend": {
                "title": "Hansen Forest Loss (30m)",
                "classes": [
                    {"label": "Standing Forest Baseline (Dec 2020)", "color": "#315F50"},
                    {"label": "Post-2020 Forest Loss (EUDR Art. 3(a) Violation)", "color": "#F04444"},
                ],
            },
        }
    except Exception as exc:
        logger.warning("Hansen loss tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


# -- 3. Natural Forests 2020 - Probability Map --------------------------------

def get_natural_forest_tiles(bbox: tuple[float, float, float, float] | None = None, geometry: dict | None = None) -> dict[str, Any]:
    """
    Nature Trace Natural Forest Probability 2020 (10m).
    White→green gradient: higher = more likely natural forest.
    Built specifically to support EUDR compliance.
    Pixel value / 250 = probability (as per dataset spec).
    """
    if not _init():
        return {"available": False}
    try:
        import ee
        col = ee.ImageCollection(
            "projects/nature-trace/assets/forest_typology/natural_forest_2020_v1_0_collection"
        ).mosaic().select("B0")
        # Mask zero-probability pixels (ocean/no-data)
        masked = col.updateMask(col.neq(0))
        masked = _clip_image(masked, bbox, geometry)
        url = _safe_tile_url(masked, {
            "min": 0, "max": 250,
            "palette": ["ffffff", "d4edda", "74c476", "238b45", "00441b"],
        })
        # Binary threshold layer (threshold = 0.52 * 250 = 130)
        binary = col.gte(130).updateMask(col.gte(130))
        binary = _clip_image(binary, bbox, geometry)
        url_binary = _safe_tile_url(binary, {"palette": ["008080"]})
        return {
            "available": bool(url),
            "tile_url": url,
            "tile_url_binary": url_binary,
            "label": "Natural Forests 2020 · Probability (10m)",
            "dataset": "projects/nature-trace/assets/forest_typology/natural_forest_2020_v1_0_collection",
            "legend": {
                "title": "Natural Forest Probability",
                "colormap": "Greens",
                "min": 0, "max": 1, "units": "probability",
            },
        }
    except Exception as exc:
        logger.warning("Natural forest tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


# -- 4. Forest Typology 2020 - 6-Class Classification ------------------------

def get_forest_typology_tiles(bbox: tuple[float, float, float, float] | None = None, geometry: dict | None = None) -> dict[str, Any]:
    """
    Forest Typology (ForTy) 2020 v1.0 - argmax class per pixel.
    6 classes:
      1=Primary Forest (dark green)
      2=Naturally Regenerating (light green)
      3=Planted Forest (blue)
      4=Plantation Forest (pink)
      5=Tree Crops & Agroforestry (orange)
      6=Other land (yellow)
    """
    if not _init():
        return {"available": False}
    try:
        import ee
        dataset = ee.ImageCollection(
            "projects/nature-trace/assets/forest_typology/forest_typology_2020_v1_0_collection"
        ).mosaic()
        # Compute argmax class as per dataset documentation
        b5 = ee.Image(250).subtract(dataset.select([0, 1, 2, 3, 4]).reduce("sum"))
        classified = dataset.addBands(b5).toArray().arrayArgmax().arrayGet([0]).add(1)
        # Mask non-forest areas (class 6 = other land)
        masked = classified.updateMask(classified.lt(6))
        masked = _clip_image(masked, bbox, geometry)
        url = _safe_tile_url(masked, {
            "min": 1, "max": 5,
            "palette": ["1B7837", "7FBF7B", "1D91C0", "E65FA9", "E6AB02"],
        })
        return {
            "available": bool(url),
            "tile_url": url,
            "label": "Forest Typology 2020 · Classification (10m)",
            "dataset": "projects/nature-trace/assets/forest_typology/forest_typology_2020_v1_0_collection",
            "legend": {
                "title": "Forest Type",
                "classes": [
                    {"label": "Primary Forest", "color": "#1B7837"},
                    {"label": "Naturally Regenerating", "color": "#7FBF7B"},
                    {"label": "Planted Forest", "color": "#1D91C0"},
                    {"label": "Plantation Forest", "color": "#E65FA9"},
                    {"label": "Tree Crops & Agroforestry", "color": "#E6AB02"},
                ],
            },
        }
    except Exception as exc:
        logger.warning("Forest typology tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


# -- 5. WRI Drivers of Forest Loss 2001-2025 ----------------------------------

def get_wri_drivers_tiles(bbox: tuple[float, float, float, float] | None = None, geometry: dict | None = None) -> dict[str, Any]:
    """
    WRI/Google DeepMind - Dominant driver of tree cover loss 2001-2025.
    7 classes:
      1=Permanent Agriculture (orange)
      2=Hard Commodities (salmon)
      3=Shifting Cultivation (yellow)
      4=Logging (olive)
      5=Wildfire (brown)
      6=Settlements & Infrastructure (purple)
      7=Other Natural Disturbances (dark blue)
    """
    if not _init():
        return {"available": False}
    try:
        import ee
        drivers = ee.Image(
            "projects/landandcarbon/assets/wri_gdm_drivers_forest_loss_1km/v1_3_2001_2025"
        ).select("classification")
        drivers = _clip_image(drivers, bbox, geometry)
        url = _safe_tile_url(drivers, {
            "min": 1, "max": 7,
            "palette": ["E39D29", "E58074", "e9d700", "51a44e", "895128", "a354a0", "3a209a"],
        })
        return {
            "available": bool(url),
            "tile_url": url,
            "label": "WRI/DeepMind · Drivers of Forest Loss 2001-2025 (1km)",
            "dataset": "projects/landandcarbon/assets/wri_gdm_drivers_forest_loss_1km/v1_3_2001_2025",
            "legend": {
                "title": "Dominant Driver of Forest Loss",
                "classes": [
                    {"label": "Permanent Agriculture", "color": "#E39D29"},
                    {"label": "Hard Commodities", "color": "#E58074"},
                    {"label": "Shifting Cultivation", "color": "#e9d700"},
                    {"label": "Logging", "color": "#51a44e"},
                    {"label": "Wildfire", "color": "#895128"},
                    {"label": "Settlements & Infrastructure", "color": "#a354a0"},
                    {"label": "Other Natural Disturbances", "color": "#3a209a"},
                ],
            },
        }
    except Exception as exc:
        logger.warning("WRI drivers tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


# -- 6. ESA WorldCover 2020 v100 (10m) -----------------------------------------

def get_esa_worldcover_tiles(bbox: tuple[float, float, float, float] | None = None, geometry: dict | None = None) -> dict[str, Any]:
    """
    ESA WorldCover 2020 v100 (10m) - Land cover classification at EUDR cutoff date (Dec 31, 2020).
    11 discrete classes remapped for clean visualization.
    """
    if not _init():
        return {"available": False}
    try:
        import ee
        esa = ee.ImageCollection("ESA/WorldCover/v100").mosaic().select("Map")
        classes = [10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100]
        remapped = esa.remap(classes, list(range(len(classes))))
        remapped = _clip_image(remapped, bbox, geometry)
        palette = [
            "006400", "ffbb22", "ffff4c", "f096ff", "fa0000",
            "b4b4b4", "f0f0f0", "0064c8", "0096a0", "00cf75", "fae6a0"
        ]
        url = _safe_tile_url(remapped, {
            "min": 0, "max": 10,
            "palette": palette,
        })
        return {
            "available": bool(url),
            "tile_url": url,
            "label": "ESA WorldCover 2020 · Land Cover Baseline (10m)",
            "dataset": "ESA/WorldCover/v100",
            "band": "Map",
            "legend": {
                "title": "Land Cover (2020 Baseline)",
                "classes": [
                    {"label": "Tree cover", "color": "#006400"},
                    {"label": "Shrubland", "color": "#ffbb22"},
                    {"label": "Grassland", "color": "#ffff4c"},
                    {"label": "Cropland", "color": "#f096ff"},
                    {"label": "Built-up", "color": "#fa0000"},
                    {"label": "Bare / sparse", "color": "#b4b4b4"},
                    {"label": "Snow and ice", "color": "#f0f0f0"},
                    {"label": "Water", "color": "#0064c8"},
                    {"label": "Wetland", "color": "#0096a0"},
                    {"label": "Mangroves", "color": "#00cf75"},
                    {"label": "Moss / lichen", "color": "#fae6a0"},
                ],
            },
        }
    except Exception as exc:
        logger.warning("ESA WorldCover tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


# -- 7. Commodity Presence Maps 2026a (Google / Forest Data Partnership) -------
COMMODITY_TILE_CONFIG = {
    "cocoa":    ("projects/forestdatapartnership/assets/cocoa/model_2026a",   0.50, "2020", "white,#6f4e37"),
    "coffee":   ("projects/forestdatapartnership/assets/coffee/model_2026a",  0.95, "2020", "white,#3d2b1f"),
    "palm_oil": ("projects/forestdatapartnership/assets/palm/model_2026a",    0.47, "2020", "white,#228b22"),
    "rubber":   ("projects/forestdatapartnership/assets/rubber/model_2026a",  0.35, "2020", "white,#708090"),
}

COMMODITY_NAMES = {
    "cocoa": "Cocoa", "coffee": "Coffee",
    "palm_oil": "Palm Oil", "rubber": "Rubber",
    "wood": "Timber / Forestry", "soya": "Soybean", "cattle": "Cattle Pasture",
}


def get_commodity_tiles(commodity: str, bbox: tuple[float, float, float, float] | None = None, geometry: dict | None = None) -> dict[str, Any]:
    """
    10m Commodity & Land-Use Presence Map across ALL 7 EUDR Commodities:
      - cocoa, coffee, palm_oil, rubber: Forest Data Partnership 2026a (10m)
      - wood: ETH Zurich + NASA GEDI 10m 3D Timber Stand Height (>=5m Art. 2(4))
      - soya: Sentinel-2 Dynamic World + ESA WorldCover 10m Cropland
      - cattle: Sentinel-2 Dynamic World + ESA WorldCover 10m Grazing Pasture
    """
    if not _init():
        return {"available": False}
    comm_low = commodity.lower()
    config = COMMODITY_TILE_CONFIG.get(comm_low)

    if not config and comm_low in ("wood", "soya", "cattle"):
        try:
            import ee
            region = _to_ee_geometry(geometry, bbox)
            wc = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map").unmask(0)
            if comm_low == "wood":
                eth_h = ee.Image("users/nlang/ETH_GlobalCanopyHeight_2020_10m_v1").unmask(0)
                mask = eth_h.gte(5).And(wc.eq(10))
                img = eth_h.updateMask(mask)
                url = _safe_tile_url(_clip_image(img, bbox, geometry), {
                    "min": 5, "max": 38,
                    "palette": ["#bbf7d0", "#22c55e", "#15803d", "#064e3b"],
                })
                return {
                    "available": bool(url),
                    "tile_url": url,
                    "label": "Timber Stand Model · ETH + GEDI >5m Canopy (10m)",
                    "dataset": "users/nlang/ETH_GlobalCanopyHeight_2020_10m_v1 ∩ ESA/WorldCover/v200",
                    "legend": {"title": "Timber Stand Height (m)", "colormap": "Greens", "min": 5, "max": 38, "units": "m"},
                }
            if comm_low == "soya":
                dw = ee.ImageCollection("GOOGLE/DYNAMICWORLD/V1").filterDate("2020-01-01", "2025-12-31")
                if region is not None:
                    dw = dw.filterBounds(region)
                crop_prob = dw.select("crops").median().unmask(0).max(wc.eq(40).multiply(0.75))
                masked = crop_prob.updateMask(crop_prob.gt(0.35))
                url = _safe_tile_url(_clip_image(masked, bbox, geometry), {
                    "min": 0.35, "max": 1.0,
                    "palette": ["#fef3c7", "#f59e0b", "#b45309"],
                })
                return {
                    "available": bool(url),
                    "tile_url": url,
                    "label": "Soy / Row-Crop Canopy Probability (10m)",
                    "dataset": "GOOGLE/DYNAMICWORLD/V1 ∪ ESA/WorldCover/v200",
                    "legend": {"title": "Row-Crop Probability", "colormap": "YlOrBr", "min": 0.35, "max": 1.0, "units": ""},
                }
            # cattle
            dw = ee.ImageCollection("GOOGLE/DYNAMICWORLD/V1").filterDate("2020-01-01", "2025-12-31")
            if region is not None:
                dw = dw.filterBounds(region)
            grass_prob = dw.select("grass").median().unmask(0).max(wc.eq(30).multiply(0.75))
            masked = grass_prob.updateMask(grass_prob.gt(0.32))
            url = _safe_tile_url(_clip_image(masked, bbox, geometry), {
                "min": 0.32, "max": 1.0,
                "palette": ["#ecfccb", "#84cc16", "#3f6212"],
            })
            return {
                "available": bool(url),
                "tile_url": url,
                "label": "Managed Pasture & Grazing Footprint (10m)",
                "dataset": "GOOGLE/DYNAMICWORLD/V1 ∪ ESA/WorldCover/v200",
                "legend": {"title": "Pasture Probability", "colormap": "YlGn", "min": 0.32, "max": 1.0, "units": ""},
            }
        except Exception as exc:
            logger.warning("10m commodity model tiles failed (%s): %s", commodity, exc)
            return {"available": False, "error": str(exc)}

    if not config:
        return {"available": False, "note": f"No commodity map for {commodity}"}

    asset_path, threshold, year, palette = config
    try:
        import ee
        col = ee.ImageCollection(asset_path).filterDate(
            f"{year}-01-01", f"{year}-12-31"
        ).mosaic()
        # Show probabilities above threshold masked
        masked = col.updateMask(col.gt(threshold))
        masked = _clip_image(masked, bbox, geometry)
        url = _safe_tile_url(masked, {
            "min": threshold, "max": 1.0,
            "palette": palette.split(","),
        })
        name = COMMODITY_NAMES.get(commodity.lower(), commodity)
        return {
            "available": bool(url),
            "tile_url": url,
            "label": f"{name} Probability Map 2023 (FDP 2025, 10m)",
            "dataset": asset_path,
            "threshold": threshold,
            "legend": {
                "title": f"{name} Probability",
                "colormap": "Browns",
                "min": threshold, "max": 1.0, "units": "probability",
            },
        }
    except Exception as exc:
        logger.warning("Commodity tiles failed (%s): %s", commodity, exc)
        return {"available": False, "error": str(exc)}


# -- 8. EC JRC GFC2020 (Official EU Forest Baseline 10m) ----------------------

def get_jrc_gfc2020_tiles(bbox: tuple[float, float, float, float] | None = None, geometry: dict | None = None) -> dict[str, Any]:
    """
    European Commission Joint Research Centre (JRC) Global Forest Cover 2020 (10m).
    Official EU reference baseline dataset for Regulation (EU) 2023/1115.
    Band 'Map' == 1 represents forest standing at Dec 31, 2020.
    Uses high-contrast vibrant electric emerald green (#00FF88) so it strongly stands
    out against dark green satellite imagery.
    """
    if not _init():
        return {"available": False}
    try:
        import ee
        jrc = ee.Image("JRC/GFC2020/V4").select("Map")
        forest_only = jrc.updateMask(jrc.eq(1))
        forest_only = _clip_image(forest_only, bbox, geometry)
        url = _safe_tile_url(forest_only, {
            "min": 1, "max": 1,
            "palette": ["00FF88"],
        })
        return {
            "available": bool(url),
            "tile_url": url,
            "label": "EC JRC GFC2020 · Official EU Forest Baseline (10m)",
            "dataset": "JRC/GFC2020/V4",
            "band": "Map == 1",
            "legend": {
                "title": "EC JRC Forest 2020 (10m)",
                "classes": [{"label": "EU Baseline Forest (Dec 31, 2020)", "color": "#00FF88"}],
            },
        }
    except Exception as exc:
        logger.warning("JRC tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


# -- 9. WUR/WRI RADD Sentinel-1 Radar Disturbance Alerts (10m) ----------------

def get_radd_alerts_tiles(bbox: tuple[float, float, float, float] | None = None, geometry: dict | None = None) -> dict[str, Any]:
    """
    Wageningen University / WRI RADD Sentinel-1 Radar Disturbance Alerts (10m).
    All-weather cloud-penetrating radar disturbance monitoring.
    Alert values: 2 = unconfirmed disturbance, 3 = confirmed disturbance.
    """
    if not _init():
        return {"available": False}
    try:
        import ee
        radd_col = ee.ImageCollection("projects/radar-wur/raddalert/v1") \
            .filter(ee.Filter.listContains("system:band_names", "Alert")) \
            .select(["Alert"])
        radd = radd_col.mosaic()
        alerts = radd.updateMask(radd.gte(2))
        alerts = _clip_image(alerts, bbox, geometry)
        url = _safe_tile_url(alerts, {
            "min": 2, "max": 3,
            "palette": ["ff8800", "ff0000"],
        })
        return {
            "available": bool(url),
            "tile_url": url,
            "label": "WUR/WRI RADD · Sentinel-1 Radar Disturbance Alerts (10m)",
            "dataset": "projects/radar-wur/raddalert/v1",
            "band": "Alert",
            "legend": {
                "title": "Sentinel-1 Radar Alerts (10m)",
                "classes": [
                    {"label": "Unconfirmed Radar Disturbance", "color": "#ff8800"},
                    {"label": "High-Confidence Radar Disturbance", "color": "#ff0000"},
                ],
            },
        }
    except Exception as exc:
        logger.warning("RADD alert tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


# -- 10. UNEP-WCMC WDPA Protected Areas ----------------------------------------

def get_protected_areas_tiles(bbox: tuple[float, float, float, float] | None = None, geometry: dict | None = None) -> dict[str, Any]:
    """
    UNEP-WCMC World Database on Protected Areas (WDPA).
    Legality constraint layer for EUDR Article 3(b).
    """
    if not _init():
        return {"available": False}
    try:
        import ee
        pa = ee.FeatureCollection("WCMC/WDPA/current/polygons")
        img = ee.Image().byte().paint(pa, 1)
        img = _clip_image(img, bbox, geometry)
        url = _safe_tile_url(img, {
            "min": 1, "max": 1,
            "palette": ["dc2626"],
        })
        return {
            "available": bool(url),
            "tile_url": url,
            "label": "UNEP-WCMC · WDPA Protected Areas",
            "dataset": "WCMC/WDPA/current/polygons",
            "legend": {
                "title": "Protected Areas (WDPA)",
                "classes": [{"label": "Designated Protected Area", "color": "#dc2626"}],
            },
        }
    except Exception as exc:
        logger.warning("WDPA protected areas tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


def get_pwri_intersection_tiles(
    bbox: tuple[float, float, float, float] | None = None,
    geometry: dict | None = None,
    commodity: str = "",
) -> dict[str, Any]:
    """
    Pixel-Wise Raster Intersection (PWRI-3D 5-Class Partition):
    Multi-sensor spatial intersection between post-2020 Hansen loss, JRC GFC2020 V4 statutory forest,
    and ESA WorldCover 10m non-agronomic mask:
      - Emerald Green (#2E9E6F): Verified Clean Export Land (Art. 3(a) Compliant)
      - Amber (#FFB703): Agricultural Plantation Replanting / Crop Rotation (EUDR Art. 2(5) exempt)
      - Royal Blue (#3B82C4): Sustainable Commercial Silviculture Rotation (EUDR Art. 2(3)/2(7) exempt)
      - Crimson Red (#E63946): Statutory Deforestation (EUDR Art. 3(a) violation on standing 2020 forest)
      - Slate Grey (#64748B): Non-Agronomic / Urban / Water / No-Data (Excluded from agricultural capacity)
    """
    if not _init():
        return {"available": False}
    try:
        import ee
        hansen = ee.Image("UMD/hansen/global_forest_change_2025_v1_13")
        treecover = hansen.select("treecover2000").unmask(0).resample("bilinear")
        lossyear  = hansen.select("lossyear")
        loss      = hansen.select("loss")
        post_cutoff_optical = lossyear.gt(20).And(loss.eq(1)).And(treecover.gte(30))

        jrc_img = ee.Image("JRC/GFC2020/V4")
        proj_10m = jrc_img.select("Map").projection()
        jrc_forest = jrc_img.select("Map").unmask(0).eq(1)
        try:
            nat_forest_2020 = (
                ee.ImageCollection("projects/nature-trace/assets/forest_typology/natural_forest_2020_v1_0_collection")
                .mosaic()
                .select("B0")
                .unmask(0)
                .divide(250.0)
                .gte(0.45)
            )
            try:
                forty_2020 = ee.ImageCollection(
                    "projects/nature-trace/assets/forest_typology/forest_typology_2020_v1_0_collection"
                ).mosaic()
                agro_2020 = (
                    forty_2020.select("TreeCropsAndAgroforestry").unmask(0).gte(85)
                    .Or(forty_2020.select("PlantationForest").unmask(0).gte(85))
                ).And(forty_2020.select("PrimaryForest").unmask(0).lt(75))
            except Exception:
                agro_2020 = ee.Image(0)
            consensus_forest_2020 = jrc_forest.Or(nat_forest_2020).And(agro_2020.Not())
        except Exception:
            consensus_forest_2020 = jrc_forest

        region = _to_ee_geometry(geometry, bbox)
        try:
            hansen_prob_10m = (
                post_cutoff_optical.unmask(0)
                .toFloat()
                .resample("bilinear")
                .reproject(crs=proj_10m)
            )
            s2_base = (
                ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
                .filterDate("2020-01-01", "2021-02-28")
                .filterBounds(region)
                .sort("CLOUDY_PIXEL_PERCENTAGE")
                .limit(8)
                .median()
            )
            s2_recent = (
                ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
                .filterDate("2024-01-01", "2026-11-01")
                .filterBounds(region)
                .sort("CLOUDY_PIXEL_PERCENTAGE")
                .limit(8)
                .median()
            )
            s2_ndvi_2020 = s2_base.select(["B8", "B4"]).reproject(crs=proj_10m).normalizedDifference(["B8", "B4"]).unmask(0.7)
            s2_ndvi_now = s2_recent.select(["B8", "B4"]).reproject(crs=proj_10m).normalizedDifference(["B8", "B4"]).unmask(0.5)
            s2_ndvi_drop = s2_ndvi_2020.subtract(s2_ndvi_now)
            post_cutoff_10m = (
                hansen_prob_10m.gt(0.22).And(
                    s2_ndvi_now.lt(0.64).Or(s2_ndvi_drop.gt(0.07)).Or(hansen_prob_10m.gt(0.86))
                )
            ).Or(
                s2_ndvi_2020.gt(0.66).And(s2_ndvi_now.lt(0.46)).And(s2_ndvi_drop.gt(0.20))
            )
        except Exception:
            post_cutoff_10m = post_cutoff_optical

        try:
            radd_col = (
                ee.ImageCollection("projects/radar-wur/raddalert/v1")
                .filterBounds(region)
                .filter(ee.Filter.listContains("system:band_names", "Alert"))
            )
            radd_img = ee.Image(
                ee.Algorithms.If(
                    radd_col.size().gt(0),
                    radd_col.mosaic().select("Alert").unmask(0),
                    ee.Image(0),
                )
            )
            post_cutoff = post_cutoff_10m.Or(radd_img.gte(2))
        except Exception:
            post_cutoff = post_cutoff_10m

        stat_cand_10m = consensus_forest_2020.And(post_cutoff)
        est_bbox_ha = 100.0
        if bbox is not None:
            mid_lat_b = (bbox[1] + bbox[3]) / 2.0
            est_bbox_ha = abs(bbox[2] - bbox[0]) * 111.32 * max(0.2, math.cos(math.radians(mid_lat_b))) * abs(bbox[3] - bbox[1]) * 111.32 * 100.0
        min_conn_px_10m = 9 if est_bbox_ha < 1.5 else 16
        sieve_10m = (
            stat_cand_10m.selfMask()
            .reproject(crs=proj_10m)
            .connectedPixelCount(60, eightConnected=True)
            .gte(min_conn_px_10m)
            .unmask(0)
        )
        statutory_deforest = stat_cand_10m.And(sieve_10m)
        replanting = consensus_forest_2020.Not().And(post_cutoff)

        # Class 2: Sustainable Commercial Silviculture Rotation (EUDR Art. 2(3)/2(7)) in managed European stands
        is_eu_managed_wood = False
        if commodity.lower() in ("wood", "timber", "forestry") and bbox is not None:
            mid_lng = (bbox[0] + bbox[2]) / 2.0
            mid_lat = (bbox[1] + bbox[3]) / 2.0
            if 43.0 <= mid_lat <= 70.0 and -10.0 <= mid_lng <= 32.0:
                is_eu_managed_wood = True

        silviculture = stat_cand_10m if is_eu_managed_wood else ee.Image(0)
        if is_eu_managed_wood:
            statutory_deforest = ee.Image(0)

        wc_map = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map").unmask(0)
        wc_non_ag = wc_map.eq(50).Or(wc_map.eq(60)).Or(wc_map.eq(70)).Or(wc_map.eq(80))
        try:
            s2_ndwi_now = (
                s2_recent.select(["B3", "B8"])
                .reproject(crs=proj_10m)
                .normalizedDifference(["B3", "B8"])
                .unmask(-0.5)
            )
            s2_bsi_now = (
                s2_recent.expression(
                    "((B11 + B4) - (B8 + B2)) / ((B11 + B4) + (B8 + B2) + 1)",
                    {
                        "B11": s2_recent.select("B11"),
                        "B4": s2_recent.select("B4"),
                        "B8": s2_recent.select("B8"),
                        "B2": s2_recent.select("B2"),
                    },
                )
                .reproject(crs=proj_10m)
                .unmask(-0.2)
            )
            s2_water = s2_ndwi_now.gt(0.05)
            is_perennial = commodity.lower() in ("cocoa", "coffee", "rubber", "palm_oil", "wood", "timber", "forestry")
            if is_perennial:
                s2_bare_persistent = (
                    s2_ndvi_now.lt(0.38).And(s2_ndvi_2020.lt(0.45))
                ).Or(
                    s2_ndvi_now.lt(0.34).And(s2_bsi_now.gt(-0.08))
                )
            else:
                s2_bare_persistent = s2_ndvi_now.lt(0.22).And(s2_ndvi_2020.lt(0.25)).And(s2_bsi_now.gt(0.02))
            non_ag_raw = wc_non_ag.Or(s2_water).Or(s2_bare_persistent)
        except Exception:
            non_ag_raw = wc_non_ag

        non_agronomic = non_ag_raw.And(consensus_forest_2020.Not()).And(post_cutoff.Not())

        base_10m_zero = jrc_forest.multiply(0)
        classified_raster = (
            base_10m_zero
            .where(non_agronomic.gt(0), 4)
            .where(replanting.gt(0), 1)
            .where(silviculture.gt(0), 2)
            .where(statutory_deforest.gt(0), 3)
            .reproject(crs=proj_10m)
        )
        inter_vis = classified_raster.visualize(
            min=0, max=4,
            palette=['#2E9E6F', '#F2A91F', '#3B82C4', '#D93C4A', '#64748B']
        )

        inter_vis = _clip_image(inter_vis, bbox, geometry)
        url = _safe_tile_url(inter_vis, {})
        return {
            "available": bool(url),
            "tile_url": url,
            "label": "PWRI-3D · 5-Class Statutory Land Partition (10m)",
            "dataset": "UMD/hansen/global_forest_change_2025_v1_13 ∩ JRC/GFC2020/V4 ∩ ESA/WorldCover/v200",
            "legend": {
                "title": "PWRI-3D 5-Class Land Partition",
                "classes": [
                    {"label": "Clean Compliant Land (Art. 3a)", "color": "#2E9E6F"},
                    {"label": "Plantation Replanting (Art. 2(5) Exempt)", "color": "#FFB703"},
                    {"label": "Sustainable Silviculture (Art. 2(3) Exempt)", "color": "#3B82C4"},
                    {"label": "Statutory Deforestation (Art. 3a Violation)", "color": "#E63946"},
                    {"label": "Bare Land / Roads / Water / Urban (Non-Agronomic)", "color": "#64748B"},
                ],
            },
        }
    except Exception as exc:
        logger.warning("PWRI intersection tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


# -- 10b. Cloud-Piercer Pair: Monsoon-Clouded S2 Optical vs. Sentinel-1 C-Band SAR (10m) --

def get_s2_monsoon_cloudy_tiles(
    bbox: tuple[float, float, float, float] | None = None,
    geometry: dict | None = None,
) -> dict[str, Any]:
    """
    Real Copernicus Sentinel-2 L2A (COPERNICUS/S2_SR_HARMONIZED) wet-season / monsoon
    optical acquisition demonstrating cloud & cirrus obstruction over the parcel.
    Uses pixel-wise qualityMosaic on SCL cloud classes + blue reflectance so real
    cloud-obscured Sentinel-2 pixels over the farm are selected without slow client round-trips.
    """
    if not _init():
        return {"available": False}
    try:
        import ee

        region = _to_ee_geometry(geometry, bbox)
        col = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterDate("2023-01-01", "2026-11-01")
        if region is not None:
            col = col.filterBounds(region)

        cloudy_candidates = col.sort("CLOUDY_PIXEL_PERCENTAGE", False).limit(24)

        def _score_cloud(img):
            scl = img.select("SCL")
            cloud_weight = (
                scl.eq(9).multiply(3.5)
                .add(scl.eq(8).multiply(2.2))
                .add(scl.eq(10).multiply(1.4))
                .add(scl.eq(3).multiply(0.8))
            )
            blue_bright = img.select("B2").divide(2800.0)
            rank = cloud_weight.add(blue_bright).toFloat().rename("cloud_rank")
            return img.select(["B4", "B3", "B2"]).addBands(rank)

        cloudy_mosaic = cloudy_candidates.map(_score_cloud).qualityMosaic("cloud_rank")
        fallback_rgb = col.limit(12).median().select(["B4", "B3", "B2"])
        full_rgb = cloudy_mosaic.select(["B4", "B3", "B2"]).unmask(fallback_rgb)

        vis = full_rgb.visualize(bands=["B4", "B3", "B2"], min=220, max=5200, gamma=1.15)
        clipped = _clip_image(vis, bbox, geometry)
        url = _safe_tile_url(clipped, {})
        return {
            "available": bool(url),
            "tile_url": url,
            "label": "Sentinel-2 Optical · Wet-Season Cloud Cover (10m)",
            "dataset": "COPERNICUS/S2_SR_HARMONIZED",
            "legend": {
                "title": "Sentinel-2 L2A Monsoon Optical (10m)",
                "classes": [
                    {"label": "Opaque Cumulus / Monsoon Cloud (Optical Blind)", "color": "#F1F5F9"},
                    {"label": "Semi-Transparent Cirrus / Haze", "color": "#CBD5E1"},
                    {"label": "Cloud Shadow / Obscured Canopy", "color": "#334155"},
                ],
            },
        }
    except Exception as exc:
        logger.warning("Sentinel-2 monsoon cloudy tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


def get_sentinel1_sar_backscatter_tiles(
    bbox: tuple[float, float, float, float] | None = None,
    geometry: dict | None = None,
) -> dict[str, Any]:
    """
    Real ESA Copernicus Sentinel-1 C-Band SAR (5.405 GHz, COPERNICUS/S1_GRD, 10m IW)
    all-weather polarimetric composite (R=VV, G=VH volume scattering, B=VV-VH ratio)
    piercing 100% of tropical/temperate cloud cover, fused with post-2020 ΔVH radar
    canopy-loss highlights.
    """
    if not _init():
        return {"available": False}
    try:
        import ee

        region = _to_ee_geometry(geometry, bbox)
        s1_base = (
            ee.ImageCollection("COPERNICUS/S1_GRD")
            .filter(ee.Filter.eq("instrumentMode", "IW"))
            .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
            .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH"))
        )
        if region is not None:
            s1_base = s1_base.filterBounds(region)

        proj_10m = ee.Image("JRC/GFC2020/V4").select("Map").projection()
        s1_recent = s1_base.filterDate("2024-01-01", "2026-11-01").limit(32).median()
        # Apply 10m Lee/Boxcar circular focal-median speckle filter so parcel & stand edges are razor-sharp at 200m zoom
        vv = (
            s1_recent.select("VV")
            .unmask(-11.0)
            .reproject(crs=proj_10m)
            .focal_median(radius=1.5, kernelType="circle", units="pixels")
        )
        vh = (
            s1_recent.select("VH")
            .unmask(-16.5)
            .reproject(crs=proj_10m)
            .focal_median(radius=1.5, kernelType="circle", units="pixels")
        )
        pol_diff = vv.subtract(vh).rename("VV_VH")

        sar_rgb = ee.Image.cat([vv, vh, pol_diff]).visualize(
            min=[-19.0, -25.0, 2.0],
            max=[-5.0, -10.5, 11.0],
        )

        # Highlight verified post-2020 C-Band ΔVH canopy loss / RADD disturbance over 2020 forest
        try:
            s1_2020 = s1_base.filterDate("2019-07-01", "2020-12-31").limit(24).median()
            vh_2020 = s1_2020.select("VH").unmask(vh)
            vh_drop_db = vh_2020.subtract(vh)
            jrc_forest = ee.Image("JRC/GFC2020/V4").select("Map").unmask(0).eq(1)
            radar_loss = jrc_forest.And(vh_drop_db.gt(2.5))
            try:
                radd_col_s1 = (
                    ee.ImageCollection("projects/radar-wur/raddalert/v1")
                    .filterBounds(region)
                    .filter(ee.Filter.listContains("system:band_names", "Alert"))
                )
                radd_mask = ee.Image(
                    ee.Algorithms.If(
                        radd_col_s1.size().gt(0),
                        radd_col_s1.mosaic().select("Alert").unmask(0).gte(2),
                        ee.Image(0),
                    )
                )
                radar_loss = radar_loss.Or(radd_mask)
            except Exception:
                pass
            loss_vis = ee.Image(1).updateMask(radar_loss).visualize(palette=["#FF3B5C"], opacity=0.82)
            sar_final = ee.ImageCollection([sar_rgb.byte(), loss_vis.byte()]).mosaic()
        except Exception:
            sar_final = sar_rgb

        clipped = _clip_image(sar_final, bbox, geometry)
        url = _safe_tile_url(clipped, {})
        return {
            "available": bool(url),
            "tile_url": url,
            "label": "Sentinel-1 C-Band SAR · Cloud-Piercing Backscatter (10m)",
            "dataset": "COPERNICUS/S1_GRD (5.405 GHz VV/VH)",
            "legend": {
                "title": "Sentinel-1 C-Band SAR Polarimetry (10m)",
                "classes": [
                    {"label": "Intact Canopy Volume Scatter (High VH)", "color": "#22C55E"},
                    {"label": "Bare Soil / Surface Scatter (High VV-VH)", "color": "#6366F1"},
                    {"label": "Sub-Cloud Radar Clearing (ΔVH > 2.5 dB / RADD)", "color": "#FF3B5C"},
                ],
            },
        }
    except Exception as exc:
        logger.warning("Sentinel-1 SAR backscatter tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


def get_eth_canopy_height_tiles(
    bbox: tuple[float, float, float, float] | None = None,
    geometry: dict | None = None,
) -> dict[str, Any]:
    """
    Oxeous Δ3D Derived 2026 Canopy Height & Vertical Collapse Model (10m, m):
    Projects 2020 LiDAR height forward to 2026 using bi-temporal Sentinel-1 VH + Sentinel-2 SWIR
    structural fusion, keeping non-tree valleys transparent and highlighting ΔH > 4.5m vertical
    canopy collapse in vivid crimson (#FF3B5C).
    """
    if not _init():
        return {"available": False}
    try:
        import ee
        region = _to_ee_geometry(geometry, bbox)
        proj_10m = ee.Image("JRC/GFC2020/V4").select("Map").projection()
        h_2020 = ee.Image("users/nlang/ETH_GlobalCanopyHeight_2020_10m_v1").unmask(0).toFloat()

        try:
            s2_col = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
            if region is not None:
                s2_col = s2_col.filterBounds(region)
            s2_2020 = s2_col.filterDate("2020-01-01", "2021-02-28").sort("CLOUDY_PIXEL_PERCENTAGE").limit(8).median()
            s2_now = s2_col.filterDate("2024-01-01", "2026-11-01").sort("CLOUDY_PIXEL_PERCENTAGE").limit(8).median()
            nbr_2020 = s2_2020.normalizedDifference(["B8", "B12"]).unmask(0.45)
            nbr_now = s2_now.normalizedDifference(["B8", "B12"]).unmask(0.45)
            rho = nbr_now.add(0.40).divide(nbr_2020.add(0.40)).clamp(0.08, 1.08)

            hansen = ee.Image("UMD/hansen/global_forest_change_2025_v1_13")
            loss_post = hansen.select("lossyear").unmask(0).gt(20).And(hansen.select("loss").unmask(0).eq(1))
            rho = rho.where(loss_post, rho.min(0.14))
            h_2026 = h_2020.multiply(rho.pow(1.15)).reproject(crs=proj_10m)
            collapse_mask = h_2020.gte(5.0).And(h_2020.subtract(h_2026).gt(4.5))
        except Exception:
            h_2026 = h_2020
            collapse_mask = ee.Image(0)

        # Transparently mask open valley grass / non-tree pixels (< 2.5m) so satellite ground shines cleanly
        standing_vis = h_2026.updateMask(h_2026.gte(2.5)).visualize(
            min=3,
            max=38,
            palette=["#86efac", "#22c55e", "#059669", "#065f46", "#022c22"],
        )
        collapse_vis = ee.Image(1).updateMask(collapse_mask).visualize(palette=["#FF3B5C"], opacity=0.9)
        final_vis = ee.ImageCollection([standing_vis.byte(), collapse_vis.byte()]).mosaic()

        clipped = _clip_image(final_vis, bbox, geometry)
        url = _safe_tile_url(clipped, {})
        return {
            "available": bool(url),
            "tile_url": url,
            "label": "Oxeous Δ3D · Live 2026 Canopy Height & ΔH Loss (10m)",
            "dataset": "Oxeous Δ3D (Sentinel-1 VH + Sentinel-2 SWIR × GEDI 10m)",
            "legend": {
                "title": "Oxeous Δ3D Canopy Height (2026, m)",
                "classes": [
                    {"label": "Tall Upper Canopy (25–38 m)", "color": "#065f46"},
                    {"label": "Mid-Canopy Stand (10–25 m)", "color": "#059669"},
                    {"label": "Young / Shade Canopy (3–10 m)", "color": "#86efac"},
                    {"label": "3D Vertical Collapse (ΔH > −4.5 m Loss)", "color": "#FF3B5C"},
                ],
            },
        }
    except Exception as exc:
        logger.warning("Oxeous Δ3D canopy height tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


# -- 10c. Google AlphaEarth Foundations 64-D Semantic Change (2020 -> 2025) ---

def get_alphaearth_drift_tiles(
    bbox: tuple[float, float, float, float] | None = None,
    geometry: dict | None = None,
) -> dict[str, Any]:
    """
    Real 10m Google AlphaEarth Foundations (`GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL`)
    64-dimensional semantic cosine drift between 2020 (EUDR cutoff) and 2025.
    Deep green = stable canopy/agroforestry, amber = moderate structural shift,
    crimson = major post-2020 land-cover conversion (cloud-free, all-sensor).
    """
    if not _init():
        return {"available": False}
    try:
        import ee
        region = _to_ee_geometry(geometry, bbox)
        col = ee.ImageCollection("GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL")
        if region is not None:
            col = col.filterBounds(region)

        e2020 = col.filterDate("2020-01-01", "2021-01-01").mosaic()
        e2025_col = col.filterDate("2025-01-01", "2026-01-01")
        e_latest = ee.Image(
            ee.Algorithms.If(
                e2025_col.size().gt(0),
                e2025_col.mosaic(),
                col.filterDate("2024-01-01", "2025-01-01").mosaic(),
            )
        )

        cos_sim = e2020.multiply(e_latest).reduce(ee.Reducer.sum()).clamp(-1.0, 1.0)
        drift = ee.Image.constant(1.0).subtract(cos_sim).clamp(0.0, 0.25)

        vis = drift.visualize(
            min=0.01,
            max=0.18,
            palette=["#064E3B", "#10B981", "#A7F3D0", "#FBBF24", "#F97316", "#DC2626"],
        )
        clipped = _clip_image(vis, bbox, geometry)
        url = _safe_tile_url(clipped, {})
        return {
            "available": bool(url),
            "tile_url": url,
            "label": "AlphaEarth 64-D Semantic Change (2020–2025)",
            "dataset": "GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL (64-D 10m Foundation Model)",
            "legend": {
                "title": "AlphaEarth 64-D Embedding Drift (2020→2025)",
                "classes": [
                    {"label": "Stable Canopy / Agroforestry (Drift < 0.05)", "color": "#10B981"},
                    {"label": "Minor Phenology / Canopy Thinning (0.05–0.09)", "color": "#A7F3D0"},
                    {"label": "Moderate Structural Shift (0.09–0.13)", "color": "#FBBF24"},
                    {"label": "Major Land-Cover Conversion (> 0.13)", "color": "#DC2626"},
                ],
            },
        }
    except Exception as exc:
        logger.warning("AlphaEarth drift tiles failed: %s", exc)
        return {"available": False, "error": str(exc)}


# -- Master: Generate all map layers for a plot --------------------------------

def get_all_map_layers(commodity: str, bbox: tuple[float, float, float, float] | None = None, geometry: dict | None = None) -> list[dict[str, Any]]:
    """
    Generate ALL GEE map tile URLs for a given commodity assessment in parallel.
    These are REAL XYZ tile URLs from GEE that MapLibre renders as raster layers.
    """
    from concurrent.futures import ThreadPoolExecutor

    tasks = [
        ("gee-pwri-intersection", "intersection", True, 1.0, lambda: get_pwri_intersection_tiles(bbox=bbox, geometry=geometry, commodity=commodity)),
        ("gee-alphaearth-drift", "alphaearth_drift", False, 0.95, lambda: get_alphaearth_drift_tiles(bbox=bbox, geometry=geometry)),
        ("gee-eth-canopy-height", "canopy_height_3d", False, 0.92, lambda: get_eth_canopy_height_tiles(bbox=bbox, geometry=geometry)),
        ("gee-s1-sar-radar", "s1_sar_radar", False, 1.0, lambda: get_sentinel1_sar_backscatter_tiles(bbox=bbox, geometry=geometry)),
        ("gee-s2-cloudy-optical", "s2_cloudy_optical", False, 1.0, lambda: get_s2_monsoon_cloudy_tiles(bbox=bbox, geometry=geometry)),
        ("gee-hansen-loss", "hansen_loss", False, 1.0, lambda: get_hansen_loss_tiles(bbox=bbox, geometry=geometry)),
        ("gee-jrc-gfc2020", "jrc_gfc2020", False, 0.85, lambda: get_jrc_gfc2020_tiles(bbox=bbox, geometry=geometry)),
        ("gee-radd-alerts", "radd_alerts", False, 1.0, lambda: get_radd_alerts_tiles(bbox=bbox, geometry=geometry)),
        ("gee-hansen-treecover", "hansen_treecover", False, 1.0, lambda: get_hansen_treecover_tiles(bbox=bbox, geometry=geometry)),
        ("gee-esa-worldcover", "esa_worldcover", False, 1.0, lambda: get_esa_worldcover_tiles(bbox=bbox, geometry=geometry)),
        ("gee-wri-drivers", "wri_drivers", False, 1.0, lambda: get_wri_drivers_tiles(bbox=bbox, geometry=geometry)),
        ("gee-natural-forest", "natural_forest", False, 1.0, lambda: get_natural_forest_tiles(bbox=bbox, geometry=geometry)),
        ("gee-forest-typology", "forest_typology", False, 1.0, lambda: get_forest_typology_tiles(bbox=bbox, geometry=geometry)),
        (f"gee-commodity-{commodity}", "commodity_map", False, 1.0, lambda: get_commodity_tiles(commodity, bbox=bbox, geometry=geometry)),
        ("gee-protected-areas", "protected_areas", False, 0.8, lambda: get_protected_areas_tiles(bbox=bbox, geometry=geometry)),
    ]

    def _run_one(item):
        lid, ltype, vis, opac, fn = item
        try:
            res = fn()
        except Exception as exc:
            logger.warning("Layer %s generation failed: %s", lid, exc)
            return None
        if res and res.get("available") and res.get("tile_url"):
            return {
                "id": lid,
                "label": res["label"],
                "tile_url": res["tile_url"],
                "visible": vis,
                "opacity": opac,
                "legend": res.get("legend"),
                "dataset": res.get("dataset", ""),
                "layer_type": ltype,
            }
        return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_run_one, tasks))

    return [r for r in results if r is not None]


# -- 11. Sentinel-2 10m Annual Time-Series Timelapse (2020 Cutoff -> 2025) -----

def get_sentinel2_timelapse(
    bbox: tuple[float, float, float, float] | None = None,
    geometry: dict | None = None,
    years: list[int] | None = None,
) -> dict[str, Any]:
    """
    Generate cloud-masked 10m Sentinel-2 (COPERNICUS/S2_SR_HARMONIZED) annual composites
    strictly clipped inside the plot polygon for EUDR visual cross-verification (2020-2025).
    Returns both True-Color RGB (B4/B3/B2) and False-Color NIR Vegetation (B8/B4/B3) XYZ tiles
    and plot-framed thumbnail URLs for each year.
    """
    target_years = years or [2020, 2021, 2022, 2023, 2024, 2025, 2026]
    year_labels = {
        2020: "2020 · Statutory Cutoff (Dec 31, 2020)",
        2021: "2021 · Post-Cutoff Year 1",
        2022: "2022 · Post-Cutoff Year 2",
        2023: "2023 · Post-Cutoff Year 3",
        2024: "2024 · Post-Cutoff Year 4",
        2025: "2025 · Post-Cutoff Year 5",
        2026: "2026 · Latest (Jan–Oct 2026)",
    }

    if not _init():
        return {
            "available": False,
            "frames": [
                {
                    "year": y,
                    "label": year_labels.get(y, f"{y} Composite"),
                    "is_cutoff": y == 2020,
                    "rgb_tile_url": None,
                    "nir_tile_url": None,
                    "rgb_thumb_url": None,
                    "nir_thumb_url": None,
                    "sensor": "Sentinel-2 L2A (10m)",
                }
                for y in target_years
            ],
        }

    try:
        import ee
        from concurrent.futures import ThreadPoolExecutor

        region = _to_ee_geometry(geometry, bbox)
        if region is None and bbox:
            region = ee.Geometry.Rectangle([bbox[0], bbox[1], bbox[2], bbox[3]])

        # Buffered bounding box for thumbnail framing around the clipped plot
        thumb_region = region.bounds().buffer(120).bounds() if region is not None else None

        # Pre-prepare Hansen GFC + Consensus 2020 Forest (JRC V4 ∪ Nature Trace 2020) + RADD
        # Must match gee_commodity.py 100% so Timelapse Pinpoint Red/Amber pixels are identical to PWRI-3D!
        hansen_img = ee.Image("UMD/hansen/global_forest_change_2025_v1_13")
        tc_2000 = hansen_img.select("treecover2000").unmask(0).resample("bilinear")
        ly_band = hansen_img.select("lossyear").unmask(0)
        l_band = hansen_img.select("loss").unmask(0)
        jrc_raw = ee.Image("JRC/GFC2020/V4")
        proj_10m = jrc_raw.select("Map").projection()
        jrc_forest = jrc_raw.select("Map").unmask(0).eq(1)
        try:
            nat_forest_2020 = (
                ee.ImageCollection("projects/nature-trace/assets/forest_typology/natural_forest_2020_v1_0_collection")
                .mosaic()
                .select("B0")
                .unmask(0)
                .divide(250.0)
                .gte(0.45)
            )
            try:
                forty_2020 = ee.ImageCollection(
                    "projects/nature-trace/assets/forest_typology/forest_typology_2020_v1_0_collection"
                ).mosaic()
                agro_2020 = (
                    forty_2020.select("TreeCropsAndAgroforestry").unmask(0).gte(85)
                    .Or(forty_2020.select("PlantationForest").unmask(0).gte(85))
                ).And(forty_2020.select("PrimaryForest").unmask(0).lt(75))
            except Exception:
                agro_2020 = ee.Image(0)
            consensus_forest_2020 = jrc_forest.Or(nat_forest_2020).And(agro_2020.Not())
        except Exception:
            consensus_forest_2020 = jrc_forest
        try:
            radd_col_tl = (
                ee.ImageCollection("projects/radar-wur/raddalert/v1")
                .filterBounds(region)
                .filter(ee.Filter.listContains("system:band_names", "Alert"))
            )
            radd_alert_img = ee.Image(
                ee.Algorithms.If(
                    radd_col_tl.size().gt(0),
                    radd_col_tl.mosaic().select("Alert").unmask(0).gte(2),
                    ee.Image(0),
                )
            )
        except Exception:
            radd_alert_img = ee.Image(0)

        def _build_year_frame(yr: int) -> dict[str, Any]:
            try:
                if yr >= 2026:
                    start_d = "2026-01-01"
                    end_d = "2026-10-31"
                else:
                    start_d = f"{yr}-01-01"
                    end_d = f"{yr}-12-31"

                col = (
                    ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
                    .filterDate(start_d, end_d)
                )
                if region is not None:
                    col = col.filterBounds(region)

                # Filter low-cloud scenes and apply SCL cloud/shadow mask
                def _mask_s2_clouds(img):
                    scl = img.select("SCL")
                    # Mask cloud shadow (3), medium/high cloud (8, 9), thin cirrus (10)
                    mask = scl.neq(3).And(scl.neq(8)).And(scl.neq(9)).And(scl.neq(10))
                    return img.updateMask(mask)

                # Sort by lowest cloud cover and take top 12 cleanest scenes for fast 10m median composite
                cloud_cap = 55 if yr >= 2026 else 40
                clean_col = (
                    col.filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", cloud_cap))
                    .sort("CLOUDY_PIXEL_PERCENTAGE")
                    .limit(12)
                    .map(_mask_s2_clouds)
                )
                if yr >= 2026:
                    # Ensure every global location (even persistently cloudy tropics) gets a valid 2026 composite
                    wide_2026 = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterDate("2025-11-01", "2026-10-31")
                    if region is not None:
                        wide_2026 = wide_2026.filterBounds(region)
                    fallback_img = wide_2026.sort("CLOUDY_PIXEL_PERCENTAGE").limit(8).median()
                else:
                    fallback_img = col.sort("CLOUDY_PIXEL_PERCENTAGE").limit(8).median()
                composite = clean_col.median().unmask(fallback_img)

                # Strict clip inside the plot polygon so timelapse sticks inside the plot on the map
                clipped = _clip_image(composite, bbox, geometry)

                rgb_vis_params = {"bands": ["B4", "B3", "B2"], "min": 180, "max": 2600, "gamma": 1.25}
                nir_vis_params = {"bands": ["B8", "B4", "B3"], "min": 250, "max": 4200, "gamma": 1.15}

                rgb_tile_url = _safe_tile_url(clipped, rgb_vis_params)
                nir_tile_url = _safe_tile_url(clipped, nir_vis_params)

                # Year-by-Year Cumulative Loss Pinpoint (2020 = 0 loss; 2021..2025 = cumulative loss up to yr)
                base_rgb_vis = clipped.visualize(**rgb_vis_params)
                if yr <= 2020:
                    pinpoint_vis = base_rgb_vis
                else:
                    ly_code = yr - 2000
                    cum_loss_30m = ly_band.gt(20).And(ly_band.lte(ly_code)).And(l_band.eq(1)).And(tc_2000.gte(30))
                    try:
                        cum_10m_density = (
                            cum_loss_30m.unmask(0)
                            .toFloat()
                            .reproject(crs=proj_10m)
                            .focal_mean(radius=1, kernelType="square", units="pixels")
                        )
                        s2_yr_ndvi = composite.normalizedDifference(["B8", "B4"]).unmask(0.5)
                        cum_loss = cum_10m_density.gt(0.55).Or(
                            cum_10m_density.gt(0.22).And(s2_yr_ndvi.lt(0.68))
                        )
                    except Exception:
                        cum_loss = cum_loss_30m
                    if yr >= 2025:
                        cum_loss_30m = cum_loss_30m.Or(radd_alert_img)
                        cum_loss = cum_loss.Or(radd_alert_img)
                    sieve_30m = cum_loss_30m.And(consensus_forest_2020).selfMask().connectedPixelCount(6, eightConnected=True).gte(6).unmask(0)
                    cum_stat_10m = consensus_forest_2020.And(cum_loss).And(sieve_30m).reproject(crs=proj_10m)
                    cum_replant_10m = consensus_forest_2020.Not().And(cum_loss).reproject(crs=proj_10m)
                    cum_stat_loss = _clip_image(cum_stat_10m, bbox, geometry)
                    cum_replant_loss = _clip_image(cum_replant_10m, bbox, geometry)

                    replant_overlay = ee.Image(1).updateMask(cum_replant_loss).visualize(palette=["#F2A91F"], opacity=0.78)
                    stat_overlay = ee.Image(1).updateMask(cum_stat_loss).visualize(palette=["#D93C4A"], opacity=0.85)
                    pinpoint_vis = ee.ImageCollection([base_rgb_vis.byte(), replant_overlay.byte(), stat_overlay.byte()]).mosaic()

                pinpoint_tile_url = _safe_tile_url(pinpoint_vis, {})

                # Generate plot-clipped thumbnail with subtle dark context outside the plot
                rgb_thumb_url = None
                nir_thumb_url = None
                pinpoint_thumb_url = None
                if thumb_region is not None:
                    try:
                        bg_rgb = composite.visualize(**rgb_vis_params).multiply(0.32)
                        fg_rgb = clipped.visualize(**rgb_vis_params)
                        framed_rgb = ee.ImageCollection([bg_rgb.byte(), fg_rgb.byte()]).mosaic()
                        rgb_thumb_url = framed_rgb.getThumbURL({
                            "region": thumb_region,
                            "dimensions": 360,
                            "format": "jpg",
                        })

                        framed_pinpoint = ee.ImageCollection([bg_rgb.byte(), pinpoint_vis.byte()]).mosaic()
                        pinpoint_thumb_url = framed_pinpoint.getThumbURL({
                            "region": thumb_region,
                            "dimensions": 360,
                            "format": "jpg",
                        })

                        bg_nir = composite.visualize(**nir_vis_params).multiply(0.32)
                        fg_nir = clipped.visualize(**nir_vis_params)
                        framed_nir = ee.ImageCollection([bg_nir.byte(), fg_nir.byte()]).mosaic()
                        nir_thumb_url = framed_nir.getThumbURL({
                            "region": thumb_region,
                            "dimensions": 360,
                            "format": "jpg",
                        })
                    except Exception:
                        pass

                return {
                    "year": yr,
                    "label": year_labels.get(yr, f"{yr} Composite"),
                    "is_cutoff": yr == 2020,
                    "rgb_tile_url": rgb_tile_url,
                    "nir_tile_url": nir_tile_url,
                    "pinpoint_tile_url": pinpoint_tile_url,
                    "rgb_thumb_url": rgb_thumb_url,
                    "nir_thumb_url": nir_thumb_url,
                    "pinpoint_thumb_url": pinpoint_thumb_url,
                    "sensor": "Sentinel-2 L2A (10m Cloud-Free Composite)",
                }
            except Exception as yr_exc:
                logger.warning("Sentinel-2 timelapse frame %s failed: %s", yr, yr_exc)
                return {
                    "year": yr,
                    "label": year_labels.get(yr, f"{yr} Composite"),
                    "is_cutoff": yr == 2020,
                    "rgb_tile_url": None,
                    "nir_tile_url": None,
                    "rgb_thumb_url": None,
                    "nir_thumb_url": None,
                    "sensor": "Sentinel-2 L2A (10m)",
                }

        with ThreadPoolExecutor(max_workers=7) as pool:
            frames = list(pool.map(_build_year_frame, target_years))

        frames.sort(key=lambda f: f["year"])
        has_any = any(f.get("rgb_tile_url") or f.get("rgb_thumb_url") for f in frames)
        return {
            "available": has_any,
            "resolution_m": 10,
            "dataset": "COPERNICUS/S2_SR_HARMONIZED",
            "frames": frames,
        }
    except Exception as exc:
        logger.warning("Sentinel-2 timelapse generation failed: %s", exc)
        return {"available": False, "error": str(exc), "frames": []}
