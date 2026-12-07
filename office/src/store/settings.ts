// Per-viewer settings. Quality: ?quality=low|high wins, then the remembered choice, then "high".
import { create } from "zustand";
import type { Quality } from "../theme";

const KEY = "podcast-studio.quality";

function readQuality(): Quality {
  const fromUrl = new URLSearchParams(window.location.search).get("quality");
  if (fromUrl === "low" || fromUrl === "high") return fromUrl;
  try {
    const saved = window.localStorage.getItem(KEY);
    if (saved === "low" || saved === "high") return saved;
  } catch {
    // storage blocked: fall through to the default
  }
  return "high";
}

interface Settings {
  quality: Quality;
  setQuality: (q: Quality) => void;
}

export const useSettings = create<Settings>((set) => ({
  quality: readQuality(),
  setQuality: (quality) => {
    try {
      window.localStorage.setItem(KEY, quality);
    } catch {
      // not remembered, still applied
    }
    set({ quality });
  },
}));

/** URL-only flags for screenshots and debugging. */
export const URL_FLAGS = (() => {
  const p = new URLSearchParams(window.location.search);
  return {
    shot: p.get("shot") === "1",
    focus: p.get("focus"),
    aoDebug: p.get("ao") === "debug",
    /** Character prototype: "back" (default) or "profile" (three-quarter, angled monitor). */
    view: p.get("view") === "profile" ? ("profile" as const) : ("back" as const),
    fps: p.get("fps") === "1",
  };
})();
