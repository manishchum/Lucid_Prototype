import { cn } from "@/lib/utils";
import { User } from "lucide-react";
import { resolveAvatar } from "@/lib/avatars";

// Fine film grain for the profile cover
const GRAIN_SVG =
  "<svg xmlns='http://www.w3.org/2000/svg' width='160' height='160'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' stitchTiles='stitch'/>" +
  "<feColorMatrix values='0 0 0 0 .3  0 0 0 0 .3  0 0 0 0 .34  0 0 0 .6 0'/></filter><rect width='100%' height='100%' filter='url(#n)'/></svg>";
const GRAIN = `url("data:image/svg+xml,${encodeURIComponent(GRAIN_SVG)}")`;

const DEFAULT_COVER = "#DBE5FF"; // Lucid blue, used when there is no avatar colour

function hexToHsl(hex: string): [number, number, number] {
  const n = parseInt(hex.slice(1), 16);
  const r = ((n >> 16) & 255) / 255, g = ((n >> 8) & 255) / 255, b = (n & 255) / 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2, d = max - min;
  if (d === 0) return [0, 0, l];
  const s = d / (1 - Math.abs(2 * l - 1));
  const h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [(h * 60 + 360) % 360, s, l];
}

/** Same hue as the avatar background, deeper and more saturated so the pastel reads as a cover. */
function coverGradient(color?: string | null): string {
  const [h, s] = hexToHsl(/^#[0-9a-fA-F]{6}$/.test(color ?? "") ? (color as string) : DEFAULT_COVER);
  const sat = Math.round(Math.min(0.75, Math.max(0.45, s * 0.9)) * 100);
  return `linear-gradient(140deg, hsl(${Math.round(h)} ${sat}% 88%) 0%, hsl(${Math.round(h)} ${sat}% 78%) 52%, hsl(${Math.round(h)} ${sat}% 68%) 100%)`;
}

/** Soft sky with cloud shapes and grain, tinted with the avatar's background colour. Size it via className. */
export function ProfileCover({ className, color }: { className?: string; color?: string | null }) {
  return (
    <div
      className={cn("relative overflow-hidden", className)}
      style={{ background: coverGradient(color) }}
    >
      <span className="absolute -left-6 top-3 h-14 w-32 rounded-full bg-white/55 blur-xl" />
      <span className="absolute left-16 top-9 h-12 w-36 rounded-full bg-white/45 blur-xl" />
      <span className="absolute -right-8 -top-4 h-16 w-28 rounded-full bg-white/50 blur-xl" />
      <span className="absolute left-1/2 top-2 h-16 w-48 rounded-full bg-white/35 blur-2xl" />
      <span className="absolute inset-0 opacity-40 mix-blend-multiply" style={{ backgroundImage: GRAIN }} />
    </div>
  );
}

/** Round avatar: the saved preset, else a stable default for the user. Never initials. */
export const ProfileAvatar = ({ src, userId, className }: { src?: string | null; userId?: string | null; className?: string }) => {
  const resolved = resolveAvatar(src, userId);
  return resolved ? (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={resolved} alt="" className={cn("shrink-0 rounded-full bg-lucid-softer object-cover", className)} />
  ) : (
    // No avatar files added yet: neutral placeholder
    <span className={cn("grid shrink-0 place-items-center rounded-full bg-lucid-softer text-lucid", className)} aria-hidden>
      <User className="size-1/2" />
    </span>
  );
};
