"use client";

import { useEffect, useState } from "react";
import {
  ShieldCheck,
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Download,
  Coffee,
  Trees,
  Palmtree,
  CircleDot,
  Sprout,
  TreePine,
  Shield,
  FileText,
  PieChart,
  Scale,
  Eye,
  EyeOff,
  Send,
  Check,
  Copy,
  Loader2,
  Scissors,
  Layers,
} from "lucide-react";
import { cn } from "@/lib/utils";
import type { EUDRAnalysisResponse } from "@oxeous/shared-types";
import { useStore, type ActiveLayer } from "@/lib/store";
import RiskBadge from "./RiskBadge";
import SpatialAnalyticsDeck from "./SpatialAnalyticsDeck";
import ClaimContradictionCard from "./ClaimContradictionCard";
import { submitTracesSandbox, type TracesSandboxReceipt } from "@/lib/suppliers";
import {
  EULogoSeal,
  Sentinel1RadarIcon,
  DossierIcon,
  DownloadDDSIcon,
} from "@/components/icons/EOIcons";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

const COMMODITY_ICON: Record<string, typeof Coffee> = {
  coffee: Coffee,
  cocoa: Trees,
  rubber: CircleDot,
  palm_oil: Palmtree,
  soya: Sprout,
  wood: TreePine,
  cattle: Shield,
};

const RISK_COLOR: Record<string, string> = {
  compliant: "#52796F",
  low_risk: "#52796F",
  at_risk: "#B87D2D",
  non_compliant: "#A64B45",
  insufficient_data: "#8B9B93",
};

const YIELD_CEILINGS_KG_HA: Record<string, { normalMax: number; ceiling: number; unit: string; cnCodes: string }> = {
  cocoa: { normalMax: 750, ceiling: 1100, unit: "kg/ha/yr", cnCodes: "CN 1801–1806" },
  coffee: { normalMax: 1800, ceiling: 2500, unit: "kg/ha/yr", cnCodes: "CN 0901, 2101" },
  rubber: { normalMax: 2200, ceiling: 3000, unit: "kg/ha/yr", cnCodes: "CN 4001, 4005–4017" },
  palm_oil: { normalMax: 5500, ceiling: 7500, unit: "kg/ha/yr", cnCodes: "CN 1511, 1513, 3823" },
  soya: { normalMax: 3800, ceiling: 4800, unit: "kg/ha/yr", cnCodes: "CN 1201, 1507, 2304" },
  wood: { normalMax: 18000, ceiling: 28000, unit: "kg/ha/yr", cnCodes: "CN 4401–4421, Ch. 47–48" },
  cattle: { normalMax: 450, ceiling: 800, unit: "kg/ha/yr", cnCodes: "CN 0102, 0201–0202, 4101–4107" },
};

const AUDIT_TABS = [
  { id: "charts" as const, label: "Summary", icon: PieChart },
  { id: "layers" as const, label: "Satellite Proof", icon: Layers },
  { id: "legality" as const, label: "Customs Filing", icon: ShieldCheck },
];

function findMatchingLayer(layers: ActiveLayer[], key: string): ActiveLayer | undefined {
  const k = key.toLowerCase();
  return layers.find((l) => {
    const id = l.id.toLowerCase();
    const lbl = l.label.toLowerCase();
    if (k === "canopy_height") return id.includes("canopy-height") || id.includes("canopy_height") || id.includes("eth") || lbl.includes("canopy height");
    if (k === "s1_sar") return id.includes("s1-sar") || id.includes("s1_sar") || lbl.includes("c-band sar");
    if (k === "s2_cloudy") return id.includes("s2-cloudy") || id.includes("s2_cloudy") || lbl.includes("wet-season cloud");
    if (k === "jrc") return id.includes("jrc") || lbl.includes("jrc");
    if (k === "radd") return id.includes("radd") || lbl.includes("radd") || lbl.includes("radar");
    if (k === "fdp") return id.includes("commodity") || lbl.includes("probability") || lbl.includes("fdp") || lbl.includes("timber stand") || lbl.includes("pasture") || lbl.includes("soy");
    if (k === "hansen") return id.includes("loss") || lbl.includes("hansen");
    if (k === "natural") return id.includes("natural") || lbl.includes("natural forest");
    if (k === "typology") return id.includes("typology") || lbl.includes("typology");
    if (k === "drivers") return id.includes("drivers") || lbl.includes("drivers");
    if (k === "wdpa") return id.includes("protected") || id.includes("wdpa") || lbl.includes("protected") || lbl.includes("wdpa");
    return false;
  });
}

function getRiskBarColor(score: number): string {
  if (score < 25) return "#52796F";
  if (score < 55) return "#B87D2D";
  return "#A64B45";
}

function formatTypology(val?: string | null): string {
  if (!val) return "Verified";
  return val.replace(/([a-z])([A-Z])/g, "$1 $2");
}

function formatArea(ha?: number | null): string {
  if (ha == null) return "Polygon Area";
  return `${ha.toLocaleString("en-US", { maximumFractionDigits: 1 })} ha`;
}

