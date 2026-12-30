/**
 * Plain-assert check of the web session accounting against the shared scenario fixture.
 * Run: npx tsx --tsconfig tsconfig.json scripts/content-session.check.ts
 * (No test runner in this project; the same fixture is run by jest in Lucid_Mobile.)
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { SessionAccumulator, toServerLanguage, newSessionId } from "../lib/content-session";

interface Tick { t_ms: number; pos: number; dur: number; playing: boolean; rate?: number }
interface Scenario {
  name: string;
  ticks: Tick[];
  expected: {
    watched_seconds: number;
    max_position_seconds: number;
    reached_end: boolean;
    content_duration_seconds: number;
  };
}

const T0 = 1_000_000;
const meta = { processedModuleId: "pm-1", contentType: "podcast" as const, language: "en" };
const scenarios: Scenario[] = JSON.parse(
  readFileSync(join(__dirname, "fixtures", "contentSessionScenarios.json"), "utf-8"),
);

let failed = 0;
const report = (name: string, ok: boolean, detail = "") => {
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : "  " + detail}`);
  if (!ok) failed++;
};

for (const sc of scenarios) {
  const acc = new SessionAccumulator(meta, T0);
  for (const t of sc.ticks) {
    acc.update({ positionSec: t.pos, durationSec: t.dur, playing: t.playing, rate: t.rate }, T0 + t.t_ms);
  }
  const s = acc.snapshot();
  const got = {
    watched_seconds: s.watched_seconds,
    max_position_seconds: s.max_position_seconds,
    reached_end: s.reached_end,
    content_duration_seconds: s.content_duration_seconds,
  };
  const ok = JSON.stringify(got) === JSON.stringify(sc.expected);
  report(sc.name, ok, `got ${JSON.stringify(got)} expected ${JSON.stringify(sc.expected)}`);
}

report("toServerLanguage maps codes", toServerLanguage("hi") === "hinglish" && toServerLanguage("de") === "german" && toServerLanguage(null) === "en");
const ids = new Set(Array.from({ length: 200 }, newSessionId));
report("newSessionId unique and valid", ids.size === 200 && [...ids].every((i) => /^[A-Za-z0-9_-]{8,64}$/.test(i)));
const bad = new SessionAccumulator(meta, T0);
bad.update({ positionSec: NaN, durationSec: NaN, playing: true }, T0);
report("bad numbers leave the session empty", bad.isEmpty && bad.snapshot().content_duration_seconds === 0);

console.log(failed ? `\n${failed} FAILED` : "\nAll passed");
process.exit(failed ? 1 : 0);
