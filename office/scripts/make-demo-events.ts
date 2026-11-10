// Writes public/demo-events.jsonl from src/demo/timeline.ts.
// Run: npm run demo:events
import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { buildDemoEvents, toJsonl } from "../src/demo/timeline";

const out = fileURLToPath(new URL("../public/demo-events.jsonl", import.meta.url));
const events = buildDemoEvents();
writeFileSync(out, toJsonl(events));
const last = events.at(-1);
const seconds = last ? (Date.parse(last.ts) - Date.parse(events[0]!.ts)) / 1000 : 0;
console.log(`${events.length} events, ${seconds} s at 1× → ${out}`);
