// Simple textures drawn on a canvas at start-up: no image files. Each one is made once and cached.
import * as THREE from "three";
import { theme } from "../theme";

const cache = new Map<string, THREE.CanvasTexture>();

function make(
  key: string,
  w: number,
  h: number,
  draw: (ctx: CanvasRenderingContext2D, w: number, h: number) => void,
  opts: { repeat?: boolean; srgb?: boolean } = {},
): THREE.CanvasTexture {
  const hit = cache.get(key);
  if (hit) return hit;
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d")!;
  draw(ctx, w, h);
  const tex = new THREE.CanvasTexture(canvas);
  if (opts.srgb !== false) tex.colorSpace = THREE.SRGBColorSpace;
  if (opts.repeat) tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.anisotropy = 4;
  cache.set(key, tex);
  return tex;
}

/** Deterministic pseudo-random numbers, so the textures look the same on every load. */
export function rng(seed: number): () => number {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 0xffffffff;
  };
}

function mix(a: string, b: string, t: number): string {
  const ca = new THREE.Color(a);
  const cb = new THREE.Color(b);
  return `#${ca.lerp(cb, t).getHexString()}`;
}

/** Wooden planks running along x. The texture covers PLANK_TILE metres on each side. */
export const PLANK_TILE = 4;
export function floorPlanks(): THREE.CanvasTexture {
  return make(
    "floor",
    1024,
    1024,
    (ctx, w, h) => {
      const r = rng(7);
      const rows = 16; // 0.25 m planks
      const rowH = h / rows;
      for (let row = 0; row < rows; row++) {
        let x = -r() * 300;
        while (x < w) {
          const len = 260 + r() * 360;
          const shade = mix(theme.floor, theme.floorAlt, r());
          ctx.fillStyle = shade;
          ctx.fillRect(x, row * rowH, len, rowH);
          // grain
          ctx.globalAlpha = 0.08;
          ctx.strokeStyle = theme.floorSeam;
          for (let g = 0; g < 5; g++) {
            const gy = row * rowH + 4 + r() * (rowH - 8);
            ctx.beginPath();
            ctx.moveTo(x, gy);
            ctx.bezierCurveTo(x + len / 3, gy + r() * 4 - 2, x + (2 * len) / 3, gy + r() * 4 - 2, x + len, gy);
            ctx.stroke();
          }
          ctx.globalAlpha = 1;
          // end seam
          ctx.fillStyle = theme.floorSeam;
          ctx.fillRect(x + len - 2, row * rowH, 2, rowH);
          x += len;
        }
        ctx.fillStyle = theme.floorSeam;
        ctx.globalAlpha = 0.7;
        ctx.fillRect(0, row * rowH, w, 2);
        ctx.globalAlpha = 1;
      }
    },
    { repeat: true },
  );
}

/** The cut edge of the floor slab: the top board, then the darker base. */
export function floorEdge(): THREE.CanvasTexture {
  return make(
    "floorEdge",
    512,
    64,
    (ctx, w, h) => {
      const top = h * 0.38;
      ctx.fillStyle = theme.floor;
      ctx.fillRect(0, 0, w, top);
      ctx.fillStyle = theme.floorSeam;
      for (let x = 0; x < w; x += 64) ctx.fillRect(x, 0, 2, top);
      ctx.fillRect(0, top - 2, w, 2);
      const g = ctx.createLinearGradient(0, top, 0, h);
      g.addColorStop(0, theme.floorEdge);
      g.addColorStop(1, theme.floorEdgeDark);
      ctx.fillStyle = g;
      ctx.fillRect(0, top, w, h - top);
    },
    { repeat: true },
  );
}

/** Inside of a wall: cream, darker towards the floor and towards the corner (u = 0). */
export function wallShade(): THREE.CanvasTexture {
  return make("wallShade", 256, 256, (ctx, w, h) => {
    ctx.fillStyle = theme.wall;
    ctx.fillRect(0, 0, w, h);
    const floor = ctx.createLinearGradient(0, h, 0, h * 0.6);
    floor.addColorStop(0, "rgba(90,74,60,0.18)");
    floor.addColorStop(1, "rgba(90,74,60,0)");
    ctx.fillStyle = floor;
    ctx.fillRect(0, 0, w, h);
    const corner = ctx.createLinearGradient(0, 0, w * 0.12, 0);
    corner.addColorStop(0, "rgba(90,74,60,0.16)");
    corner.addColorStop(1, "rgba(90,74,60,0)");
    ctx.fillStyle = corner;
    ctx.fillRect(0, 0, w, h);
  });
}

