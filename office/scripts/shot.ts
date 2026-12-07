// Screenshots of the office, for checking the look without a browser window.
//   npm run shot                                  → shots/full.png (?preview=41, quality high)
//   npm run shot -- --name desk --focus ioana     → shots/desk.png, zoomed on Ioana's desk
//   npm run shot -- --quality low --preview 0 --size 1280x800
// Starts its own Vite dev server, renders with Playwright's headless Chromium (WebGL through
// SwiftShader, no GPU needed) and waits for the scene to report it is ready. shots/ is git-ignored.
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import { chromium } from "playwright";
import { createServer } from "vite";

const { values: args } = parseArgs({
  options: {
    name: { type: "string", default: "full" },
    preview: { type: "string", default: "41" },
    quality: { type: "string", default: "high" },
    focus: { type: "string" },
    size: { type: "string", default: "1600x1000" },
    timeout: { type: "string", default: "300000" },
    /** extra query string, e.g. "ao=debug" */
    extra: { type: "string" },
  },
});

const root = fileURLToPath(new URL("..", import.meta.url));
const outDir = fileURLToPath(new URL("../shots/", import.meta.url));
mkdirSync(outDir, { recursive: true });
const [width, height] = args.size.split("x").map(Number) as [number, number];

const server = await createServer({ root, logLevel: "error", server: { port: 0, strictPort: false } });
await server.listen();
const address = server.httpServer?.address();
const port = typeof address === "object" && address ? address.port : 5173;

const browser = await chromium.launch({
  args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"],
});
try {
  const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 1 });
  page.on("console", (m) => {
    if ((m.type() === "error" || m.type() === "warning") && !m.text().includes("synchronously unmount")) console.log(`[browser ${m.type()}] ${m.text()}`);
  });
  page.on("pageerror", (e) => console.log(`[page error] ${e.message}`));

  const params = new URLSearchParams({ preview: args.preview, quality: args.quality, shot: "1" });
  if (args.focus) params.set("focus", args.focus);
  for (const [k, v] of new URLSearchParams(args.extra ?? "")) params.set(k, v);
  const url = `http://localhost:${port}/?${params}`;
  const t0 = Date.now();
  await page.goto(url);
  await page.waitForFunction(() => (window as unknown as { __officeReady?: boolean }).__officeReady === true, null, {
    timeout: Number(args.timeout),
  });
  const out = `${outDir}${args.name}.png`;
  await page.screenshot({ path: out, timeout: Number(args.timeout) });
  console.log(`${out}  (${url}, ${((Date.now() - t0) / 1000).toFixed(1)} s)`);
} finally {
  await browser.close();
  await server.close();
}
