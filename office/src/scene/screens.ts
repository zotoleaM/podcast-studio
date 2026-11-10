// Live monitor screens: each one shows what its character is doing, drawn on a canvas.
// Ioana: audio waveform / subtitle lines. Radu: coloured speaker lanes / face boxes.
// Victor: the timeline. Elena: vertical frames with scores / text lines. Andrei: vertical frames
// rendering. Matei: the job checklist. Ana: the files coming in. Dana: a chart.
import { useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { AgentId } from "../events/types";
import type { CharacterId } from "../layout";
import { useOffice, type CharacterState } from "../store/agents";
import { useSettings } from "../store/settings";
import { CHARACTER_COLORS, QUALITY, theme } from "../theme";
import { rng } from "./textures";

export const SCREEN_W = 256;
export const SCREEN_H = 160;

type Ctx = CanvasRenderingContext2D;

const SPEAKERS = [theme.accent.blue, theme.accent.terracotta];

function frame(ctx: Ctx, title: string, color: string) {
  ctx.fillStyle = theme.screenBg;
  ctx.fillRect(0, 0, SCREEN_W, SCREEN_H);
  ctx.fillStyle = color;
  ctx.fillRect(0, 0, SCREEN_W, 18);
  ctx.fillStyle = "#ffffff";
  ctx.font = "bold 11px sans-serif";
  ctx.fillText(title, 8, 13);
}

function progressBar(ctx: Ctx, p: number | null, color: string) {
  if (p == null) return;
  ctx.fillStyle = "#e4ddd1";
  ctx.fillRect(8, SCREEN_H - 12, SCREEN_W - 16, 5);
  ctx.fillStyle = color;
  ctx.fillRect(8, SCREEN_H - 12, (SCREEN_W - 16) * p, 5);
}

function doneMark(ctx: Ctx) {
  ctx.fillStyle = "rgba(98,160,108,0.95)";
  ctx.beginPath();
  ctx.arc(SCREEN_W - 22, 34, 11, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = "#fff";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(SCREEN_W - 28, 34);
  ctx.lineTo(SCREEN_W - 23, 39);
  ctx.lineTo(SCREEN_W - 15, 29);
  ctx.stroke();
}

function lines(ctx: Ctx, x: number, y: number, n: number, w: number, seed: number, color = "#cbc2b4") {
  const r = rng(seed);
  ctx.fillStyle = color;
  for (let i = 0; i < n; i++) ctx.fillRect(x, y + i * 11, w * (0.5 + r() * 0.5), 5);
}

function waveform(ctx: Ctx, t: number, color: string) {
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  const mid = 62;
  for (let x = 8; x < SCREEN_W - 8; x += 4) {
    const k = x * 0.09 + t * 3;
    const a = (Math.sin(k) * 0.5 + Math.sin(k * 2.7 + 1) * 0.3 + Math.sin(k * 0.6) * 0.2) * 26;
    ctx.beginPath();
    ctx.moveTo(x, mid - Math.abs(a));
    ctx.lineTo(x, mid + Math.abs(a));
    ctx.stroke();
  }
  ctx.fillStyle = theme.ink;
  ctx.fillRect(SCREEN_W / 2, 26, 1, 72);
  lines(ctx, 10, 104, 3, 200, Math.floor(t));
}

function subtitles(ctx: Ctx, t: number, color: string) {
  for (let i = 0; i < 5; i++) {
    const y = 30 + i * 22;
    ctx.fillStyle = "#e9e2d6";
    ctx.fillRect(8, y, 40, 14);
    ctx.fillStyle = i === Math.floor(t) % 5 ? color : "#cbc2b4";
    ctx.fillRect(56, y + 3, 120 + ((i * 37) % 60), 8);
  }
}

function speakerLanes(ctx: Ctx, t: number) {
  const r = rng(5);
  for (let lane = 0; lane < 2; lane++) {
    const y = 34 + lane * 34;
    ctx.fillStyle = "#ebe4d8";
    ctx.fillRect(8, y, SCREEN_W - 16, 24);
  }
  let x = 8 - ((t * 30) % 40);
  while (x < SCREEN_W - 8) {
    const lane = r() > 0.5 ? 1 : 0;
    const len = 20 + r() * 50;
    ctx.fillStyle = SPEAKERS[lane]!;
    ctx.fillRect(Math.max(8, x), 36 + lane * 34, Math.max(0, Math.min(len, SCREEN_W - 8 - x)), 20);
    x += len + 4;
  }
  lines(ctx, 10, 108, 2, 160, 3);
}

function faceBoxes(ctx: Ctx, t: number) {
  for (let i = 0; i < 2; i++) {
    const x = 10 + i * 122;
    ctx.fillStyle = "#d9d2c6";
    ctx.fillRect(x, 26, 114, 72);
    ctx.fillStyle = theme.lavenderLight;
    ctx.beginPath();
    ctx.arc(x + 57, 58 + Math.sin(t * 2 + i) * 2, 16, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = SPEAKERS[i]!;
    ctx.lineWidth = 2;
    ctx.strokeRect(x + 36, 34 + Math.sin(t * 2 + i) * 2, 42, 46);
  }
  lines(ctx, 10, 110, 2, 150, 9);
}

function timeline(ctx: Ctx, t: number) {
  const tracks = [theme.accent.blue, theme.sageDark, theme.accent.mustard, theme.lavender];
  const r = rng(21);
  tracks.forEach((color, i) => {
    const y = 28 + i * 22;
    let x = 8;
    while (x < SCREEN_W - 8) {
      const len = 18 + r() * 46;
      ctx.fillStyle = color;
      ctx.globalAlpha = i === 3 ? 0.5 : 0.9;
      ctx.fillRect(x, y, Math.min(len, SCREEN_W - 8 - x), 16);
      x += len + 3;
    }
    ctx.globalAlpha = 1;
  });
  const head = 8 + ((t * 24) % (SCREEN_W - 16));
  ctx.fillStyle = theme.accent.terracotta;
  ctx.fillRect(head, 22, 2, 96);
}

function verticalFrames(ctx: Ctx, t: number, rendering: boolean, progress: number | null) {
  for (let i = 0; i < 4; i++) {
    const x = 12 + i * 60;
    const y = 26;
    ctx.fillStyle = "#d6cfc3";
    ctx.fillRect(x, y, 50, 89);
    ctx.fillStyle = [theme.sage, theme.lavenderLight, "#f2c6b8", theme.windowSky][i]!;
    ctx.fillRect(x + 3, y + 3, 44, 83);
    ctx.fillStyle = theme.lavender;
    ctx.beginPath();
    ctx.arc(x + 25, y + 34, 10, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(x + 8, y + 66, 34, 5);
    if (rendering) {
      const p = Math.min(1, Math.max(0, (progress ?? 0) * 4 - i + ((Math.sin(t * 3) + 1) / 20)));
      ctx.fillStyle = "rgba(52,50,58,0.45)";
      ctx.fillRect(x, y + 89 * p, 50, 89 * (1 - p));
    } else {
      ctx.fillStyle = theme.accent.mustard;
      for (let s = 0; s < 3 + (i % 2); s++) ctx.fillRect(x + 6 + s * 9, y + 94, 6, 6);
    }
  }
}

function textCards(ctx: Ctx, t: number) {
  for (let i = 0; i < 4; i++) {
    const y = 26 + i * 26;
    ctx.fillStyle = i === Math.floor(t) % 4 ? "#f6e3c8" : "#ece5da";
    ctx.fillRect(8, y, SCREEN_W - 16, 22);
    ctx.fillStyle = "#b9ae9e";
    ctx.fillRect(14, y + 8, 120 + ((i * 41) % 70), 6);
    ctx.fillStyle = theme.accent.terracotta;
    ctx.font = "bold 10px sans-serif";
    ctx.fillText(`${92 - i * 7}`, SCREEN_W - 32, y + 15);
  }
}

function checklist(ctx: Ctx, state: CharacterState) {
  const steps: [string, AgentId][] = [
    ["Recepție", "reception"],
    ["Transcriere", "transcriber"],
    ["Vorbitori", "diarizer"],
    ["Subtitrări", "captioner"],
    ["Montaj", "editor"],
    ["Shorts", "clipper"],
    ["Randare", "producer"],
    ["Raport", "manager"],
  ];
  const finished = new Set(useOffice.getState().feed.filter((e) => e.type === "task_done").map((e) => e.agent));
  steps.forEach(([label, agent], i) => {
    const y = 30 + i * 15;
    const done = finished.has(agent);
    ctx.fillStyle = done ? "#7fae86" : "#d8d0c3";
    ctx.fillRect(10, y - 8, 10, 10);
    ctx.fillStyle = done ? theme.ink : "#a69c8e";
    ctx.font = "10px sans-serif";
    ctx.fillText(label, 28, y);
  });
  if (state.status === "done") doneMark(ctx);
}

function files(ctx: Ctx) {
  for (let i = 0; i < 3; i++) {
    const x = 10 + i * 80;
    ctx.fillStyle = [theme.sage, theme.lavenderLight, "#f2c6b8"][i]!;
    ctx.fillRect(x, 28, 72, 42);
    ctx.fillStyle = "rgba(255,255,255,0.7)";
    ctx.beginPath();
    ctx.moveTo(x + 30, 40);
    ctx.lineTo(x + 44, 49);
    ctx.lineTo(x + 30, 58);
    ctx.fill();
  }
  lines(ctx, 10, 82, 4, 200, 17);
}

function chart(ctx: Ctx) {
  const vals = [0.3, 0.45, 0.4, 0.62, 0.58, 0.78, 0.86];
  ctx.strokeStyle = theme.accent.blue;
  ctx.lineWidth = 3;
  ctx.beginPath();
  vals.forEach((v, i) => {
    const x = 14 + i * 37;
    const y = 128 - v * 96;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

function idle(ctx: Ctx, id: CharacterId) {
  const g = ctx.createLinearGradient(0, 0, SCREEN_W, SCREEN_H);
  g.addColorStop(0, theme.lavenderLight);
  g.addColorStop(1, CHARACTER_COLORS[id].main);
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, SCREEN_W, SCREEN_H);
  ctx.fillStyle = "rgba(255,255,255,0.75)";
  ctx.beginPath();
  ctx.arc(SCREEN_W / 2, SCREEN_H / 2 - 8, 16, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillRect(SCREEN_W / 2 - 34, SCREEN_H / 2 + 18, 68, 6);
}

const TITLES: Record<AgentId, string> = {
  reception: "Inventar · sync",
  transcriber: "Transcriere",
  captioner: "Subtitrări",
  diarizer: "Cine vorbește",
  vision: "Fețe pe camere",
  editor: "Timeline",
  clipper: "Shorts propuse",
  copywriter: "Titluri și texte",
  producer: "Randare",
  manager: "Job demo-ep12",
  analyst: "Analiză",
};

export function drawScreen(ctx: Ctx, id: CharacterId, state: CharacterState, t: number): void {
  const agent = state.activeAgent;
  if (id === "dana") {
    frame(ctx, TITLES.analyst, CHARACTER_COLORS.dana.main);
    chart(ctx);
    return;
  }
  if (!agent || state.status === "idle") {
    idle(ctx, id);
    return;
  }
  const color = CHARACTER_COLORS[id].main;
  // a finished screen stops moving
  const tt = state.status === "working" ? t : 0;
  frame(ctx, TITLES[agent], color);
  switch (agent) {
    case "reception":
      files(ctx);
      break;
    case "transcriber":
      waveform(ctx, tt, color);
      break;
    case "captioner":
      subtitles(ctx, tt, color);
      break;
    case "diarizer":
      speakerLanes(ctx, tt);
      break;
    case "vision":
      faceBoxes(ctx, tt);
      break;
    case "editor":
      timeline(ctx, tt);
      break;
    case "clipper":
      verticalFrames(ctx, tt, false, null);
      break;
    case "copywriter":
      textCards(ctx, tt);
      break;
    case "producer":
      verticalFrames(ctx, tt, state.status === "working", state.progress);
      break;
    case "manager":
      checklist(ctx, state);
      break;
    case "analyst":
      chart(ctx);
      break;
  }
  if (state.status === "working") progressBar(ctx, state.progress, color);
  if (state.status === "done") doneMark(ctx);
}

/** A canvas texture for a character's monitor, redrawn at the quality's screen fps. */
export function useLiveScreen(id: CharacterId): THREE.CanvasTexture {
  const fps = QUALITY[useSettings((s) => s.quality)].screenFps;
  const { tex, ctx } = useMemo(() => {
    const canvas = document.createElement("canvas");
    canvas.width = SCREEN_W;
    canvas.height = SCREEN_H;
    const t = new THREE.CanvasTexture(canvas);
    t.colorSpace = THREE.SRGBColorSpace;
    return { tex: t, ctx: canvas.getContext("2d")! };
  }, []);
  useEffect(() => () => tex.dispose(), [tex]);
  const last = useRef(-1);
  useFrame(({ clock }) => {
    const t = clock.elapsedTime;
    if (last.current >= 0 && t - last.current < 1 / fps) return;
    last.current = t;
    drawScreen(ctx, id, useOffice.getState().characters[id], t);
    tex.needsUpdate = true;
  });
  return tex;
}
