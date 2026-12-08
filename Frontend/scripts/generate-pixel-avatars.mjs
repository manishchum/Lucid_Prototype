// Generates the original blocky pixel-art profile avatars (public/avatars/mc-<n>.svg).
// Original designs, no Mojang characters or textures. Run:  node scripts/generate-pixel-avatars.mjs
// then:  npm run avatars:build
import { writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const out = join(dirname(fileURLToPath(import.meta.url)), "..", "public", "avatars");
mkdirSync(out, { recursive: true });

const SKIN = { fair: "#F6D5B8", light: "#EBBE96", tan: "#D29D6D", brown: "#A66F47", deep: "#74492D", metal: "#B9C4CF", coral: "#F28F80", sky: "#8CC3EE", lilac: "#BBA2EE" };
const HAIR = { black: "#2B2B33", brown: "#6B4426", auburn: "#9A4B2A", blond: "#E5C25B", grey: "#B5B9C2", blue: "#3F6FE0", pink: "#E86FA8", teal: "#2FA89A", white: "#F4F4F6" };
const BG = ["#DBE5FF", "#FFE3D3", "#DCF5E4", "#FDEEC7", "#ECE3FF", "#D8F1F7", "#FFDDE6", "#E4EAF2"];

const shade = (hex, amt) => {
  const n = parseInt(hex.slice(1), 16);
  const c = (v) => Math.max(0, Math.min(255, v + amt));
  return "#" + [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => c(v).toString(16).padStart(2, "0")).join("");
};
const rng = (seed) => () => ((seed = (seed + 0x6d2b79f5) | 0), (((t) => ((t ^ (t >>> 15)) * (t | 1)) ^ ((t ^ (t >>> 15)) * (t | 1) ^ 0) >>> 0)(seed) % 1000) / 1000);

// Head is 8x8 at (2,2)..(9,9) on a 12x12 canvas, padded by 1.5 in the viewBox so the circular crop never clips it. Eyes y=6, mouth y=7-9.
const HAIRSTYLES = {
  none: () => [],
  short: (c) => [[2, 1, 8, 3, c], [2, 4, 1, 1, c], [9, 4, 1, 1, c]],
  fringe: (c) => [[2, 1, 8, 2, c], [2, 3, 3, 1, c], [7, 3, 3, 1, c], [2, 4, 1, 1, c], [9, 4, 1, 1, c]],
  long: (c) => [[2, 1, 8, 3, c], [1, 2, 1, 8, c], [10, 2, 1, 8, c], [2, 4, 1, 5, c], [9, 4, 1, 5, c]],
  afro: (c) => [[2, 0, 8, 1, c], [1, 1, 10, 3, c], [0, 2, 1, 3, c], [11, 2, 1, 3, c], [1, 4, 1, 2, c], [10, 4, 1, 2, c]],
  mohawk: (c) => [[5, 0, 2, 4, c]],
  spiky: (c) => [[2, 2, 8, 1, c], [2, 1, 1, 1, c], [4, 1, 1, 1, c], [6, 1, 1, 1, c], [8, 1, 1, 1, c], [3, 0, 1, 1, c], [5, 0, 2, 1, c], [8, 0, 1, 1, c], [2, 3, 1, 1, c], [9, 3, 1, 1, c]],
  bob: (c) => [[2, 1, 8, 3, c], [1, 2, 1, 5, c], [10, 2, 1, 5, c], [2, 4, 1, 3, c], [9, 4, 1, 3, c]],
  buns: (c) => [[2, 1, 8, 3, c], [2, 4, 1, 1, c], [9, 4, 1, 1, c], [1, 1, 2, 2, c], [9, 1, 2, 2, c]],
  beanie: (c) => [[2, 1, 8, 3, c], [2, 3, 8, 1, shade(c, -28)], [5, 0, 2, 1, shade(c, 30)]],
  cap: (c) => [[2, 1, 8, 2, c], [1, 3, 10, 1, shade(c, -35)], [4, 2, 4, 1, shade(c, 25)]],
};

const EYES = {
  normal: (e) => [[3, 6, 1, 1, "#FFFFFF"], [4, 6, 1, 1, e], [7, 6, 1, 1, e], [8, 6, 1, 1, "#FFFFFF"]],
  wide: (e) => [[3, 5, 2, 2, "#FFFFFF"], [4, 5, 1, 2, e], [7, 5, 2, 2, "#FFFFFF"], [7, 5, 1, 2, e]],
  happy: (e) => [[3, 6, 2, 1, e], [7, 6, 2, 1, e], [3, 5, 1, 1, e], [8, 5, 1, 1, e]],
  sleepy: (e) => [[3, 6, 2, 1, e], [7, 6, 2, 1, e]],
  dots: (e) => [[3, 6, 1, 1, e], [8, 6, 1, 1, e]],
};
const MOUTH = {
  smile: (m) => [[4, 8, 4, 1, m], [3, 7, 1, 1, m], [8, 7, 1, 1, m]],
  neutral: (m) => [[4, 8, 4, 1, m]],
  grin: (m) => [[3, 8, 6, 1, m], [4, 9, 4, 1, "#FFFFFF"]],
  open: (m) => [[5, 8, 2, 2, m]],
  smirk: (m) => [[4, 8, 3, 1, m], [7, 7, 1, 1, m]],
};
const ACC = {
  none: () => [],
  glasses: () => [[2, 5, 4, 1, "#3B66F5"], [6, 5, 4, 1, "#3B66F5"], [2, 7, 4, 1, "#3B66F5"], [6, 7, 4, 1, "#3B66F5"], [2, 6, 1, 1, "#3B66F5"], [5, 6, 2, 1, "#3B66F5"], [9, 6, 1, 1, "#3B66F5"]],
  shades: () => [[2, 5, 8, 2, "#23232B"], [3, 5, 2, 1, "#4B5563"], [7, 5, 2, 1, "#4B5563"]],
  headphones: () => [[1, 4, 1, 4, "#3B66F5"], [10, 4, 1, 4, "#3B66F5"], [0, 5, 1, 2, "#2A4FC4"], [11, 5, 1, 2, "#2A4FC4"], [2, 1, 8, 1, "#3B66F5"]],
  freckles: () => [[3, 7, 1, 1, "#B0794F"], [5, 7, 1, 1, "#B0794F"], [8, 7, 1, 1, "#B0794F"], [6, 6, 1, 1, "#B0794F00"]],
  bandana: () => [[2, 3, 8, 1, "#E5484D"], [2, 4, 1, 1, "#E5484D"], [9, 4, 1, 1, "#E5484D"]],
  antenna: () => [[5, 0, 2, 1, "#E5484D"], [5, 1, 2, 1, "#6B7280"]],
};

// [skin, hairStyle, hair, eyes, eyeColor, mouth, accessory, bg]
const AVATARS = [
  ["light", "short", "brown", "normal", "#2F5DD0", "smile", "none", 0],
  ["tan", "long", "black", "normal", "#3A2A1C", "smile", "none", 1],
  ["deep", "afro", "black", "happy", "#1F1F26", "grin", "none", 2],
  ["fair", "fringe", "blond", "normal", "#2FA89A", "neutral", "freckles", 3],
  ["brown", "bob", "auburn", "wide", "#2B2B33", "smile", "glasses", 4],
  ["light", "spiky", "blue", "normal", "#2B2B33", "smirk", "none", 5],
  ["tan", "beanie", "teal", "normal", "#3A2A1C", "smile", "none", 6],
  ["deep", "short", "black", "sleepy", "#1F1F26", "neutral", "shades", 7],
  ["fair", "buns", "pink", "happy", "#2B2B33", "grin", "none", 0],
  ["brown", "mohawk", "white", "normal", "#2B2B33", "smirk", "headphones", 1],
  ["light", "cap", "blue", "normal", "#2F5DD0", "smile", "none", 2],
  ["tan", "short", "grey", "dots", "#2B2B33", "neutral", "glasses", 3],
  ["coral", "none", "black", "wide", "#2B2B33", "open", "none", 4],
  ["sky", "spiky", "white", "normal", "#2B2B33", "grin", "none", 5],
  ["lilac", "fringe", "pink", "happy", "#2B2B33", "smile", "none", 6],
  ["metal", "none", "black", "dots", "#22D3EE", "neutral", "antenna", 7],
  ["deep", "long", "auburn", "normal", "#1F1F26", "smile", "freckles", 0],
  ["fair", "short", "black", "normal", "#3A2A1C", "smile", "bandana", 1],
  ["light", "afro", "auburn", "happy", "#2B2B33", "grin", "glasses", 2],
  ["brown", "fringe", "black", "sleepy", "#1F1F26", "smirk", "none", 3],
  ["tan", "cap", "teal", "normal", "#2F5DD0", "grin", "none", 4],
  ["fair", "bob", "blue", "wide", "#2B2B33", "smile", "none", 5],
  ["deep", "beanie", "pink", "happy", "#1F1F26", "smile", "none", 6],
  ["light", "mohawk", "teal", "normal", "#2B2B33", "neutral", "shades", 7],
];

AVATARS.forEach(([skin, hs, hc, eyes, eyeColor, mouth, acc, bg], i) => {
  const base = SKIN[skin];
  const rects = [[-2, -2, 16, 16, BG[bg]], [2, 2, 8, 8, base]];
  // subtle pixel texture on the skin (seeded, so output is stable)
  const rand = rng(i * 977 + 13);
  for (let k = 0; k < 7; k++) {
    const x = 2 + Math.floor(rand() * 8), y = 2 + Math.floor(rand() * 8);
    rects.push([x, y, 1, 1, shade(base, rand() > 0.5 ? -9 : 7)]);
  }
  rects.push(...HAIRSTYLES[hs](HAIR[hc]));
  rects.push(...EYES[eyes](eyeColor));
  rects.push(...MOUTH[mouth](shade(base, -70)));
  rects.push(...ACC[acc]());
  const body = rects
    .filter((r) => !r[4].endsWith("00"))
    .map(([x, y, w, h, c]) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${c}"/>`)
    .join("");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="-1.5 -1.5 15 15" width="256" height="256" shape-rendering="crispEdges">${body}</svg>\n`;
  writeFileSync(join(out, `mc-${i + 1}.svg`), svg);
});
console.log(`Wrote ${AVATARS.length} avatars to public/avatars`);
