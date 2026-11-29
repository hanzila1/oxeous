"use client";

import { useEffect, useState } from "react";
import dynamic from "next/dynamic";
import SiteNav from "@/components/site/SiteNav";
import Hero from "@/components/site/Hero";
import RegulationSection from "@/components/site/RegulationSection";
import ProductSection from "@/components/site/ProductSection";
import SiteFooter from "@/components/site/SiteFooter";
import PilotModal from "@/components/site/PilotModal";
import CommandPalette from "@/components/site/CommandPalette";

import AuthGate from "@/components/auth/AuthGate";

const CockpitApp = dynamic(() => import("@/components/cockpit/CockpitApp"), {
  ssr: false,
  loading: () => (
    <div className="flex h-screen w-screen items-center justify-center bg-[#F5F7F5] text-[#2F3E46]">
      <div className="flex flex-col items-center gap-3">
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-[#354F52] border-t-transparent" />
        <span className="font-sans text-xs font-medium tracking-wide text-[#5C6F68]">
          Loading Oxeous workspace...
        </span>
      </div>
    </div>
  ),
});

export default function HomePage() {
  const [pilotOpen, setPilotOpen] = useState(false);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [showMarketingSite, setShowMarketingSite] = useState<boolean>(false);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("site") === "1" || params.get("landing") === "1") {
      setShowMarketingSite(true);
    }
  }, []);

  if (!showMarketingSite) {
    return (
      <AuthGate>
        <CockpitApp />
      </AuthGate>
    );
  }

  return (
    <div className="site-root min-h-screen bg-paper text-ink selection:bg-canopy/20 selection:text-ink">
      {/* Raycast / Linear Floating Glass Pill Navigation with ⌘K Trigger */}
      <SiteNav
        onPilot={() => setPilotOpen(true)}
        onCommand={() => setCmdOpen(true)}
      />

      {/* Full-Bleed Poster Hero (matches docs/oxeous-hero-banner.png) */}
      <Hero onPilot={() => setPilotOpen(true)} />

      {/* EUDR Regulation & 7 Key Commodities Wheel (matches docs/EUDR Regulation.png) */}
      <RegulationSection />

      {/* Precision Bento Grid, Mapbox-Style Spatial Stage & Impact Calculator */}
      <ProductSection onPilot={() => setPilotOpen(true)} />

      {/* Co-Branded Footer (Oxeous | Imagine Cup By Microsoft for Startups) */}
      <SiteFooter onPilot={() => setPilotOpen(true)} />

      {/* Raycast / Linear ⌘K Command Palette */}
      <CommandPalette
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        onPilot={() => setPilotOpen(true)}
      />

      {/* Enterprise Pilot Modal */}
      <PilotModal open={pilotOpen} onClose={() => setPilotOpen(false)} />
    </div>
  );
}