/** A soft dark band (alpha), laid on the floor along walls and under furniture. */
export function softShadow(): THREE.CanvasTexture {
  return make(
    "softShadow",
    64,
    64,
    (ctx, w, h) => {
      const g = ctx.createLinearGradient(0, 0, 0, h);
      g.addColorStop(0, "rgba(255,255,255,1)");
      g.addColorStop(1, "rgba(255,255,255,0)");
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, w, h);
    },
    { srgb: false },
  );
}

/** A round soft glow (alpha): lamp pools, contact shadows of pots. */
export function radialGlow(): THREE.CanvasTexture {
  return make(
    "radial",
    128,
    128,
    (ctx, w, h) => {
      const g = ctx.createRadialGradient(w / 2, h / 2, 0, w / 2, h / 2, w / 2);
      g.addColorStop(0, "rgba(255,255,255,1)");
      g.addColorStop(0.5, "rgba(255,255,255,0.45)");
      g.addColorStop(1, "rgba(255,255,255,0)");
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, w, h);
    },
    { srgb: false },
  );
}

/** Sunlight through a window, on the floor: a soft-edged patch split by the window bars. */
export function sunPatch(): THREE.CanvasTexture {
  return make(
    "sun",
    256,
    256,
    (ctx, w, h) => {
      ctx.filter = "blur(10px)";
      ctx.fillStyle = "white";
      const pad = 24;
      const bar = 10;
      const cw = (w - 2 * pad - bar) / 2;
      ctx.fillRect(pad, pad, cw, h - 2 * pad);
      ctx.fillRect(pad + cw + bar, pad, cw, h - 2 * pad);
      ctx.filter = "none";
    },
    { srgb: false },
  );
}

/** Pleated blinds: thin horizontal folds. */
export function blinds(): THREE.CanvasTexture {
  return make(
    "blinds",
    128,
    256,
    (ctx, w, h) => {
      const fold = 8;
      for (let y = 0; y < h; y += fold) {
        const g = ctx.createLinearGradient(0, y, 0, y + fold);
        g.addColorStop(0, theme.white);
        g.addColorStop(0.6, theme.cream);
        g.addColorStop(1, "#e2d6c2");
        ctx.fillStyle = g;
        ctx.fillRect(0, y, w, fold);
      }
    },
    { repeat: true },
  );
}

export type RugPattern = "blocks" | "kilim" | "border" | "runner" | "round";

