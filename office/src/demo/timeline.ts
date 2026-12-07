// The demo job, written as a timeline. scripts/make-demo-events.ts turns it into
// public/demo-events.jsonl; tests check that the file is up to date and valid.
// The flow follows docs/SPEC.md "The flow of a job". ~5 minutes at 1×.

import type { AgentId, EventType, StudioEvent } from "../events/types";

export const DEMO_JOB_ID = "demo-ep12";
export const DEMO_START = Date.parse("2026-11-05T19:00:00.000Z");
export const DEMO_APPROVALS = { mapping: "map-001", shorts: "shorts-001" } as const;

interface Extra {
  progress?: number | null;
  handoff_to?: AgentId | null;
  artifact?: string | null;
  approval_id?: string | null;
}

class Timeline {
  private events: StudioEvent[] = [];
  private t = 0; // ms since DEMO_START

  wait(seconds: number): this {
    this.t += Math.round(seconds * 1000);
    return this;
  }

  emit(agent: AgentId, type: EventType, message: string, extra: Extra = {}): this {
    this.events.push({
      seq: this.events.length,
      job_id: DEMO_JOB_ID,
      agent,
      type,
      message,
      progress: extra.progress ?? null,
      handoff_to: extra.handoff_to ?? null,
      artifact: extra.artifact ?? null,
      approval_id: extra.approval_id ?? null,
      ts: new Date(DEMO_START + this.t).toISOString(),
    });
    return this;
  }

  /** `steps` progress events, `every` seconds apart (≥ 1 s per agent, as events.py throttles). */
  progress(agent: AgentId, steps: number, every: number, message: (i: number, n: number) => string): this {
    for (let i = 1; i <= steps; i++) {
      this.wait(every).emit(agent, "progress", message(i, steps), {
        progress: Math.round((i / steps) * 100) / 100,
      });
    }
    return this;
  }

  done(): StudioEvent[] {
    return this.events;
  }
}