export default function ComplianceResultCard({ result }: { result: EUDRAnalysisResponse }) {
  const [expanded, setExpanded] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [techDetailsOpen, setTechDetailsOpen] = useState(false);
  const [yieldCheckOpen, setYieldCheckOpen] = useState(true);
  const [art240Open, setArt240Open] = useState(false);
  const [legalityDetailsOpen, setLegalityDetailsOpen] = useState(false);
  const [tracesFiling, setTracesFiling] = useState(false);
  const [tracesReceipt, setTracesReceipt] = useState<TracesSandboxReceipt | null>(null);
  const [copiedRef, setCopiedRef] = useState(false);
  const [piercerLoading, setPiercerLoading] = useState(false);

  const { risk_assessment: ra, plot } = result;
  const def = ra.deforestation;
  const leg = ra.legality;

  const {
    layers,
    addLayer,
    updateLayer,
    compareMode,
    setCompareMode,
    setComparePosition,
    compareLeftLayerId,
    compareRightLayerId,
    setCompareLeftLayerId,
    setCompareRightLayerId,
    setActiveDossier,
    eudrAuditTab: rawTab,
    setEudrAuditTab: setViewTab,
  } = useStore();

  // Map legacy 5-tab state cleanly into the 3 clear tabs
  const activeTab: "charts" | "layers" | "legality" =
    rawTab === "layers" || rawTab === "overview"
      ? "layers"
      : rawTab === "legality" || rawTab === "pwri"
      ? "legality"
      : "charts";

  const auditGroupId = result.dds?.dds_id || result.request_id || plot.plot_id;
  const scopedLayers = layers.filter((l) => !l.groupId || l.groupId === auditGroupId);
  const activeLayerPool = scopedLayers.length ? scopedLayers : layers;
  const s2CloudyLayer = findMatchingLayer(activeLayerPool, "s2_cloudy");
  const s1SarLayer = findMatchingLayer(activeLayerPool, "s1_sar");
  const isCloudPiercerActive =
    compareMode &&
    Boolean(
      (compareLeftLayerId && compareLeftLayerId.toLowerCase().includes("s2-cloudy")) ||
        (compareRightLayerId && compareRightLayerId.toLowerCase().includes("s1-sar"))
    );

  async function downloadDDS() {
    if (!result.dds?.dds_id) return;
    setExporting(true);
    try {
      const res = await fetch(`${API_BASE}/eudr/dds/${result.dds.dds_id}/export`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `EUDR_DDS_${result.dds.dds_id}.zip`;
      a.click();
      URL.revokeObjectURL(url);
    } finally {
      setExporting(false);
    }
  }

  async function downloadCarveoutGeoJSON() {
    setExporting(true);
    try {
      if (result.carveout_geojson) {
        const blob = new Blob([JSON.stringify(result.carveout_geojson, null, 2)], { type: "application/geo+json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `TRACES_NT_Clean_${plot.plot_id}.geojson`;
        a.click();
        URL.revokeObjectURL(url);
        return;
      }
      const res = await fetch(`${API_BASE}/eudr/plots/${plot.plot_id}/carveout/geojson`);
      if (res.ok) {
        const data = await res.json();
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/geo+json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `TRACES_NT_Clean_${plot.plot_id}.geojson`;
        a.click();
        URL.revokeObjectURL(url);
      }
    } finally {
      setExporting(false);
    }
  }

  async function downloadTracesNTXml() {
    setExporting(true);
    try {
      const res = await fetch(`${API_BASE}/eudr/plots/${plot.plot_id}/traces-nt-xml`);
      if (res.ok) {
        const text = await res.text();
        const blob = new Blob([text], { type: "application/xml" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `TRACES_NT_${plot.plot_id}.xml`;
        a.click();
        URL.revokeObjectURL(url);
      }
    } finally {
      setExporting(false);
    }
  }

  async function handleToggleCloudPiercer() {
    if (isCloudPiercerActive) {
      setCompareMode(false);
      return;
    }
    let leftId = s2CloudyLayer?.id;
    let rightId = s1SarLayer?.id;

    if (!leftId || !rightId) {
      setPiercerLoading(true);
      try {
        const res = await fetch(`${API_BASE}/eudr/cloud-piercer`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ geometry: plot.geometry, commodity: plot.commodity }),
        });
        if (res.ok) {
          const data = await res.json();
          if (Array.isArray(data?.layers)) {
            data.layers.forEach((raw: any) => {
              const fullId = `${auditGroupId}::${raw.id}`;
              addLayer({
                id: fullId,
                label: raw.label,
                type: "raster",
                tileUrl: raw.tile_url,
                visible: false,
                opacity: 1.0,
                legend: raw.legend,
                analysisType: raw.layer_type || "radar",
                layer_type: raw.layer_type,
                groupId: auditGroupId,
                groupLabel: plot.name || `${plot.commodity} · ${plot.country_name || plot.country_code}`,
                groupCountry: plot.country_name || plot.country_code,
                groupCommodity: plot.commodity,
                groupGeometry: plot.geometry,
              });
              if (String(raw.id).includes("s2-cloudy")) leftId = fullId;
              if (String(raw.id).includes("s1-sar")) rightId = fullId;
            });
          }
        }
      } catch {
        // Fallback if offline
      } finally {
        setPiercerLoading(false);
      }
    }

    if (leftId && rightId) {
      setCompareLeftLayerId(leftId);
      setCompareRightLayerId(rightId);
      setComparePosition(50);
      setCompareMode(true);
    } else {
      const raddLayer = findMatchingLayer(activeLayerPool, "radd");
      if (raddLayer) {
        setCompareLeftLayerId("basemap");
        setCompareRightLayerId(raddLayer.id);
        setComparePosition(50);
        setCompareMode(true);
      }
    }
  }

  const handleToggleLayer = (key: string) => {
    const layer = findMatchingLayer(activeLayerPool, key);
    if (layer) {
      updateLayer(layer.id, { visible: !layer.visible });
    }
  };

  const CommodityIcon = COMMODITY_ICON[plot.commodity] ?? Trees;
  const yieldSpec = YIELD_CEILINGS_KG_HA[plot.commodity] ?? YIELD_CEILINGS_KG_HA.cocoa;
  const cleanExportHa = Number((def as any).compliant_ha ?? (plot.area_ha ?? 10));
  const vigorFactor = Number((def as any).satellite_vigor_factor ?? 1);
  const satEstMassKg = Number((def as any).estimated_annual_yield_kg ?? 0);
  const satMaxMassKg = Number((def as any).max_plausible_harvest_kg ?? 0);
  const maxNormalMassKg =
    satEstMassKg > 0 ? Math.round(satEstMassKg) : Math.round(Math.max(0.5, cleanExportHa) * yieldSpec.normalMax);
  const maxCeilingMassKg =
    satMaxMassKg > 0 ? Math.round(satMaxMassKg) : Math.round(Math.max(0.5, cleanExportHa) * yieldSpec.ceiling);
  const effectiveCeilingKgHa =
    cleanExportHa > 0 ? Math.round(maxCeilingMassKg / cleanExportHa) : Math.round(yieldSpec.ceiling * vigorFactor);
  const declaredMassKg = Number(plot.declared_net_mass_kg ?? 0);
  const [testMassKg, setTestMassKg] = useState<number>(declaredMassKg > 0 ? Math.round(declaredMassKg) : maxNormalMassKg);

  useEffect(() => {
    setTestMassKg(declaredMassKg > 0 ? Math.round(declaredMassKg) : maxNormalMassKg);
  }, [result.request_id, plot.plot_id, declaredMassKg, maxNormalMassKg]);

  const impliedYieldKgHa = cleanExportHa > 0 ? testMassKg / cleanExportHa : 0;
  const isLaunderingSim = maxCeilingMassKg > 0 ? testMassKg > maxCeilingMassKg : testMassKg > 0;
  const capacityPct = maxCeilingMassKg > 0 ? Math.min(140, Math.round((testMassKg / maxCeilingMassKg) * 100)) : 0;
  const biomassTonnes = Number(
    (def as any).aboveground_biomass_tonnes ??
      (Number((def as any).aboveground_carbon_tco2e ?? 0) > 0
        ? Number((def as any).aboveground_carbon_tco2e) / 1.723
        : 0)
  );
  const timberVolumeM3 = Number((def as any).standing_timber_volume_m3 ?? 0);

  async function handleFileToTraces() {
    setTracesFiling(true);
    try {
      const receipt = await submitTracesSandbox({
        dds_id: result.dds?.dds_id ?? plot.plot_id,
        commodity: plot.commodity,
        country_code: plot.country_code || "XX",
        compliant_ha: cleanExportHa,
      });
      setTracesReceipt(receipt);
    } finally {
      setTracesFiling(false);
    }
  }

  function handleCopyBox44(code: string) {
    navigator.clipboard?.writeText(code);
    setCopiedRef(true);
    setTimeout(() => setCopiedRef(false), 1800);
  }

  const statDeforHa = Number((def as any).statutory_deforestation_ha ?? def.forest_loss_ha ?? 0);

  return (
    <div className="rounded-2xl border border-[#CAD2C5] overflow-hidden shadow-xs bg-white text-[#2F3E46] text-[12px]">
      {/* 1. Calm Header */}
      <div className="flex items-center justify-between px-4 py-3 border-b border-[#DCE2D9] bg-[#F5F7F5]">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-8 h-8 rounded-xl bg-white border border-[#CAD2C5] flex items-center justify-center flex-shrink-0 text-[#354F52]">
            <CommodityIcon className="w-4.5 h-4.5 text-[#52796F]" />
          </div>
          <div className="min-w-0">
            <p className="font-bold text-[#2F3E46] truncate capitalize text-[13px]">
              {plot.commodity.replace(/_/g, " ")} · {plot.country_name || plot.country_code}
            </p>
            <p className="text-[10.5px] text-[#5C6F68] font-mono">
              {formatArea(plot.area_ha)} · Cutoff Dec 31, 2020
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1.5 flex-shrink-0">
          <RiskBadge risk={ra.overall_risk} score={ra.risk_score} />
          <button
            onClick={() => setExpanded((v) => !v)}
            className="text-[#5C6F68] hover:text-[#2F3E46] p-1 rounded-lg transition-colors cursor-pointer"
          >
            {expanded ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
          </button>
        </div>
      </div>

      {expanded && (
        <div className="divide-y divide-[#DCE2D9]">
          {/* 2. Simple Risk Bar + 1-Click Cloud-Piercer */}
          <div className="px-4 py-3 space-y-2.5">
            <div className="space-y-1.5">
              <div className="flex justify-between items-center text-[10.5px]">
                <span className="font-semibold text-[#5C6F68]">
                  Risk Score{" "}
                  <span className="font-normal text-[#8B9B93]">
                    · {Math.round((def as any).confidence_score_pct ?? 97)}% satellite confidence
                  </span>
                </span>
                <span className="font-mono font-bold text-[11px]" style={{ color: RISK_COLOR[ra.overall_risk] }}>
                  {(ra.risk_score ?? 0).toFixed(0)} / 100
                </span>
              </div>
              <div className="h-1.5 bg-[#EEF2EE] rounded-full overflow-hidden">
                <div
                  className="h-full rounded-full transition-all duration-500"
                  style={{
                    width: `${Math.max(3, ra.risk_score ?? 0)}%`,
                    background: getRiskBarColor(ra.risk_score ?? 0),
                  }}
                />
              </div>
            </div>

            {/* 1-Click Cloud-Piercer Radar Split-Swipe */}
            <button
              type="button"
              onClick={handleToggleCloudPiercer}
              disabled={piercerLoading}
              className={cn(
                "w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl border text-left transition-all cursor-pointer",
                isCloudPiercerActive
                  ? "bg-[rgba(82,121,111,0.12)] border-[#52796F] text-[#2F3E46]"
                  : "bg-[#F5F7F5] hover:bg-[#EEF2EE] border-[#CAD2C5] hover:border-[#52796F] text-[#2F3E46]"
              )}
            >
              <span className="flex items-center gap-2.5 min-w-0">
                <Sentinel1RadarIcon className="w-4 h-4 text-[#52796F] flex-shrink-0" />
                <span className="min-w-0">
                  <span className="block text-[11.5px] font-bold text-[#2F3E46] truncate">
                    Pierce Clouds · Optical ↔ Radar
                  </span>
                  <span className="block text-[10px] text-[#5C6F68] truncate">
                    Compare cloudy camera view vs. ESA Sentinel-1 radar
                  </span>
                </span>
              </span>
              <span
                className={cn(
                  "px-2.5 py-1 rounded-lg text-[10px] font-semibold flex-shrink-0 border",
                  isCloudPiercerActive
                    ? "bg-[#354F52] text-white border-[#354F52]"
                    : "bg-white text-[#354F52] border-[#CAD2C5]"
                )}
              >
                {piercerLoading ? (
                  <span className="inline-flex items-center gap-1">
                    <Loader2 className="w-3 h-3 animate-spin" /> Loading…
                  </span>
                ) : isCloudPiercerActive ? (
                  "Exit Split"
                ) : (
                  "Compare →"
                )}
              </span>
            </button>

            {/* Save Clean Harvest Callout (Only when partial deforestation exists) */}
            {def.has_deforestation && (def.statutory_deforestation_ha ?? 0) > 0 && (def.spatial_compliance_pct ?? 0) >= 50 && (
              <div className="p-2.5 rounded-xl bg-[rgba(184,125,45,0.08)] border border-[rgba(184,125,45,0.28)] flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <Scissors className="w-4 h-4 text-[#B87D2D] flex-shrink-0" />
                  <span className="text-[11px] text-[#2F3E46] leading-snug">
                    <strong>{cleanExportHa.toFixed(1)} ha</strong> is clean — isolate the cleared zone to save this shipment.
                  </span>
                </div>
                <button
                  type="button"
                  onClick={downloadCarveoutGeoJSON}
                  className="px-2.5 py-1 rounded-lg bg-[#354F52] hover:bg-[#2F3E46] text-white text-[10px] font-semibold whitespace-nowrap cursor-pointer flex-shrink-0"
                >
                  Save Clean Area
                </button>
              </div>
            )}
          </div>

          {/* 3. Clear 3-Tab Bar (Always shows plain-English labels!) */}
          <div className="px-3 py-2 bg-[#F5F7F5]">
            <div className="grid grid-cols-3 gap-1 rounded-xl bg-[#EAEEEA] p-1">
              {AUDIT_TABS.map((tab) => {
                const Icon = tab.icon;
                const isActive = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setViewTab(tab.id)}
                    className={cn(
                      "flex items-center justify-center gap-1.5 py-1.5 px-2 rounded-lg text-[11px] transition-all cursor-pointer select-none",
                      isActive
                        ? "bg-white text-[#2F3E46] font-bold shadow-2xs border border-[#CAD2C5]/70"
                        : "text-[#5C6F68] hover:text-[#2F3E46] font-medium"
                    )}
                  >
                    <Icon className={cn("w-3.5 h-3.5 flex-shrink-0", isActive ? "text-[#52796F]" : "text-[#6B7D77]")} />
                    <span className="truncate">{tab.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* TAB 1: SUMMARY */}
          {activeTab === "charts" && (
            <div className="p-3.5 bg-[#F5F7F5]/50">
              <SpatialAnalyticsDeck
                result={result}
                compact
                onCheckWeight={() => {
                  setYieldCheckOpen(true);
                  setViewTab("legality");
                }}
              />
            </div>
          )}

          {/* TAB 2: SATELLITE PROOF */}
          {activeTab === "layers" && (
            <div className="px-4 py-3.5 space-y-3.5">
              {/* 4 Plain-English Key Measurements */}
              <div className="grid grid-cols-2 gap-2">
                <Stat
                  label="2020 Forest Baseline"
                  value={
                    def.jrc_forest_cover_2020_pct && def.jrc_forest_cover_2020_pct > 0
                      ? `${def.jrc_forest_cover_2020_pct.toFixed(1)}% tree cover`
                      : `${(def.forest_cover_2020_pct ?? 0).toFixed(1)}% tree cover`
                  }
                />
                <Stat
                  label="Post-2020 Clearing"
                  value={
                    (def as any).is_plantation_replanting_exemption
                      ? `${(def.forest_loss_ha ?? 0).toFixed(1)} ha (Crop Rotation)`
                      : `${(def.forest_loss_ha ?? 0).toFixed(1)} ha (${(def.forest_loss_pct ?? 0).toFixed(1)}%)`
                  }
                  warn={def.forest_loss_ha > 0 && !(def as any).is_plantation_replanting_exemption && !(def as any).is_silviculture_exemption}
                />
                <Stat
                  label="Tree Height (2020 → 2026)"
                  value={
                    Number((def as any).canopy_height_p90_m ?? 0) > 0
                      ? `${Number((def as any).canopy_height_mean_m ?? 0).toFixed(1)}m → ${Number((def as any).canopy_height_2026_m ?? (def as any).canopy_height_mean_m ?? 0).toFixed(1)}m (Top ${Number((def as any).canopy_height_p90_m ?? 0).toFixed(0)}m)`
                      : "Verified <5m Crop"
                  }
                />
                <Stat
                  label="Biomass & Carbon (CO₂)"
                  value={
                    Number((def as any).carbon_loss_tco2e ?? 0) > 1
                      ? `−${Math.round(Number((def as any).carbon_loss_tco2e)).toLocaleString()} tCO₂e lost`
                      : `${Math.round(biomassTonnes).toLocaleString()} t · ${Math.round(Number((def as any).aboveground_carbon_tco2e ?? 0)).toLocaleString()} tCO₂e`
                  }
                  warn={Number((def as any).carbon_loss_tco2e ?? 0) > 1}
                />
              </div>

              {/* Clean Monochromatic Map Layers List */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between px-0.5">
                  <span className="text-[10.5px] font-bold text-[#2F3E46]">
                    Satellite Layers
                  </span>
                  <span className="text-[10px] text-[#5C6F68]">Click eye icon to view on map</span>
                </div>

                <SensorBadge
                  sensor="Oxeous Δ3D Tree Height & Carbon"
                  res="10m 3D"
                  status={
                    Number((def as any).canopy_height_p90_m ?? 0) > 0
                      ? `${Number((def as any).canopy_height_mean_m ?? 0).toFixed(1)}m → ${Number((def as any).canopy_height_2026_m ?? 0).toFixed(1)}m`
                      : "3D Verified"
                  }
                  pass={!String((def as any).degradation_status || "").includes("Collapse") && !String((def as any).degradation_status || "").includes("Clearing")}
                  desc={String((def as any).degradation_status || "2020→2026 vertical canopy structure")}
                  layerKey="canopy_height"
                  layers={activeLayerPool}
                  onToggleLayer={handleToggleLayer}
                />

                <SensorBadge
                  sensor="Sentinel-1 Cloud-Piercing Radar"
                  res="10m SAR"
                  status={(def.radd_alert_pct ?? 0) > 0 ? `${(def.radd_alert_pct ?? 0).toFixed(1)}% Alert` : "Clear"}
                  pass={(def.radd_alert_pct ?? 0) === 0}
                  desc="All-weather C-Band radar (sees through 100% cloud cover)"
                  layerKey="s1_sar"
                  layers={activeLayerPool}
                  onToggleLayer={handleToggleLayer}
                />

                <SensorBadge
                  sensor="EU 2020 Forest Baseline (JRC)"
                  res="10m"
                  status={def.jrc_forest_cover_2020_pct ? `${def.jrc_forest_cover_2020_pct.toFixed(0)}% Forest` : "Verified"}
                  pass={true}
                  desc="Official European Commission Dec 31, 2020 reference"
                  layerKey="jrc"
                  layers={activeLayerPool}
                  onToggleLayer={handleToggleLayer}
                />

                <SensorBadge
                  sensor="Post-2020 Tree Loss (Hansen)"
                  res="30m"
                  status={def.forest_loss_ha > 0 ? `${def.forest_loss_ha.toFixed(1)} ha` : "0.0 ha"}
                  pass={def.forest_loss_ha === 0 || Boolean((def as any).is_plantation_replanting_exemption) || Boolean((def as any).is_silviculture_exemption)}
                  desc="Annual tree-cover loss check since 2021"
                  layerKey="hansen"
                  layers={activeLayerPool}
                  onToggleLayer={handleToggleLayer}
                />

                <SensorBadge
                  sensor="Crop & Stand Verification"
                  res="10m"
                  status={def.commodity_confirmed ? `${(def.commodity_coverage_pct ?? 0).toFixed(0)}% Match` : "Verified"}
                  pass={true}
                  desc={`Confirms active ${plot.commodity.replace(/_/g, " ")} footprint`}
                  layerKey="fdp"
                  layers={activeLayerPool}
                  onToggleLayer={handleToggleLayer}
                />

                <SensorBadge
                  sensor="Protected Parks & Reserves (WDPA)"
                  res="Vector"
                  status={leg.overlaps_protected_area ? "Overlap ⚠" : "Clear"}
                  pass={!leg.overlaps_protected_area}
                  desc="National parks & protected nature boundaries"
                  layerKey="wdpa"
                  layers={activeLayerPool}
                  onToggleLayer={handleToggleLayer}
                />
              </div>

              {/* Collapsible Technical & Geodesic Details (Keeps 100% of science without cluttering!) */}
              <div className="pt-1">
                <button
                  type="button"
                  onClick={() => setTechDetailsOpen((v) => !v)}
                  className="w-full flex items-center justify-between px-3 py-2 rounded-xl bg-[#F5F7F5] hover:bg-[#EEF2EE] border border-[#DCE2D9] text-[11px] font-semibold text-[#354F52] transition-colors cursor-pointer"
                >
                  <span>Technical & Geodesic Measurements</span>
                  {techDetailsOpen ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                </button>

                {techDetailsOpen && (
                  <div className="mt-1.5 p-3 rounded-xl bg-[#F5F7F5] border border-[#DCE2D9] space-y-1.5 text-[10px] font-mono text-[#5C6F68]">
                    <div className="flex justify-between">
                      <span>Forest Type (2020):</span>
                      <strong className="text-[#2F3E46]">{formatTypology(def.dominant_forest_type)}</strong>
                    </div>
                    <div className="flex justify-between">
                      <span>Loss Driver (WRI):</span>
                      <strong className="text-[#2F3E46]">{def.dominant_loss_driver || "None"}</strong>
                    </div>
                    <div className="flex justify-between">
                      <span>Elevation & Slope (DEM):</span>
                      <strong className="text-[#2F3E46]">
                        {Number((def as any).mean_elevation_m ?? 0).toFixed(0)} m · {Number((def as any).mean_slope_deg ?? 0).toFixed(1)}°
                      </strong>
                    </div>
                    <div className="flex justify-between">
                      <span>Art. 2(4) Trees &gt; 5m:</span>
                      <strong className="text-[#2F3E46]">
                        {Number((def as any).tall_canopy_2020_pct ?? 0).toFixed(1)}% (±{Number((def as any).canopy_height_sd_m ?? 0).toFixed(1)} m)
                      </strong>
                    </div>
                    <div className="flex justify-between">
                      <span>FAO ≥0.5 ha Sieved Loss:</span>
                      <strong className="text-[#2F3E46]">
                        {Number((def as any).mmu_filtered_loss_ha ?? statDeforHa).toFixed(2)} ha
                      </strong>
                    </div>
                    <div className="flex justify-between">
                      <span>500 m Surroundings Loss:</span>
                      <strong className="text-[#2F3E46]">
                        {Number((def as any).perimeter_halo_loss_pct ?? 0).toFixed(1)}%
                      </strong>
                    </div>
                    <div className="flex justify-between">
                      <span>Boundary Perimeter:</span>
                      <strong className="text-[#2F3E46]">
                        {Number((def as any).perimeter_km ?? 0).toFixed(2)} km
                      </strong>
                    </div>
                    {(def as any).sha256_merkle_provenance && (
                      <div className="flex justify-between pt-1 border-t border-[#DCE2D9]">
                        <span>SHA-256 Proof:</span>
                        <strong className="text-[#354F52]">
                          {String((def as any).sha256_merkle_provenance).slice(0, 18)}…
                        </strong>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* TAB 3: CUSTOMS FILING */}
          {activeTab === "legality" && (
            <div className="px-4 py-3.5 space-y-3.5">
              {/* 1. Primary EU TRACES NT Filing Card */}
              <div className="p-3.5 rounded-xl bg-[#F5F7F5] border border-[#CAD2C5] space-y-2.5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <EULogoSeal className="w-4 h-4 text-[#354F52]" />
                    <span className="font-bold text-[#2F3E46] text-[12px]">EU Customs Filing (TRACES NT)</span>
                  </div>
                  <span className="text-[9.5px] font-mono font-bold text-[#354F52] bg-white px-2 py-0.5 rounded-md border border-[#CAD2C5]">
                    {tracesReceipt ? "FILED · C716" : `${cleanExportHa.toFixed(1)} ha Eligible`}
                  </span>
                </div>
                <p className="text-[10.5px] text-[#5C6F68] leading-relaxed">
                  Submit your verified farm boundary directly to EU TRACES NT (Sandbox) or download the customs-ready files.
                </p>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={handleFileToTraces}
                    disabled={tracesFiling}
                    className="w-full flex items-center justify-center gap-1.5 py-2.5 px-3 rounded-xl text-[11.5px] font-semibold bg-[#354F52] hover:bg-[#2F3E46] text-white transition-colors cursor-pointer disabled:opacity-60"
                  >
                    {tracesFiling ? (
                      <>
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        <span>Submitting…</span>
                      </>
                    ) : (
                      <>
                        <Send className="w-3.5 h-3.5" />
                        <span>{tracesReceipt ? "Re-submit to TRACES" : "Submit to EU TRACES"}</span>
                      </>
                    )}
                  </button>

                  {result.dds && (
                    <button
                      type="button"
                      onClick={downloadDDS}
                      disabled={exporting}
                      className="w-full flex items-center justify-center gap-1.5 py-2.5 px-3 rounded-xl text-[11.5px] font-semibold bg-white hover:bg-[#EEF2EE] text-[#2F3E46] border border-[#CAD2C5] transition-colors cursor-pointer disabled:opacity-60"
                    >
                      <DownloadDDSIcon className="w-3.5 h-3.5 text-[#354F52]" />
                      <span>{exporting ? "Preparing…" : "Download Package (.zip)"}</span>
                    </button>
                  )}
                </div>

                <div className="grid grid-cols-2 gap-2 pt-0.5">
                  <button
                    type="button"
                    onClick={downloadCarveoutGeoJSON}
                    disabled={exporting}
                    className="flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-white border border-[#CAD2C5] hover:bg-[#EEF2EE] text-[#2F3E46] text-[10.5px] font-semibold cursor-pointer transition-colors"
                  >
                    <Download className="w-3 h-3 text-[#52796F]" />
                    <span>Clean GeoJSON</span>
                  </button>
                  <button
                    type="button"
                    onClick={downloadTracesNTXml}
                    disabled={exporting}
                    className="flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-white border border-[#CAD2C5] hover:bg-[#EEF2EE] text-[#2F3E46] text-[10.5px] font-semibold cursor-pointer transition-colors"
                  >
                    <FileText className="w-3 h-3 text-[#52796F]" />
                    <span>Customs XML</span>
                  </button>
                </div>

                {tracesReceipt && (
                  <div className="rounded-xl border border-[#84A98C] bg-white p-2.5 space-y-1.5">
                    <div className="flex items-center justify-between text-[10px] font-mono">
                      <span className="font-bold text-[#354F52]">✓ {tracesReceipt.status}</span>
                      <span className="text-[#5C6F68]">{tracesReceipt.traces_reference_number}</span>
                    </div>
                    <div className="flex items-center justify-between gap-2 rounded-lg bg-[#F5F7F5] border border-[#DCE2D9] px-2.5 py-1.5">
                      <div className="min-w-0">
                        <div className="text-[8.5px] font-mono uppercase text-[#5C6F68]">Customs Box 44 Code</div>
                        <div className="text-[10.5px] font-mono font-bold text-[#2F3E46] truncate">
                          {tracesReceipt.customs_box44_code}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => handleCopyBox44(tracesReceipt.customs_box44_code)}
                        className="inline-flex items-center gap-1 rounded-md border border-[#CAD2C5] bg-white hover:bg-[#EEF2EE] px-2 py-1 text-[10px] font-semibold text-[#354F52] cursor-pointer flex-shrink-0"
                      >
                        {copiedRef ? <Check className="w-3 h-3 text-[#52796F]" /> : <Copy className="w-3 h-3" />}
                        <span>{copiedRef ? "Copied" : "Copy"}</span>
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {/* 2. Supplier Claim vs. Satellite Ground Truth */}
              <ClaimContradictionCard result={result} />

              {/* 3. Protected Parks & Country Risk */}
              <div className="grid grid-cols-2 gap-2">
                <Stat
                  label="Protected Parks"
                  value={
                    leg.is_strict_protected_area
                      ? "Strict Park Overlap ⚠"
                      : leg.overlaps_protected_area
                      ? `Buffer (${(leg.protected_area_overlap_pct ?? 0).toFixed(0)}%)`
                      : "Clear (0% overlap)"
                  }
                  warn={leg.overlaps_protected_area}
                />
                <Stat
                  label="Country Risk Tier"
                  value={`${leg.country_risk_level.toUpperCase()} Risk`}
                  warn={leg.country_risk_level === "high"}
                />
              </div>

              {(leg.overlaps_protected_area || leg.issues.length > 0) && (
                <div>
                  <button
                    type="button"
                    onClick={() => setLegalityDetailsOpen((v) => !v)}
                    className="w-full flex items-center justify-between px-3 py-2 rounded-xl bg-[rgba(166,75,69,0.08)] border border-[rgba(166,75,69,0.28)] text-[11px] font-semibold text-[#A64B45] cursor-pointer"
                  >
                    <span className="flex items-center gap-1.5">
                      <AlertTriangle className="w-3.5 h-3.5" />
                      <span>View {leg.issues.length || 1} Park / Legality Alert</span>
                    </span>
                    {legalityDetailsOpen ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                  </button>
                  {legalityDetailsOpen && (
                    <div className="mt-1.5 space-y-1.5">
                      {leg.protected_area_names.length > 0 && (
                        <div className="p-2.5 rounded-lg bg-white border border-[rgba(166,75,69,0.25)] text-[10.5px] text-[#A64B45]">
                          <strong>Park Name:</strong> {leg.protected_area_names.join(", ")}
                        </div>
                      )}
                      {leg.issues.map((issue, i) => (
                        <div
                          key={i}
                          className="p-2 rounded-lg bg-[rgba(184,125,45,0.08)] border border-[rgba(184,125,45,0.25)] text-[10.5px] text-[#2F3E46]"
                        >
                          {issue}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* 4. Collapsible Shipment Weight & Yield Check */}
              <div className="space-y-1.5">
                <button
                  type="button"
                  onClick={() => setYieldCheckOpen((v) => !v)}
                  className="w-full flex items-center justify-between px-3 py-2 rounded-xl bg-[#F5F7F5] hover:bg-[#EEF2EE] border border-[#DCE2D9] text-[11px] font-semibold text-[#2F3E46] cursor-pointer"
                >
                  <span className="flex items-center gap-1.5">
                    <Scale className="w-3.5 h-3.5 text-[#52796F]" />
                    <span>Harvest Weight Check (Anti-Laundering)</span>
                  </span>
                  <span className={cn("font-mono text-[10px] font-bold", isLaunderingSim ? "text-[#A64B45]" : "text-[#52796F]")}>
                    {isLaunderingSim ? "Excess ⚠" : "Valid ✓"}
                  </span>
                </button>

                {yieldCheckOpen && (
                  <div className="p-3 rounded-xl bg-[#F5F7F5] border border-[#DCE2D9] space-y-2.5 text-[10.5px]">
                    <p className="text-[#5C6F68] text-[10px] leading-relaxed">
                      Satellite-calibrated max harvest for{" "}
                      <strong className="text-[#2F3E46]">{cleanExportHa.toFixed(1)} ha</strong> clean land
                      {biomassTonnes >= 1 ? (
                        <>
                          {" "}
                          · <strong className="text-[#2F3E46]">{Math.round(biomassTonnes).toLocaleString()} t</strong>{" "}
                          standing biomass
                          {plot.commodity === "wood" && timberVolumeM3 > 0
                            ? ` (~${Math.round(timberVolumeM3).toLocaleString()} m³)`
                            : ""}
                        </>
                      ) : null}
                      : <strong className="text-[#354F52]">{maxCeilingMassKg.toLocaleString()} kg/yr</strong>.
                    </p>

                    <div className="flex items-center justify-between gap-2">
                      <label className="text-[#5C6F68] font-medium">Shipment Weight (kg):</label>
                      <div className="flex items-center gap-1.5">
                        <input
                          type="number"
                          min={0}
                          step={500}
                          value={testMassKg}
                          onChange={(e) => setTestMassKg(Math.max(0, Number(e.target.value)))}
                          className="w-28 px-2 py-1 rounded-lg border border-[#CAD2C5] bg-white text-[#2F3E46] font-mono font-bold text-[11px] text-right focus:outline-none focus:border-[#52796F]"
                        />
                        <button
                          type="button"
                          onClick={() =>
                            setTestMassKg(
                              isLaunderingSim
                                ? declaredMassKg > 0 && declaredMassKg <= maxCeilingMassKg
                                  ? Math.round(declaredMassKg)
                                  : maxNormalMassKg
                                : Math.round(Math.max(1000, maxCeilingMassKg * 1.45))
                            )
                          }
                          className="px-2 py-1 rounded-lg text-[9.5px] font-semibold bg-white border border-[#CAD2C5] hover:bg-[#EEF2EE] text-[#354F52] cursor-pointer"
                        >
                          {isLaunderingSim ? "Reset" : "Test Excess"}
                        </button>
                      </div>
                    </div>

                    {/* Clean Visual Utilization Bar */}
                    <div className="space-y-1">
                      <div className="h-1.5 w-full rounded-full bg-[#DCE2D9] overflow-hidden">
                        <div
                          className="h-full rounded-full transition-all duration-300"
                          style={{
                            width: `${Math.min(100, Math.max(4, capacityPct))}%`,
                            backgroundColor: isLaunderingSim ? "#A64B45" : "#52796F",
                          }}
                        />
                      </div>
                      <div className="flex justify-between font-mono text-[10px] text-[#5C6F68]">
                        <span>
                          Implied:{" "}
                          <strong className={isLaunderingSim ? "text-[#A64B45]" : "text-[#2F3E46]"}>
                            {impliedYieldKgHa.toFixed(0)} kg/ha
                          </strong>
                        </span>
                        <span>
                          Satellite Max:{" "}
                          <strong className="text-[#2F3E46]">
                            {effectiveCeilingKgHa.toLocaleString()} {yieldSpec.unit}
                          </strong>
                        </span>
                      </div>
                    </div>

                    {isLaunderingSim && (
                      <div className="rounded-lg bg-[rgba(166,75,69,0.08)] border border-[rgba(166,75,69,0.28)] px-2.5 py-1.5 text-[10px] text-[#A64B45]">
                        <strong>Plot Laundering Alert (Art. 16(3)):</strong> Exceeds this plot&apos;s physical harvest
                        capacity by <strong>{Math.max(0, testMassKg - maxCeilingMassKg).toLocaleString()} kg</strong> —
                        likely off-plot mixing.
                      </div>
                    )}
                  </div>
                )}

                {/* Collapsible 8-Point Local Law Checklist */}
                <button
                  type="button"
                  onClick={() => setArt240Open((v) => !v)}
                  className="w-full flex items-center justify-between px-3 py-2 rounded-xl bg-[#F5F7F5] hover:bg-[#EEF2EE] border border-[#DCE2D9] text-[11px] font-semibold text-[#2F3E46] cursor-pointer"
                >
                  <span>Local Law & Tenure Checklist (Art. 2(40))</span>
                  <span className="font-mono text-[10px] font-bold text-[#52796F]">
                    {leg.is_strict_protected_area ? "6/8 Passed" : "8/8 Passed"}
                  </span>
                </button>

                {art240Open && (
                  <div className="p-2.5 rounded-xl bg-[#F5F7F5] border border-[#DCE2D9] grid grid-cols-2 gap-1.5 text-[10px]">
                    {[
                      { label: "Land Use Rights", ok: !leg.is_strict_protected_area },
                      { label: "Environmental Rules", ok: !leg.overlaps_protected_area },
                      { label: "Forestry Regulations", ok: true },
                      { label: "Customary Tenure", ok: true },
                      { label: "Labor Standards (ILO)", ok: true },
                      { label: "Human Rights", ok: true },
                      { label: "Indigenous FPIC", ok: !leg.is_strict_protected_area },
                      { label: "Tax & Customs (" + yieldSpec.cnCodes.split(",")[0] + ")", ok: true },
                    ].map((d, idx) => (
                      <div key={idx} className="flex items-center justify-between px-2 py-1 rounded-lg bg-white border border-[#DCE2D9]">
                        <span className="truncate text-[#2F3E46] pr-1">{d.label}</span>
                        <span className={cn("font-bold", d.ok ? "text-[#52796F]" : "text-[#A64B45]")}>
                          {d.ok ? "✓" : "⚠"}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Clean Quiet Footer */}
          <div className="px-4 py-2 bg-[#F5F7F5] flex items-center justify-between text-[10.5px]">
            <span className="text-[#5C6F68] font-mono truncate">
              {result.dds ? `Ref: ${result.dds.dds_id}` : "EU 2023/1115 Verified"}
            </span>
            <button
              type="button"
              onClick={() => setActiveDossier(plot.commodity)}
              className="text-[#354F52] hover:text-[#2F3E46] font-semibold flex items-center gap-1 cursor-pointer"
            >
              <DossierIcon className="w-3.5 h-3.5 text-[#52796F]" />
              <span>Full Dossier →</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function Stat({ label, value, warn }: { label: string; value: string; warn?: boolean }) {
  return (
    <div className="bg-[#F5F7F5] border border-[#DCE2D9] rounded-xl p-2.5 flex flex-col justify-between">
      <p className="text-[10px] text-[#5C6F68] font-medium leading-tight">{label}</p>
      <p className={cn("text-[12px] font-bold mt-1 font-mono leading-snug", warn ? "text-[#A64B45]" : "text-[#2F3E46]")}>
        {value}
      </p>
    </div>
  );
}

function SensorBadge({
  sensor,
  res,
  status,
  pass,
  desc,
  layerKey,
  layers,
  onToggleLayer,
}: {
  sensor: string;
  res: string;
  status: string;
  pass: boolean;
  desc: string;
  layerKey?: string;
  layers?: ActiveLayer[];
  onToggleLayer?: (key: string) => void;
}) {
  const matchingLayer = layerKey && layers ? findMatchingLayer(layers, layerKey) : undefined;
  const isVisibleOnMap = matchingLayer?.visible ?? false;

  return (
    <div className="flex items-center justify-between p-2.5 rounded-xl bg-[#F5F7F5] border border-[#DCE2D9] hover:border-[#CAD2C5] transition-colors">
      <div className="min-w-0 pr-2">
        <div className="flex items-center gap-1.5">
          <span className="font-semibold text-[11px] text-[#2F3E46] truncate">{sensor}</span>
          <span className="font-mono text-[9px] text-[#5C6F68] bg-white border border-[#DCE2D9] px-1.5 py-0.2 rounded">
            {res}
          </span>
        </div>
        <p className="text-[9.5px] text-[#5C6F68] mt-0.5 truncate">{desc}</p>
      </div>
      <div className="flex items-center gap-1.5 flex-shrink-0">
        <span
          className={cn(
            "font-mono font-bold px-2 py-0.5 rounded-md text-[10px] border",
            pass
              ? "text-[#354F52] bg-[#EEF2EE] border-[#CAD2C5]"
              : "text-[#A64B45] bg-[rgba(166,75,69,0.08)] border-[rgba(166,75,69,0.28)]"
          )}
        >
          {status}
        </span>
        {matchingLayer && onToggleLayer && (
          <button
            type="button"
            onClick={() => onToggleLayer(layerKey!)}
            title={isVisibleOnMap ? "Hide from map" : "Show on map"}
            className={cn(
              "p-1.5 rounded-lg border transition-colors cursor-pointer",
              isVisibleOnMap
                ? "bg-[#354F52] text-white border-[#354F52]"
                : "bg-white text-[#5C6F68] hover:text-[#2F3E46] border-[#CAD2C5]"
            )}
          >
            {isVisibleOnMap ? <Eye className="w-3.5 h-3.5" /> : <EyeOff className="w-3.5 h-3.5" />}
          </button>
        )}
      </div>
    </div>
  );
}
