"""EUDR Pydantic models - EU Deforestation Regulation (EU) 2023/1115"""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional, Union
from pydantic import BaseModel, Field

from .agents.models import SupervisorConsensus


# --- Enums --------------------------------------------------------------------

class EUDRCommodity(str, Enum):
    cattle    = "cattle"
    cocoa     = "cocoa"
    coffee    = "coffee"
    palm_oil  = "palm_oil"
    soya      = "soya"
    wood      = "wood"
    rubber    = "rubber"


class EUDRRiskLevel(str, Enum):
    compliant          = "compliant"
    low_risk           = "low_risk"
    at_risk            = "at_risk"
    non_compliant      = "non_compliant"
    insufficient_data  = "insufficient_data"


class EUDRCountryRisk(str, Enum):
    standard = "standard"
    low      = "low"
    high     = "high"


# --- Geometry -----------------------------------------------------------------

class PolygonGeometry(BaseModel):
    type: Literal["Polygon"]
    coordinates: list[list[list[float]]]

class MultiPolygonGeometry(BaseModel):
    type: Literal["MultiPolygon"]
    coordinates: list[list[list[list[float]]]]

class PointGeometry(BaseModel):
    type: Literal["Point"]
    coordinates: list[float]


# --- Plot ---------------------------------------------------------------------

class EUDRPlot(BaseModel):
    plot_id: str
    name: Optional[str] = None
    commodity: EUDRCommodity
    country_code: str                    # ISO 3166-1 alpha-2
    country_name: str
    geometry: dict[str, Any]             # GeoJSON geometry object
    area_ha: Optional[float] = None
    declared_net_mass_kg: Optional[float] = None
    supplier_name: Optional[str] = None
    reference_date: Optional[str] = None
    uploaded_at: str


class EUDRPlotUploadRequest(BaseModel):
    """Request body for POST /eudr/plots"""
    commodity: EUDRCommodity
    country_code: str
    country_name: str
    geometry: dict[str, Any]             # GeoJSON Polygon / MultiPolygon
    name: Optional[str] = None
    supplier_name: Optional[str] = None
    reference_date: Optional[str] = None
    area_ha: Optional[float] = None
    declared_net_mass_kg: Optional[float] = None


# --- Findings ----------------------------------------------------------------

class DeforestationFinding(BaseModel):
    plot_id: str
    has_deforestation: bool
    forest_cover_2000_pct: float = 0.0
    pre_cutoff_loss_pct: float = 0.0
    forest_cover_2020_pct: float = 0.0
    jrc_forest_cover_2020_pct: float = 0.0       # European Commission JRC GFC2020 10m official baseline
    forest_loss_pct: float = 0.0
    forest_loss_ha: float = 0.0
    radd_alert_pct: float = 0.0                 # Sentinel-1 Radar RADD near-real-time disturbance
    natural_forest_pct: float = 0.0
    dominant_forest_type: str = ""
    dominant_loss_driver: str = ""
    commodity_confirmed: bool = False
    commodity_coverage_pct: float = 0.0
    is_plantation_replanting_exemption: bool = False
    statutory_determination: str = ""
    # -- Pixel-Wise Raster Intersection (PWRI) & Plot Carve-Out Metrics ----------
    total_parcel_ha: float = 0.0
    statutory_deforestation_ha: float = 0.0      # True intersection: Post-2020 loss and JRC Forest 2020 (Art. 3(a))
    plantation_replanting_ha: float = 0.0        # Post-2020 loss in Non-Forest Plantation (Art. 2(5))
    silviculture_replanting_ha: float = 0.0      # Post-2020 loss in Managed Planted Forest (Art. 2(3)/2(7))
    is_silviculture_exemption: bool = False      # True if harvesting is lawful rotational silviculture
    non_agronomic_ha: float = 0.0                # Class 4: Urban / Built-Up / Water / Bare (ESA WorldCover 10m)
    non_agronomic_pct: float = 0.0               # Percentage of parcel in non-productive urban/water/no-data class
    confidence_score_pct: float = 96.4           # Statistical Multi-Sensor Consensus Confidence Score (%)
    confidence_margin_pct: float = 1.4           # 95% Confidence Interval Margin of Error (± %)
    active_sensors_count: int = 6                # Count of active independent EO sensors (out of 6)
    compliant_ha: float = 0.0                    # Compliant agricultural / managed land area
    spatial_compliance_pct: float = 100.0        # Continuous spatial compliance percentage
    carveout_eligible_ha: float = 0.0            # Segregation area under EUDR Art. 9 & May 2026 Guidance
    mmu_filtered_loss_ha: float = 0.0            # Contiguous loss patches >= 0.5 ha (FAO MMU Art. 2(4))
    mean_elevation_m: float = 0.0                # NASA SRTM / Copernicus DEM 30m mean elevation (m ASL)
    mean_slope_deg: float = 0.0                  # NASA SRTM / Copernicus DEM 30m mean terrain slope (degrees)
    canopy_height_mean_m: float = 0.0            # 2020 Cutoff 10m mean canopy height (ETH/GEDI, m)
    canopy_height_2026_m: float = 0.0            # Oxeous Δ3D derived 2026 live canopy height (S1 VH + S2 SWIR, m)
    canopy_height_delta_m: float = 0.0           # Oxeous Δ3D net vertical canopy change 2020->2026 (m)
    canopy_loss_mean_drop_m: float = 0.0         # Mean vertical height collapse inside disturbed patches (m)
    aboveground_carbon_tco2e: float = 0.0        # Total standing 2026 parcel carbon stock (IPCC allometric tCO2e)
    aboveground_biomass_tonnes: float = 0.0      # Total standing 2026 dry aboveground woody biomass (tonnes DM)
    standing_timber_volume_m3: float = 0.0       # Merchantable standing roundwood volume for timber plots (m3)
    estimated_annual_yield_kg: float = 0.0       # Satellite-adjusted expected annual clean harvest (kg/yr)
    max_plausible_harvest_kg: float = 0.0        # Satellite-adjusted biological anti-laundering ceiling (kg/yr)
    satellite_vigor_factor: float = 1.0          # 10m crop/stand density & 3D canopy vigor multiplier
    is_yield_laundering_detected: bool = False   # True if declared shipment weight exceeds biological ceiling
    carbon_loss_tco2e: float = 0.0               # Post-2020 carbon stock emissions from 3D canopy loss (tCO2e)
    canopy_height_p90_m: float = 0.0             # 90th-percentile dominant upper-canopy stand height (m)
    canopy_height_sd_m: float = 0.0              # 1-sigma LiDAR calibration uncertainty (± m)
    tall_canopy_2020_pct: float = 0.0            # % of parcel exceeding EUDR Art. 2(4) >5m statutory tree height
    degradation_status: str = ""                 # EUDR Art. 2(7) Forest Degradation vs Art. 2(3) Selective Thinning
    perimeter_halo_loss_pct: float = 0.0         # 500m external spatial halo ring disturbance %
    perimeter_km: float = 0.0                    # Exact WGS84 ellipsoidal geodesic perimeter (km)
    compactness_index: float = 0.0               # Polsby-Popper parcel shape compactness (0.0-1.0)
    agro_climatic_biome: str = ""                # Global latitude agro-climatic forest biome
    intersection_tile_url: Optional[str] = None
    pwri_classified_tile_url: Optional[str] = None # Live 4-Class Discrete Classified Output Raster Map Tile
    pwri_3d_breakdown: Optional[dict[str, Any]] = None # Full Tri-Axial Tensor & Legal Map Algebra Metrics
    sha256_merkle_provenance: Optional[str] = None # Cryptographic proof of the spatial raster tensor
    loss_years: list[int] = Field(default_factory=list)
    confidence: str = "medium"                  # high | medium | low
    data_sources: list[str] = Field(default_factory=list)
    acquisition_dates: list[str] = Field(default_factory=list)
    ndvi_before: Optional[float] = None
    ndvi_after: Optional[float] = None