/** Rugs with simple patterns, in the theme's colours. */
export function rug(pattern: RugPattern): THREE.CanvasTexture {
  return make(
    `rug-${pattern}`,
    512,
    pattern === "runner" ? 128 : 384,
    (ctx, w, h) => {
      const r = rng(pattern.length * 31);
      // woven base: tiny noise
      ctx.fillStyle = theme.cream;
      ctx.fillRect(0, 0, w, h);
      if (pattern === "blocks") {
        ctx.fillStyle = theme.lavenderLight;
        ctx.fillRect(0, h * 0.55, w * 0.62, h * 0.45);
        ctx.fillStyle = theme.lavender;
        ctx.fillRect(w * 0.62, 0, w * 0.38, h * 0.55);
        ctx.strokeStyle = theme.accent.blue;
        ctx.lineWidth = 14;
        ctx.beginPath();
        ctx.arc(w * 0.78, h * 0.95, h * 0.42, Math.PI, Math.PI * 1.5);
        ctx.stroke();
        ctx.strokeStyle = theme.white;
        ctx.lineWidth = 26;
        ctx.beginPath();
        ctx.arc(w * 0.78, h * 0.95, h * 0.28, Math.PI, Math.PI * 1.5);
        ctx.stroke();
        ctx.fillStyle = theme.sage;
        ctx.fillRect(w * 0.1, h * 0.12, w * 0.3, h * 0.12);
      } else if (pattern === "kilim") {
        ctx.fillStyle = mix(theme.cream, theme.accent.terracotta, 0.15);
        ctx.fillRect(0, 0, w, h);
        const cells = 6;
        const cw = w / cells;
        for (let i = 0; i < cells; i++) {
          for (let j = 0; j < 4; j++) {
            const cx = cw * (i + 0.5);
            const cy = (h / 4) * (j + 0.5);
            ctx.fillStyle = (i + j) % 2 ? theme.accent.terracotta : theme.lavender;
            ctx.beginPath();
            ctx.moveTo(cx, cy - 28);
            ctx.lineTo(cx + 28, cy);
            ctx.lineTo(cx, cy + 28);
            ctx.lineTo(cx - 28, cy);
            ctx.closePath();
            ctx.fill();
          }
        }
        ctx.strokeStyle = theme.woodDark;
        ctx.lineWidth = 12;
        ctx.strokeRect(14, 14, w - 28, h - 28);
      } else if (pattern === "border") {
        ctx.fillStyle = theme.sage;
        ctx.fillRect(0, 0, w, h);
        ctx.strokeStyle = theme.cream;
        ctx.lineWidth = 16;
        ctx.strokeRect(30, 30, w - 60, h - 60);
        ctx.lineWidth = 4;
        ctx.strokeRect(56, 56, w - 112, h - 112);
      } else if (pattern === "runner") {
        ctx.fillStyle = theme.cream;
        ctx.fillRect(0, 0, w, h);
        ctx.fillStyle = theme.sage;
        ctx.fillRect(0, 8, w, 6);
        ctx.fillRect(0, h - 14, w, 6);
      } else {
        ctx.fillStyle = theme.page;
        ctx.fillRect(0, 0, w, h);
        for (let i = 6; i > 0; i--) {
          ctx.fillStyle = i % 2 ? theme.sage : theme.cream;
          ctx.beginPath();
          ctx.ellipse(w / 2, h / 2, (w / 2) * (i / 6), (h / 2) * (i / 6), 0, 0, Math.PI * 2);
          ctx.fill();
        }
      }
      // weave noise
      for (let i = 0; i < 5000; i++) {
        ctx.fillStyle = r() > 0.5 ? "rgba(255,255,255,0.08)" : "rgba(0,0,0,0.05)";
        ctx.fillRect(r() * w, r() * h, 2, 2);
      }
    },
    { repeat: pattern === "runner" },
  );
}

