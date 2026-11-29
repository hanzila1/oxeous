"use client";

import dynamic from "next/dynamic";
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

export default function CockpitPage() {
  return (
    <AuthGate>
      <CockpitApp />
    </AuthGate>
  );
}