class LegalityFinding(BaseModel):
    plot_id: str
    overlaps_protected_area: bool = False
    protected_area_overlap_pct: float = 0.0     # Percentage of plot overlapping protected areas
    is_strict_protected_area: bool = False      # True if IUCN Category I-IV (Strict Nature Reserve / National Park)
    protected_area_names: list[str] = Field(default_factory=list)
    protected_area_categories: list[str] = Field(default_factory=list)
    country_risk_level: EUDRCountryRisk = EUDRCountryRisk.standard
    issues: list[str] = Field(default_factory=list)


# --- Risk Assessment ---------------------------------------------------------

class EUDRRiskAssessment(BaseModel):
    plot_id: str
    overall_risk: EUDRRiskLevel
    risk_score: float = Field(ge=0, le=100)
    deforestation: DeforestationFinding
    legality: LegalityFinding
    commodity_risk_factors: list[str] = Field(default_factory=list)
    assessment_date: str
    assessor: str = "oxeous-automated"
    requires_human_review: bool = False
    summary: str = ""
    multi_agent_consensus: Optional[SupervisorConsensus] = None


# --- Due Diligence Statement --------------------------------------------------

class EUDRDueDiligenceStatement(BaseModel):
    dds_id: str
    created_at: str
    operator_name: Optional[str] = None
    commodity: EUDRCommodity
    country_of_production: str
    reference_period: dict[str, str]
    plots: list[EUDRRiskAssessment]
    overall_status: EUDRRiskLevel
    mitigation_measures: list[str] = Field(default_factory=list)
    data_provenance: list[str] = Field(default_factory=list)
    generated_by: str = "Oxeous EUDR Platform"
    regulation_reference: str = "EU 2023/1115"


# --- Analysis request/response ------------------------------------------------

class EUDRAnalysisRequest(BaseModel):
    plot: EUDRPlot
    check_deforestation: bool = True
    check_legality: bool = True
    generate_dds: bool = False


class GEEMapLayer(BaseModel):
    """A real satellite-derived XYZ raster or GeoJSON vector layer for frontend rendering."""
    id: str
    label: str
    tile_url: str = ""                   # MapLibre-compatible XYZ tile URL (empty for pure GeoJSON vector layers)
    geojson_data: Optional[dict[str, Any]] = None
    visible: bool = False
    opacity: float = 1.0
    legend: Optional[dict[str, Any]] = None
    dataset: str = ""                    # Asset / sensor provenance
    layer_type: str = ""                 # e.g. hansen_loss, forest_typology, ftw_boundaries


class EUDRAnalysisResponse(BaseModel):
    request_id: str
    plot: EUDRPlot
    risk_assessment: EUDRRiskAssessment
    dds: Optional[EUDRDueDiligenceStatement] = None
    tile_url: Optional[str] = None
    deforestation_geojson: Optional[dict[str, Any]] = None
    carveout_geojson: Optional[dict[str, Any]] = None
    explanation: str
    follow_up_suggestions: list[str] = Field(default_factory=list)
    # Real GEE satellite map layers - rendered as raster overlays in MapLibre
    map_layers: list[GEEMapLayer] = Field(default_factory=list)

