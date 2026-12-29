/**
 * Pure (no firebase / browser imports) session accounting for podcast / explainer-video insights (web).
 * Mirrors Lucid_Mobile/src/utils/contentSession.ts: keep the accounting rules identical.
 * Shared scenarios: scripts/fixtures/contentSessionScenarios.json (same file in the mobile repo).
 */

export type ContentType = "podcast" | "video";

/** Forward jump allowance: wall * max(rate,1) * RATE_TOLERANCE + JUMP_SLACK_SECONDS (shared with mobile). */
const RATE_TOLERANCE = 1.25;
const JUMP_SLACK_SECONDS = 0.5;
/** Reaching the end only counts if at least this share of the content was really played. */
const END_REQUIRES_WATCHED_RATIO = 0.5;

/** Module language code (as used on the module page) -> language name stored on the server. */
const LANGUAGE_MAP: Record<string, string> = {
  en: "en", english: "en",
  hi: "hinglish", hinglish: "hinglish",
  de: "german", es: "spanish", fr: "french", it: "italian", ru: "russian", pl: "polish",
  uk: "ukrainian", ro: "romanian", nl: "dutch", bn: "bengali", ta: "tamil", te: "telugu",
  mr: "marathi", kn: "kannada", pa: "punjabi", gu: "gujarati", ur: "urdu", or: "odia",
};

export function toServerLanguage(code?: string | null): string {
  const c = (code || "en").trim().toLowerCase();
  return LANGUAGE_MAP[c] ?? c;
}

export interface SessionMeta {
  processedModuleId: string;
  contentType: ContentType;
  language: string;
}

export interface SessionSnapshot {
  session_id: string;
  processed_module_id: string;
  content_type: ContentType;
  surface: "web";
  language: string;
  started_at: string;
  watched_seconds: number;
  content_duration_seconds: number;
  max_position_seconds: number;
  reached_end: boolean;
}

export function newSessionId(): string {
  const rand = () => Math.random().toString(36).slice(2, 10);
  return `w${Date.now().toString(36)}${rand()}${rand()}`.slice(0, 40);
}

export class SessionAccumulator {
  readonly sessionId: string;
  readonly startedAtMs: number;
  private watched = 0;
  private maxPos = 0;
  private duration = 0;
  private reachedEnd = false;
  private lastPos: number | null = null;
  private lastTs = 0;
  private lastPlaying = false;
  private lastActivityTs: number;

  constructor(readonly meta: SessionMeta, nowMs: number, sessionId: string = newSessionId()) {
    this.sessionId = sessionId;
    this.startedAtMs = nowMs;
    this.lastActivityTs = nowMs;
  }

  get isPlaying() { return this.lastPlaying; }
  get idleSinceMs() { return this.lastActivityTs; }
  get isEmpty() { return this.watched < 1; }

  update(
    input: { positionSec: number; durationSec: number; playing: boolean; rate?: number },
    nowMs: number,
  ): void {
    const pos = Number.isFinite(input.positionSec) && input.positionSec > 0 ? input.positionSec : 0;
    if (Number.isFinite(input.durationSec) && input.durationSec > 0) {
      this.duration = Math.max(this.duration, input.durationSec);
    }
    if (input.playing) {
      if (this.lastPlaying && this.lastPos !== null) {
        const wall = Math.max(0, (nowMs - this.lastTs) / 1000);
        const delta = pos - this.lastPos;
        const rate = Number.isFinite(input.rate) && (input.rate as number) > 0 ? (input.rate as number) : 1;
        if (delta > 0 && delta <= wall * Math.max(rate, 1) * RATE_TOLERANCE + JUMP_SLACK_SECONDS) {
          this.watched += delta;
        }
      }
      this.maxPos = Math.max(this.maxPos, pos);
      this.lastActivityTs = nowMs;
    }
    if (
      this.duration > 0 &&
      pos >= this.duration - 0.5 &&
      this.watched >= this.duration * END_REQUIRES_WATCHED_RATIO
    ) {
      this.reachedEnd = true;
    }
    this.lastPlaying = input.playing;
    this.lastPos = pos;
    this.lastTs = nowMs;
  }

  snapshot(): SessionSnapshot {
    return {
      session_id: this.sessionId,
      processed_module_id: this.meta.processedModuleId,
      content_type: this.meta.contentType,
      surface: "web",
      language: this.meta.language,
      started_at: new Date(this.startedAtMs).toISOString(),
      watched_seconds: Math.round(this.watched),
      content_duration_seconds: Math.round(this.duration),
      max_position_seconds: Math.round(this.maxPos),
      reached_end: this.reachedEnd,
    };
  }
}
