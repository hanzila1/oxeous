import type { Config } from "tailwindcss";

// -- Oxeous Light Steel Palette ------------------------------------------------
// Main background:     Cloud White   #F4F5F6
// Secondary bg:        Pale Steel    #E3E7EA
// Borders/dividers:    Silver Steel  #C8CFD5
// Disabled/subtle:     Soft Steel    #AAB3BB
// Icons/logo symbol:   Steel Blue-Gray #7A8791
// Secondary text:      Slate Steel   #747F88
// Dark surfaces:       Graphite      #343B42
// Primary text:        Carbon Black  #1D2227
// Accent verified:     Forest Green  #315F50
// Warning medium-risk: Amber         #C58A3A
// Danger high-risk:    Forest Red    #A64B45

const config: Config = {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
    "./hooks/**/*.{ts,tsx}",
    "./lib/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        // -- Oxeous Earthy Green System (#CAD2C5 · #84A98C · #52796F · #354F52 · #2F3E46) --
        bg:           "#F5F7F5",   // Soft Sage Mist - main cockpit surface
        "bg-2":       "#EAEEEA",   // Recessed Sage - secondary surface
        border:       "#CAD2C5",   // Ash Sage - primary borders
        "border-2":   "#A8B5AE",   // Muted Sage - subtle borders
        // -- Text system ---------------------------------------------
        text:         "#2F3E46",   // Charcoal Slate - primary text
        "text-2":     "#5C6F68",   // Mineral Sage - secondary text
        muted:        "#8B9B93",   // Muted Stone - placeholder/disabled
        // -- Brand Swatches ------------------------------------------
        ash:          "#CAD2C5",
        sage:         "#84A98C",
        eucalyptus:   "#52796F",
        pine:         "#354F52",
        charcoal:     "#2F3E46",
        steel:        "#6B7D77",
        graphite:     "#354F52",
        // -- Functional accents --------------------------------------
        verified:     "#52796F",   // Eucalyptus - compliant/verified
        warning:      "#B87D2D",   // Warm Ochre - partial/review
        danger:       "#A64B45",   // Terracotta - violation/loss
        // -- Subtle tints --------------------------------------------
        "verified-bg":  "rgba(82,121,111,0.10)",
        "warning-bg":   "rgba(184,125,45,0.10)",
        "danger-bg":    "rgba(166,75,69,0.10)",
        // -- Marketing site (from the EUDR poster / hero banner) ------
        paper:        "#EEF1F3",   // cool grey paper behind the poster
        mist:         "#E3E8EB",   // recessed panels
        line:         "#CBD2D7",   // hairlines
        ink:          "#12302A",   // deep forest ink (poster headline)
        "ink-2":      "#3E5A52",   // body copy on paper
        canopy:       "#315F50",   // = verified, brand green
        moss:         "#5E8A77",   // lighter canopy accent
      },
      fontFamily: {
        sans: ["-apple-system", "BlinkMacSystemFont", "Segoe UI", "Inter", "system-ui", "sans-serif"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
        display: ["var(--font-display)", "-apple-system", "Segoe UI", "system-ui", "sans-serif"],
        body: ["var(--font-body)", "-apple-system", "Segoe UI", "system-ui", "sans-serif"],
        data: ["var(--font-data)", "ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      borderRadius: {
        card: "10px",
        chip: "999px",
      },
      boxShadow: {
        panel: "0 1px 4px rgba(29,34,39,0.08), 0 4px 16px rgba(29,34,39,0.06)",
        "panel-lg": "0 2px 8px rgba(29,34,39,0.10), 0 8px 32px rgba(29,34,39,0.08)",
        header: "0 1px 0 #C8CFD5",
      },
      transitionTimingFunction: {
        panel: "cubic-bezier(0.32, 0.72, 0, 1)",
      },
      animation: {
        "fade-in":      "fadeIn 0.15s ease-out",
        "slide-in":     "slideIn 0.2s ease-out",
        "slide-in-left":"slideInLeft 0.2s ease-out",
      },
      keyframes: {
        fadeIn:      { from: { opacity: "0" }, to: { opacity: "1" } },
        slideIn:     { from: { transform: "translateX(16px)", opacity: "0" }, to: { transform: "translateX(0)", opacity: "1" } },
        slideInLeft: { from: { transform: "translateX(-16px)", opacity: "0" }, to: { transform: "translateX(0)", opacity: "1" } },
      },
    },
  },
  plugins: [],
};

export default config;