/** Small abstract pictures for the frames on the walls. */
export function artwork(variant: number): THREE.CanvasTexture {
  return make(`art-${variant}`, 128, 128, (ctx, w, h) => {
    const r = rng(variant * 97 + 3);
    const palettes = [
      [theme.sage, theme.cream, theme.leafLight],
      [theme.windowSky, theme.accent.terracotta, theme.lavender],
      [theme.lavenderLight, theme.accent.blue, theme.white],
      [theme.cream, theme.accent.mustard, theme.sageDark],
      [theme.page, theme.woodLight, theme.accent.terracotta],
    ];
    const [a, b, c] = palettes[variant % palettes.length]!;
    ctx.fillStyle = a!;
    ctx.fillRect(0, 0, w, h);
    const kind = variant % 3;
    if (kind === 0) {
      // hills
      ctx.fillStyle = b!;
      ctx.beginPath();
      ctx.moveTo(0, h * 0.7);
      ctx.quadraticCurveTo(w * 0.4, h * (0.4 + r() * 0.2), w, h * 0.65);
      ctx.lineTo(w, h);
      ctx.lineTo(0, h);
      ctx.fill();
      ctx.fillStyle = c!;
      ctx.beginPath();
      ctx.arc(w * (0.25 + r() * 0.5), h * 0.3, w * 0.1, 0, Math.PI * 2);
      ctx.fill();
    } else if (kind === 1) {
      // shapes
      ctx.fillStyle = b!;
      ctx.beginPath();
      ctx.arc(w * 0.4, h * 0.45, w * 0.26, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = c!;
      ctx.fillRect(w * 0.5, h * 0.5, w * 0.32, h * 0.32);
    } else {
      // a plant
      ctx.strokeStyle = c!;
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.moveTo(w / 2, h * 0.9);
      ctx.lineTo(w / 2, h * 0.3);
      ctx.stroke();
      ctx.fillStyle = b!;
      for (let i = 0; i < 5; i++) {
        const y = h * (0.35 + i * 0.11);
        const side = i % 2 ? 1 : -1;
        ctx.beginPath();
        ctx.ellipse(w / 2 + side * 14, y, 14, 6, side * 0.5, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  });
}

/** Dana's boards: the agreement score and the shorts statistics. */
export function chartBoard(kind: "bars" | "line"): THREE.CanvasTexture {
  return make(`chart-${kind}`, 256, 176, (ctx, w, h) => {
    ctx.fillStyle = theme.white;
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = theme.ink;
    ctx.globalAlpha = 0.6;
    ctx.font = "bold 15px sans-serif";
    ctx.fillText(kind === "bars" ? "Acord cu montajul" : "Shorts · vizualizări", 14, 24);
    ctx.globalAlpha = 1;
    ctx.strokeStyle = "#d9d0c2";
    ctx.lineWidth = 1;
    for (let y = 50; y < h - 16; y += 28) {
      ctx.beginPath();
      ctx.moveTo(14, y);
      ctx.lineTo(w - 14, y);
      ctx.stroke();
    }
    if (kind === "bars") {
      const vals = [0.48, 0.61, 0.57, 0.72, 0.81, 0.86];
      vals.forEach((v, i) => {
        ctx.fillStyle = i === vals.length - 1 ? theme.accent.terracotta : theme.lavenderLight;
        const bh = v * (h - 70);
        ctx.fillRect(24 + i * 37, h - 16 - bh, 24, bh);
      });
    } else {
      const vals = [0.2, 0.35, 0.3, 0.55, 0.5, 0.74, 0.68, 0.9];
      ctx.strokeStyle = theme.accent.blue;
      ctx.lineWidth = 4;
      ctx.lineJoin = "round";
      ctx.beginPath();
      vals.forEach((v, i) => {
        const x = 20 + i * ((w - 40) / (vals.length - 1));
        const y = h - 18 - v * (h - 72);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    }
  });
}

/** Whiteboard: a hand-drawn timeline and sticky notes. */
export function whiteboard(): THREE.CanvasTexture {
  return make("whiteboard", 384, 256, (ctx, w, h) => {
    const r = rng(11);
    ctx.fillStyle = "#fdfcf8";
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = theme.accent.blue;
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(24, 70);
    ctx.lineTo(w - 120, 70);
    ctx.stroke();
    for (let i = 0; i < 6; i++) {
      const x = 30 + i * 42;
      ctx.beginPath();
      ctx.moveTo(x, 60);
      ctx.lineTo(x, 80);
      ctx.stroke();
    }
    ctx.strokeStyle = theme.accent.terracotta;
    ctx.beginPath();
    ctx.moveTo(30, 130);
    ctx.bezierCurveTo(90, 100, 140, 170, 230, 120);
    ctx.stroke();
    ctx.fillStyle = theme.ink;
    ctx.globalAlpha = 0.55;
    ctx.font = "bold 18px sans-serif";
    ctx.fillText("ep12 · montaj", 24, 40);
    ctx.globalAlpha = 1;
    const notes = [theme.accent.mustard, theme.sage, "#f2b8b0", theme.lavenderLight, theme.accent.mustard, theme.sage];
    notes.forEach((color, i) => {
      const x = w - 110 + (i % 2) * 52;
      const y = 22 + Math.floor(i / 2) * 64;
      ctx.save();
      ctx.translate(x + 22, y + 22);
      ctx.rotate((r() - 0.5) * 0.2);
      ctx.fillStyle = color;
      ctx.fillRect(-22, -22, 44, 44);
      ctx.fillStyle = "rgba(0,0,0,0.25)";
      ctx.fillRect(-14, -8, 26, 3);
      ctx.fillRect(-14, 0, 20, 3);
      ctx.restore();
    });
  });
}

/** A folded throw / cushion fabric: fine stripes. */
export function fabric(color: string, stripe: string): THREE.CanvasTexture {
  return make(
    `fabric-${color}-${stripe}`,
    64,
    64,
    (ctx, w, h) => {
      ctx.fillStyle = color;
      ctx.fillRect(0, 0, w, h);
      ctx.fillStyle = stripe;
      ctx.globalAlpha = 0.5;
      for (let x = 0; x < w; x += 16) ctx.fillRect(x, 0, 4, h);
      ctx.globalAlpha = 1;
    },
    { repeat: true },
  );
}
