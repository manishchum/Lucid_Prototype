// Scans public/avatars for mc-<number>.svg and writes the avatar manifest used by
// the picker and cover colours (Frontend/lib/avatar-manifest.json) and by the backend (Backend/data/avatar_manifest.json).
// Run after adding or removing avatars:  npm run avatars:build
import { readdirSync, readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const avatarsDir = join(here, "..", "public", "avatars");
const targets = [
  join(here, "..", "lib", "avatar-manifest.json"),
  join(here, "..", "..", "Backend", "data", "avatar_manifest.json"),
];

const ids = readdirSync(avatarsDir)
  .map((f) => /^mc-(\d{1,3})\.svg$/.exec(f))
  .filter(Boolean)
  .map((m) => ({ id: m[0].replace(".svg", ""), n: Number(m[1]) }))
  .sort((a, b) => a.n - b.n)
  .map((a) => a.id);

// Background colour of each avatar = fill of its first <rect> (tints the profile cover).
const colors = {};
for (const id of ids) {
  const svg = readFileSync(join(avatarsDir, `${id}.svg`), "utf8");
  const m = /<rect[^>]*fill="(#[0-9a-fA-F]{6})"/.exec(svg);
  if (m) colors[id] = m[1].toUpperCase();
}

const json = JSON.stringify({ avatars: ids, colors }, null, 2) + "\n";
for (const t of targets) {
  mkdirSync(dirname(t), { recursive: true });
  writeFileSync(t, json);
}
console.log(`Avatar manifest written: ${ids.length} avatar(s)${ids.length ? " (" + ids[0] + " ... " + ids[ids.length - 1] + ")" : ""}`);