export function buildDemoEvents(): StudioEvent[] {
  const tl = new Timeline();

  tl.emit("manager", "job_started", "Pornesc jobul demo-ep12")
    .wait(2).emit("manager", "log", "Episod: 48 min, 3 fișiere video")
    .wait(2).emit("manager", "handoff", "Ana, te rog inventarul", { handoff_to: "reception" });

  // reception: inventory, setup, CFR copies, sync
  tl.wait(3).emit("reception", "task_started", "Inventariez fișierele")
    .progress("reception", 3, 2, (i) => ["Citesc metadatele", "Grupez sursele", "Detectez setup-ul"][i - 1]!)
    .wait(2).emit("reception", "log", "Mod B: 2 camere, audio dintr-o cameră")
    .wait(2).emit("reception", "warning", "Camera 2 e VFR, fac copie CFR")
    .progress("reception", 4, 2, (i, n) => `Sincronizez camerele (${i}/${n})`)
    .wait(1).emit("reception", "task_done", "Setup și sync gata", { artifact: "setup.json" })
    .wait(1).emit("reception", "handoff", "Trimit setup-ul la Ioana", {
      handoff_to: "transcriber",
      artifact: "sync.json",
    });

  // transcriber
  tl.wait(4).emit("transcriber", "task_started", "Transcriu episodul în română")
    .progress("transcriber", 8, 3, (i, n) => `Transcriu minutul ${i * 6} din ${n * 6}`)
    .wait(1).emit("transcriber", "task_done", "Transcriere gata, 7 412 cuvinte", { artifact: "transcript.json" })
    .wait(1).emit("transcriber", "handoff", "Radu, ai transcrierea", {
      handoff_to: "diarizer",
      artifact: "transcript.json",
    });

  // diarizer
  tl.wait(4).emit("diarizer", "task_started", "Aflu cine vorbește")
    .wait(1).emit("diarizer", "log", "Fără microfoane separate: diarizare")
    .progress("diarizer", 5, 3, (i) => `Diarizare ${i * 20}%`)
    .wait(1).emit("diarizer", "warning", "Voci suprapuse în 3% din episod")
    .wait(1).emit("diarizer", "task_done", "2 vorbitori găsiți", { artifact: "speakers.json" })
    .wait(1).emit("diarizer", "handoff", "Trec la fețe", { handoff_to: "vision", artifact: "speakers.json" });

  // vision, with the mapping approval
  tl.wait(4).emit("vision", "task_started", "Caut fețele pe fiecare cameră")
    .progress("vision", 3, 3, (i, n) => `Analizez camera ${i} din ${n}`)
    .wait(2).emit("vision", "approval_requested", "Nu sunt sigur cine e pe camera 2", {
      approval_id: DEMO_APPROVALS.mapping,
    })
    .wait(2).emit("captioner", "waiting", "Aștept maparea vorbitorilor")
    .wait(10).emit("vision", "approval_resolved", "Mersi! Camera 2 = Oana", { approval_id: DEMO_APPROVALS.mapping })
    .progress("vision", 3, 2, (i) => `Urmăresc fețele ${i * 33}%`)
    .wait(1).emit("vision", "task_done", "Mapare cu încredere 94%", { artifact: "vision.json" })
    .wait(1).emit("vision", "handoff", "Ioana, poți face subtitrările", { handoff_to: "captioner", artifact: "vision.json" });

  // captioner
  tl.wait(4).emit("captioner", "task_started", "Fac subtitrările")
    .progress("captioner", 4, 2, (i) => `Segmentez replicile ${i * 25}%`)
    .wait(1).emit("captioner", "log", "Diacritice corectate: 142")
    .wait(1).emit("captioner", "task_done", "Subtitrări gata (.srt)", { artifact: "captions.json" })
    .wait(1).emit("captioner", "handoff", "Victor, ai subtitrările", { handoff_to: "editor", artifact: "captions.json" });

  // editor(main)
  tl.wait(4).emit("editor", "task_started", "Tai după cine vorbește")
    .progress("editor", 5, 2, (i) => `Tăieturi ${i * 20}%`)
    .wait(1).emit("editor", "log", "412 tăieturi, 38 de markere")
    .wait(1).emit("editor", "task_done", "Montajul principal e gata", { artifact: "cuts.json" })
    .wait(1).emit("editor", "handoff", "Elena, caută momente bune", { handoff_to: "clipper", artifact: "cuts.json" });

  // clipper
  tl.wait(4).emit("clipper", "task_started", "Caut momente pentru shorts")
    .wait(2).emit("clipper", "log", "Trimit transcrierea la LLM")
    .progress("clipper", 3, 4, (i) => `Evaluez momentele ${i * 33}%`)
    .wait(1).emit("clipper", "task_done", "12 momente propuse", { artifact: "shorts/candidates.json" })
    .wait(1).emit("clipper", "handoff", "Andrei, fă-mi preview-uri", {
      handoff_to: "producer",
      artifact: "shorts/candidates.json",
    });

  // producer(preview), with a recovered error
  tl.wait(4).emit("producer", "task_started", "Randez preview-uri mici");
  for (const n of [3, 6, 9]) tl.wait(2).emit("producer", "progress", `Preview ${n} din 12`, { progress: n / 12 });
  tl.wait(1).emit("producer", "error", "FFmpeg a căzut la clipul 10")
    .wait(3).emit("producer", "log", "Clipul 10 a mers la reîncercare");
  for (const n of [11, 12]) tl.wait(2).emit("producer", "progress", `Preview ${n} din 12`, { progress: n / 12 });
  tl
    .wait(1).emit("producer", "task_done", "12 preview-uri gata", { artifact: "shorts/previews/" })
    .wait(1).emit("producer", "handoff", "Elena, preview-urile sunt gata", {
      handoff_to: "clipper",
      artifact: "shorts/previews/",
    });

  // shorts approval
  tl.wait(4).emit("clipper", "approval_requested", "Am 12 shorts propuse, alegi tu?", {
    approval_id: DEMO_APPROVALS.shorts,
  })
    .wait(2).emit("manager", "waiting", "Aștept aprobarea shorts")
    .wait(12).emit("clipper", "approval_resolved", "Ai ales 5 shorts", { approval_id: DEMO_APPROVALS.shorts })
    .wait(2).emit("clipper", "handoff", "Andrei, randează-le", {
      handoff_to: "producer",
      artifact: "shorts/approved.json",
    })
    .wait(1).emit("clipper", "handoff", "Acum le scriu textele", {
      handoff_to: "copywriter",
      artifact: "shorts/approved.json",
    });

  // producer ∥ copywriter
  tl.wait(4).emit("producer", "task_started", "Randez 5 shorts în 3 formate")
    .wait(1).emit("copywriter", "task_started", "Scriu titluri și descrieri");
  for (let i = 1; i <= 5; i++) {
    tl.wait(2).emit("producer", "progress", `Short ${i} din 5`, { progress: i / 5 });
    if (i === 3) tl.wait(1).emit("producer", "warning", "Fața iese din cadru: short 3, 1:1");
    if (i <= 4) tl.wait(1).emit("copywriter", "progress", `Texte ${i * 25}%`, { progress: i / 4 });
    if (i === 4) {
      tl.wait(1).emit("copywriter", "log", "10 titluri YouTube, cu scor")
        .wait(1).emit("copywriter", "task_done", "Titluri, descrieri, capitole", { artifact: "texts/titles.json" })
        .wait(1).emit("copywriter", "handoff", "Victor, ai capitolele", {
          handoff_to: "editor",
          artifact: "texts/chapters.json",
        });
    }
  }
  tl.wait(1).emit("producer", "task_done", "15 clipuri MP4 gata", { artifact: "out/shorts/" })
    .wait(1).emit("producer", "handoff", "Victor, clipurile sunt gata", { handoff_to: "editor", artifact: "out/shorts/" });

  // editor(shorts): final FCPXML
  tl.wait(4).emit("editor", "task_started", "Fac FCPXML-ul final")
    .progress("editor", 3, 2, (i) => ["Punch-in pe poante", "Capitole și markere", "Proiecte verticale"][i - 1]!)
    .wait(1).emit("editor", "task_done", "FCPXML gata", { artifact: "out/demo-ep12.fcpxml" })
    .wait(1).emit("editor", "handoff", "Matei, totul e în out/", { handoff_to: "manager", artifact: "out/demo-ep12.fcpxml" });

  // manager: report, done
  tl.wait(4).emit("manager", "task_started", "Scriu raportul")
    .wait(3).emit("manager", "task_done", "Raport gata", { artifact: "out/report.md" })
    .wait(2).emit("manager", "job_done", "Gata! Episodul e livrat");

  return tl.done();
}

export function toJsonl(events: StudioEvent[]): string {
  return events.map((e) => JSON.stringify(e)).join("\n") + "\n";
}
