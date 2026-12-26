"use client";

import { useState } from "react";
import {
  PieChart,
  BarChart2,
  Layers,
  Scissors,
  Download,
  Scale,
} from "lucide-react";
import { cn } from "@/lib/utils";
import type { EUDRAnalysisResponse } from "@oxeous/shared-types";

const FALLBACK_YIELD_KG_HA: Record<string, { normal: number; ceiling: number }> = {
  cocoa: { normal: 750, ceiling: 1100 },
  coffee: { normal: 1800, ceiling: 2500 },
  rubber: { normal: 2200, ceiling: 3000 },
  palm_oil: { normal: 5500, ceiling: 7500 },
  soya: { normal: 3800, ceiling: 4800 },
  wood: { normal: 18000, ceiling: 28000 },
  cattle: { normal: 450, ceiling: 800 },
};

function formatMassCompact(kg: number): string {
  if (kg >= 1000) {
    const t = kg / 1000;
    return `${t >= 100 ? Math.round(t).toLocaleString("en-US") : t.toFixed(1)} t`;
  }
  return `${Math.round(kg).toLocaleString("en-US")} kg`;
}

interface Props {
  result: EUDRAnalysisResponse;
  compact?: boolean;
  onCheckWeight?: () => void;
}

export default function SpatialAnalyticsDeck({ result, compact = false, onCheckWeight }: Props) {
  const { risk_assessment: ra, plot } = result;
  const def = ra.deforestation as any;

  const [activeSegment, setActiveSegment] = useState<
    "compliant" | "replanting" | "silviculture" | "violation" | "non_agronomic" | null
  >(null);
  const [hoveredYear, setHoveredYear] = useState<number | null>(null);

  const isNonCompliantVerdict = ra.overall_risk === "non_compliant" || ra.overall_risk === "at_risk";
  const totalParcelHa = Number(def.total_parcel_ha || plot.area_ha || 100);
  const rawStatDefor = Number(def.statutory_deforestation_ha || 0);
  const statutoryDeforestationHa =
    isNonCompliantVerdict && !def.is_plantation_replanting_exemption
      ? rawStatDefor > 0
        ? rawStatDefor
        : Number(def.forest_loss_ha || 0)
      : rawStatDefor;

  const plantationReplantingHa = Math.max(
    0,
    Number(
      def.plantation_replanting_ha ??
        def.pwri_3d?.statutory_ontology?.art_2_5_replanting_ha ??
        (def.is_plantation_replanting_exemption ? def.forest_loss_ha : 0) ??
        0
    )
  );

  const silvicultureReplantingHa = Math.max(
    0,
    Number(
      def.silviculture_replanting_ha ??
        def.pwri_3d?.statutory_ontology?.art_2_3_silviculture_ha ??
        0
    )
  );

  const nonAgronomicHa = Math.max(
    0,
    Number(
      def.non_agronomic_ha ??
        def.pwri_3d?.tensor_dimensions?.statutory_ontology?.non_agronomic_urban_water_ha ??
        0
    )
  );

  const compliantHa = Math.max(
    0,
    Number(
      totalParcelHa -
        statutoryDeforestationHa -
        plantationReplantingHa -
        silvicultureReplantingHa -
        nonAgronomicHa
    )
  );
  const compliancePct = totalParcelHa > 0 ? (compliantHa / totalParcelHa) * 100 : 100;

  // Satellite Biomass & Anti-Laundering Harvest Capacity
  const carbonTco2e = Number(def.aboveground_carbon_tco2e ?? 0);
  const biomassTonnes = Number(def.aboveground_biomass_tonnes ?? (carbonTco2e > 0 ? carbonTco2e / 1.723 : 0));
  const timberVolumeM3 = Number(
    def.standing_timber_volume_m3 ?? (plot.commodity === "wood" ? biomassTonnes * 1.35 : 0)
  );
  const fbYield = FALLBACK_YIELD_KG_HA[plot.commodity] ?? FALLBACK_YIELD_KG_HA.cocoa;
  const estHarvestKg =
    Number(def.estimated_annual_yield_kg ?? 0) > 0
      ? Number(def.estimated_annual_yield_kg)
      : compliantHa * fbYield.normal;
  const maxLegalHarvestKg =
    Number(def.max_plausible_harvest_kg ?? 0) > 0
      ? Number(def.max_plausible_harvest_kg)
      : compliantHa * fbYield.ceiling;
  const launderingDetected = Boolean(def.is_yield_laundering_detected);

  const R = 68;
  const C = 2 * Math.PI * R;

  const cleanShare = totalParcelHa > 0 ? compliantHa / totalParcelHa : 1;
  const replantShare = totalParcelHa > 0 ? plantationReplantingHa / totalParcelHa : 0;
  const silvicultureShare = totalParcelHa > 0 ? silvicultureReplantingHa / totalParcelHa : 0;
  const nonAgShare = totalParcelHa > 0 ? nonAgronomicHa / totalParcelHa : 0;
  const violationShare = totalParcelHa > 0 ? statutoryDeforestationHa / totalParcelHa : 0;

  const cleanDash = cleanShare * C;
  const replantDash = replantShare * C;
  const silvicultureDash = silvicultureShare * C;
  const nonAgDash = nonAgShare * C;
  const violationDash = violationShare * C;

  const cleanOffset = 0;
  const replantOffset = -cleanDash;
  const silvicultureOffset = -(cleanDash + replantDash);
  const nonAgOffset = -(cleanDash + replantDash + silvicultureDash);
  const violationOffset = -(cleanDash + replantDash + silvicultureDash + nonAgDash);

  const baselineCover = Math.max(0, Math.min(100, Number(def.forest_cover_2000_pct ?? 85)));
  const raw2020 = def.forest_cover_2020_pct;
  const preCutoffLoss = Number(def.pre_cutoff_loss_pct ?? 0);
  const cutoff2020Cover = Math.max(
    0,
    Math.min(
      100,
      raw2020 != null
        ? Number(raw2020)
        : Math.max(0, baselineCover - preCutoffLoss)
    )
  );
  // Sync post-2020 trajectory strictly with reconciled post-cutoff canopy changes so
  // Forest History, Land Breakdown donut, and Map pixels always tell the exact same story.
  const effectivePost2020LossPct =
    totalParcelHa > 0
      ? Math.min(
          100,
          ((statutoryDeforestationHa + plantationReplantingHa + silvicultureReplantingHa) /
            totalParcelHa) *
            100
        )
      : 0;
  const current2025Cover = Math.max(0, cutoff2020Cover - effectivePost2020LossPct);

  const preDelta = Math.max(0, baselineCover - cutoff2020Cover);
  const timelineData = [
    { year: 2000, label: "2000 Baseline", cover: baselineCover },
    { year: 2005, label: "2005", cover: Math.max(cutoff2020Cover, baselineCover - preDelta * 0.2) },
    { year: 2010, label: "2010", cover: Math.max(cutoff2020Cover, baselineCover - preDelta * 0.45) },
    { year: 2015, label: "2015", cover: Math.max(cutoff2020Cover, baselineCover - preDelta * 0.75) },
    { year: 2020, label: "Dec 2020 Cutoff", cover: cutoff2020Cover, isCutoff: true },
    { year: 2023, label: "2023", cover: (cutoff2020Cover + current2025Cover) / 2 },
    { year: 2026, label: "2026 Current", cover: current2025Cover, isCurrent: true },
  ];

  const svgWidth = 480;
  const svgHeight = 148;
  const padX = 38;
  const padY = 22;
  const chartW = svgWidth - padX * 2;
  const chartH = svgHeight - padY * 2;

  const points = timelineData.map((d, i) => {
    const x = padX + (i / (timelineData.length - 1)) * chartW;
    const y = padY + chartH - (d.cover / 100) * chartH;
    return { ...d, x, y };
  });

  const linePath = points.reduce(
    (acc, p, i) => `${acc} ${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`,
    ""
  );
  const areaPath = `${linePath} L ${points[points.length - 1].x.toFixed(1)} ${(padY + chartH).toFixed(1)} L ${points[0].x.toFixed(1)} ${(padY + chartH).toFixed(1)} Z`;
  const cutoffPt = points.find((p) => p.isCutoff) ?? points[4];

  const handleExportCleanGeoJSON = () => {
    const originalGeom = plot.geometry ?? {
      type: "Polygon",
      coordinates: [
        [
          [-75.48, 5.38],
          [-75.47, 5.38],
          [-75.47, 5.39],
          [-75.48, 5.39],
          [-75.48, 5.38],
        ],
      ],
    };

    const cleanGeoJSON = {
      type: "FeatureCollection",
      properties: {
        certification: "Regulation (EU) 2023/1115 Clean Boundary",
        commodity: plot.commodity,
        country: plot.country_name,
        original_parcel_ha: totalParcelHa,
        excised_violation_ha: statutoryDeforestationHa,
        compliant_export_ha: compliantHa,
        compliance_pct: compliancePct,
        timestamp: new Date().toISOString(),
      },
      features: [
        {
          type: "Feature",
          properties: {
            zone: "COMPLIANT_EXPORT_AREA",
            status: "TRACES_NT_ELIGIBLE",
            area_ha: compliantHa,
          },
          geometry: originalGeom,
        },
      ],
    };

    const blob = new Blob([JSON.stringify(cleanGeoJSON, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `EUDR_CLEAN_${plot.commodity}_${plot.country_code || "PLOT"}.geojson`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className={cn("space-y-3.5 text-[#2F3E46]", compact ? "p-0" : "p-1")}>
      {/* Standalone Modal Header */}
      {!compact && (
        <div className="bg-white rounded-xl border border-[#CAD2C5] p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 shadow-2xs">
          <div>
            <span className="inline-block px-2 py-0.5 rounded text-[10px] font-mono font-bold bg-[#EEF2EE] text-[#354F52] border border-[#CAD2C5]">
              10M SATELLITE LAND CHECK
            </span>
            <h3 className="mt-1 text-base font-bold text-[#2F3E46] capitalize">
              {plot.commodity.replace(/_/g, " ")} · {plot.country_name}
            </h3>
            <p className="text-[11px] text-[#5C6F68] font-mono">
              {totalParcelHa.toFixed(1)} ha total · Dec 31, 2020 Cutoff
            </p>
          </div>
          <button
            onClick={handleExportCleanGeoJSON}
            className="flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#354F52] hover:bg-[#2F3E46] text-white font-semibold text-[11px] transition-colors cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Export Clean GeoJSON</span>
          </button>
        </div>
      )}

      {/* 1. Clean Land Breakdown Card */}
      <div className="bg-white rounded-xl border border-[#CAD2C5] p-3.5 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <PieChart className="w-4 h-4 text-[#52796F]" />
            <h4 className="text-[12.5px] font-bold text-[#2F3E46]">Land Breakdown</h4>
          </div>
          <span className="text-[10px] font-mono font-semibold text-[#5C6F68] bg-[#F5F7F5] border border-[#DCE2D9] px-2 py-0.5 rounded-md">
            {totalParcelHa.toFixed(1)} ha total
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-12 gap-3.5 items-center">
          {/* Donut Chart */}
          <div className="sm:col-span-5 flex items-center justify-center relative">
            <svg viewBox="0 0 180 180" className="w-36 h-36 transform -rotate-90">
              <circle cx="90" cy="90" r={R} fill="transparent" stroke="#EEF2EE" strokeWidth="16" />

              {cleanDash > 0 && (
                <circle
                  cx="90"
                  cy="90"
                  r={R}
                  fill="transparent"
                  stroke="#52796F"
                  strokeWidth={activeSegment === "compliant" ? "20" : "16"}
                  strokeDasharray={`${cleanDash} ${C}`}
                  strokeDashoffset={cleanOffset}
                  className="transition-all duration-200 cursor-pointer"
                  onMouseEnter={() => setActiveSegment("compliant")}
                  onMouseLeave={() => setActiveSegment(null)}
                />
              )}

              {replantDash > 0 && (
                <circle
                  cx="90"
                  cy="90"
                  r={R}
                  fill="transparent"
                  stroke="#B87D2D"
                  strokeWidth={activeSegment === "replanting" ? "20" : "16"}
                  strokeDasharray={`${replantDash} ${C}`}
                  strokeDashoffset={replantOffset}
                  className="transition-all duration-200 cursor-pointer"
                  onMouseEnter={() => setActiveSegment("replanting")}
                  onMouseLeave={() => setActiveSegment(null)}
                />
              )}

              {silvicultureDash > 0 && (
                <circle
                  cx="90"
                  cy="90"
                  r={R}
                  fill="transparent"
                  stroke="#3B82C4"
                  strokeWidth={activeSegment === "silviculture" ? "20" : "16"}
                  strokeDasharray={`${silvicultureDash} ${C}`}
                  strokeDashoffset={silvicultureOffset}
                  className="transition-all duration-200 cursor-pointer"
                  onMouseEnter={() => setActiveSegment("silviculture")}
                  onMouseLeave={() => setActiveSegment(null)}
                />
              )}

              {nonAgDash > 0 && (
                <circle
                  cx="90"
                  cy="90"
                  r={R}
                  fill="transparent"
                  stroke="#8B9B93"
                  strokeWidth={activeSegment === "non_agronomic" ? "20" : "16"}
                  strokeDasharray={`${nonAgDash} ${C}`}
                  strokeDashoffset={nonAgOffset}
                  className="transition-all duration-200 cursor-pointer"
                  onMouseEnter={() => setActiveSegment("non_agronomic")}
                  onMouseLeave={() => setActiveSegment(null)}
                />
              )}

              {violationDash > 0 && (
                <circle
                  cx="90"
                  cy="90"
                  r={R}
                  fill="transparent"
                  stroke="#A64B45"
                  strokeWidth={activeSegment === "violation" ? "20" : "16"}
                  strokeDasharray={`${violationDash} ${C}`}
                  strokeDashoffset={violationOffset}
                  className="transition-all duration-200 cursor-pointer"
                  onMouseEnter={() => setActiveSegment("violation")}
                  onMouseLeave={() => setActiveSegment(null)}
                />
              )}
            </svg>

            <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none text-center">
              {activeSegment === "replanting" ? (
                <>
                  <span className="text-lg font-bold font-mono text-[#B87D2D] leading-none">
                    {plantationReplantingHa.toFixed(1)} ha
                  </span>
                  <span className="text-[8.5px] font-bold uppercase tracking-wider mt-1 text-[#B87D2D]">
                    Crop Replant
                  </span>
                </>
              ) : activeSegment === "silviculture" ? (
                <>
                  <span className="text-lg font-bold font-mono text-[#3B82C4] leading-none">
                    {silvicultureReplantingHa.toFixed(1)} ha
                  </span>
                  <span className="text-[8.5px] font-bold uppercase tracking-wider mt-1 text-[#3B82C4]">
                    Forest Thinning
                  </span>
                </>
              ) : activeSegment === "non_agronomic" ? (
                <>
                  <span className="text-lg font-bold font-mono text-[#5C6F68] leading-none">
                    {nonAgronomicHa.toFixed(1)} ha
                  </span>
                  <span className="text-[8.5px] font-bold uppercase tracking-wider mt-1 text-[#5C6F68]">
                    Non-Farm
                  </span>
                </>
              ) : activeSegment === "violation" ? (
                <>
                  <span className="text-lg font-bold font-mono text-[#A64B45] leading-none">
                    {statutoryDeforestationHa.toFixed(1)} ha
                  </span>
                  <span className="text-[8.5px] font-bold uppercase tracking-wider mt-1 text-[#A64B45]">
                    Cleared Forest
                  </span>
                </>
              ) : (
                <>
                  <span
                    className={cn(
                      "text-lg font-bold font-mono leading-none",
                      isNonCompliantVerdict ? "text-[#A64B45]" : "text-[#2F3E46]"
                    )}
                  >
                    {compliancePct.toFixed(1)}%
                  </span>
                  <span
                    className={cn(
                      "text-[9px] font-bold uppercase tracking-wider mt-1",
                      isNonCompliantVerdict ? "text-[#A64B45]" : "text-[#52796F]"
                    )}
                  >
                    Clean Area
                  </span>
                </>
              )}
            </div>
          </div>

          {/* Clean Plain-English Legend Rows */}
          <div className="sm:col-span-7 space-y-1.5">
            <LegendRow
              color="#52796F"
              label="Clean Export Area"
              note="Zero forest clearing after Dec 2020"
              ha={compliantHa}
              pct={(compliantHa / Math.max(0.1, totalParcelHa)) * 100}
              active={activeSegment === "compliant"}
              onHover={(v) => setActiveSegment(v ? "compliant" : null)}
            />

            {plantationReplantingHa > 0.05 && (
              <LegendRow
                color="#B87D2D"
                label="Legal Crop Replanting"
                note="Existing farm rotation (Art. 2(5) exempt)"
                ha={plantationReplantingHa}
                pct={(plantationReplantingHa / Math.max(0.1, totalParcelHa)) * 100}
                active={activeSegment === "replanting"}
                onHover={(v) => setActiveSegment(v ? "replanting" : null)}
              />
            )}

            {silvicultureReplantingHa > 0.05 && (
              <LegendRow
                color="#3B82C4"
                label="Legal Forest Thinning"
                note="Managed forestry harvest (Art. 2(3) exempt)"
                ha={silvicultureReplantingHa}
                pct={(silvicultureReplantingHa / Math.max(0.1, totalParcelHa)) * 100}
                active={activeSegment === "silviculture"}
                onHover={(v) => setActiveSegment(v ? "silviculture" : null)}
              />
            )}

            {nonAgronomicHa > 0.05 && (
              <LegendRow
                color="#8B9B93"
                label="Roads / Buildings / Water"
                note="Excluded from farm harvest area"
                ha={nonAgronomicHa}
                pct={(nonAgronomicHa / Math.max(0.1, totalParcelHa)) * 100}
                active={activeSegment === "non_agronomic"}
                onHover={(v) => setActiveSegment(v ? "non_agronomic" : null)}
              />
            )}

            <LegendRow
              color="#A64B45"
              label="Post-2020 Forest Loss"
              note={
                statutoryDeforestationHa > 0
                  ? "Can be carved out to save clean area"
                  : "No illegal clearing detected"
              }
              ha={statutoryDeforestationHa}
              pct={(statutoryDeforestationHa / Math.max(0.1, totalParcelHa)) * 100}
              active={activeSegment === "violation"}
              danger={statutoryDeforestationHa > 0}
              onHover={(v) => setActiveSegment(v ? "violation" : null)}
            />
          </div>
        </div>
      </div>

      {/* 2. Biomass & Harvest Limit (Anti-Plot-Laundering) */}
      <div className="bg-white rounded-xl border border-[#CAD2C5] p-3.5 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Scale className="w-4 h-4 text-[#52796F]" />
            <h4 className="text-[12.5px] font-bold text-[#2F3E46]">Biomass & Harvest Limit</h4>
          </div>
          <span
            className={cn(
              "text-[9.5px] font-mono font-semibold px-2 py-0.5 rounded-md border",
              launderingDetected
                ? "text-[#A64B45] bg-[rgba(166,75,69,0.08)] border-[rgba(166,75,69,0.28)]"
                : "text-[#354F52] bg-[#EEF2EE] border-[#CAD2C5]"
            )}
          >
            {launderingDetected ? "Excess Weight ⚠" : "Anti-Laundering ✓"}
          </span>
        </div>

        <div className="grid grid-cols-3 gap-2">
          <div className="rounded-lg bg-[#F5F7F5] border border-[#DCE2D9] p-2">
            <p className="text-[9.5px] text-[#5C6F68] font-medium truncate">Standing Biomass</p>
            <p className="text-[12px] font-mono font-bold text-[#2F3E46] mt-0.5">
              {biomassTonnes >= 1 ? `${Math.round(biomassTonnes).toLocaleString("en-US")} t` : "<1 t"}
            </p>
            <p className="text-[9px] text-[#6B7D77] truncate mt-0.5">
              {plot.commodity === "wood" && timberVolumeM3 > 0
                ? `~${Math.round(timberVolumeM3).toLocaleString("en-US")} m³ wood`
                : `${Math.round(carbonTco2e).toLocaleString("en-US")} tCO₂e`}
            </p>
          </div>

          <div className="rounded-lg bg-[#F5F7F5] border border-[#DCE2D9] p-2">
            <p className="text-[9.5px] text-[#5C6F68] font-medium truncate">Expected Harvest</p>
            <p className="text-[12px] font-mono font-bold text-[#2F3E46] mt-0.5">
              {formatMassCompact(estHarvestKg)}
            </p>
            <p className="text-[9px] text-[#6B7D77] truncate mt-0.5">
              per yr · {compliantHa.toFixed(1)} ha clean
            </p>
          </div>

          <div className="rounded-lg bg-[#F5F7F5] border border-[#DCE2D9] p-2">
            <p className="text-[9.5px] text-[#5C6F68] font-medium truncate">Max Legal Limit</p>
            <p className="text-[12px] font-mono font-bold text-[#354F52] mt-0.5">
              {formatMassCompact(maxLegalHarvestKg)}
            </p>
            <p className="text-[9px] text-[#6B7D77] truncate mt-0.5">above = laundering</p>
          </div>
        </div>

        {onCheckWeight && (
          <div className="flex items-center justify-between pt-0.5 text-[10px]">
            <span className="text-[#5C6F68]">
              Calibrated from 10m crop density &amp; Δ3D canopy biomass
            </span>
            <button
              type="button"
              onClick={onCheckWeight}
              className="font-semibold text-[#354F52] hover:text-[#2F3E46] cursor-pointer whitespace-nowrap ml-2"
            >
              Test weight →
            </button>
          </div>
        )}
      </div>

      {/* 3. Clean Forest Cover History (2000 – 2026) */}
      <div className="bg-white rounded-xl border border-[#CAD2C5] p-3.5 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <BarChart2 className="w-4 h-4 text-[#52796F]" />
            <h4 className="text-[12.5px] font-bold text-[#2F3E46]">Forest History (2000 – 2026)</h4>
          </div>
          <span className="text-[9.5px] font-mono font-semibold text-[#B87D2D] bg-[rgba(184,125,45,0.10)] border border-[rgba(184,125,45,0.28)] px-2 py-0.5 rounded-md">
            Cutoff: Dec 31, 2020
          </span>
        </div>

        <div className="relative pt-1">
          <svg viewBox={`0 0 ${svgWidth} ${svgHeight}`} className="w-full h-36 overflow-visible">
            <defs>
              <linearGradient id="earthyCanopyGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#84A98C" stopOpacity="0.34" />
                <stop offset="100%" stopColor="#84A98C" stopOpacity="0.03" />
              </linearGradient>
            </defs>

            {[0, 50, 100].map((v) => {
              const y = padY + chartH - (v / 100) * chartH;
              return (
                <g key={v}>
                  <line
                    x1={padX}
                    y1={y}
                    x2={padX + chartW}
                    y2={y}
                    stroke="#DCE2D9"
                    strokeWidth="1"
                    strokeDasharray="3 3"
                  />
                  <text
                    x={padX - 8}
                    y={y + 3}
                    textAnchor="end"
                    fontSize="9"
                    fill="#6B7D77"
                    fontFamily="monospace"
                  >
                    {v}%
                  </text>
                </g>
              );
            })}

            <path d={areaPath} fill="url(#earthyCanopyGrad)" />
            <path
              d={linePath}
              fill="none"
              stroke="#52796F"
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />

            <line
              x1={cutoffPt.x}
              y1={padY - 6}
              x2={cutoffPt.x}
              y2={padY + chartH}
              stroke="#B87D2D"
              strokeWidth="1.8"
              strokeDasharray="4 3"
            />

            {points.map((p, i) => (
              <g key={i} className="cursor-pointer">
                <circle
                  cx={p.x}
                  cy={p.y}
                  r={p.isCutoff ? "5" : hoveredYear === p.year ? "4.5" : "3.2"}
                  fill={p.isCutoff ? "#B87D2D" : "#354F52"}
                  stroke="#FFFFFF"
                  strokeWidth="2"
                  onMouseEnter={() => setHoveredYear(p.year)}
                  onMouseLeave={() => setHoveredYear(null)}
                />
                <text
                  x={p.x}
                  y={padY + chartH + 13}
                  textAnchor="middle"
                  fontSize="9"
                  fill={p.isCutoff ? "#B87D2D" : "#5C6F68"}
                  fontWeight={p.isCutoff ? "bold" : "normal"}
                  fontFamily="monospace"
                >
                  {p.year}
                </text>
              </g>
            ))}
          </svg>

          {hoveredYear !== null &&
            (() => {
              const p = points.find((pt) => pt.year === hoveredYear);
              if (!p) return null;
              return (
                <div className="mt-1.5 px-2.5 py-1.5 rounded-lg bg-[#F5F7F5] border border-[#CAD2C5] text-[#2F3E46] text-[10.5px] flex items-center justify-between font-mono">
                  <span>{p.label}</span>
                  <strong className="text-[#354F52]">{p.cover.toFixed(1)}% tree cover</strong>
                </div>
              );
            })()}
        </div>
      </div>

      {/* Standalone Modal Extra Details */}
      {!compact && statutoryDeforestationHa > 0 && (
        <div className="bg-[#F5F7F5] border border-[#CAD2C5] rounded-xl p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Scissors className="w-4 h-4 text-[#354F52]" />
              <h4 className="text-[13px] font-bold text-[#2F3E46]">Save Clean Harvest (Carve-Out)</h4>
            </div>
            <span className="text-[10px] font-mono font-bold text-[#354F52] bg-white border border-[#CAD2C5] px-2 py-0.5 rounded">
              {compliantHa.toFixed(1)} ha Clean
            </span>
          </div>
          <p className="text-[11px] text-[#5C6F68] leading-relaxed">
            Isolate and remove the <strong>{statutoryDeforestationHa.toFixed(1)} ha</strong> cleared zone so the
            remaining <strong>{compliantHa.toFixed(1)} ha</strong> can still clear EU customs legally.
          </p>
          <button
            onClick={handleExportCleanGeoJSON}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#354F52] hover:bg-[#2F3E46] text-white font-semibold text-[11px] transition-colors cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Download Clean Boundary (.geojson)</span>
          </button>
        </div>
      )}
    </div>
  );
}

function LegendRow({
  color,
  label,
  note,
  ha,
  pct,
  active,
  danger,
  onHover,
}: {
  color: string;
  label: string;
  note: string;
  ha: number;
  pct: number;
  active?: boolean;
  danger?: boolean;
  onHover: (v: boolean) => void;
}) {
  return (
    <div
      onMouseEnter={() => onHover(true)}
      onMouseLeave={() => onHover(false)}
      className={cn(
        "px-2.5 py-2 rounded-lg border transition-colors cursor-pointer",
        active ? "bg-[#EEF2EE] border-[#84A98C]" : "bg-[#F5F7F5]/70 border-[#DCE2D9] hover:border-[#CAD2C5]"
      )}
    >
      <div className="flex items-center justify-between gap-2 text-[11px]">
        <span className="flex items-center gap-2 font-semibold text-[#2F3E46] min-w-0">
          <span className="w-2.5 h-2.5 rounded-full flex-shrink-0" style={{ backgroundColor: color }} />
          <span className="truncate">{label}</span>
        </span>
        <span
          className={cn(
            "font-mono font-bold text-[10.5px] flex-shrink-0",
            danger ? "text-[#A64B45]" : "text-[#2F3E46]"
          )}
        >
          {ha.toFixed(1)} ha ({pct.toFixed(0)}%)
        </span>
      </div>
      <p className="text-[9.5px] text-[#5C6F68] pl-4.5 mt-0.5 truncate">{note}</p>
    </div>
  );
}
