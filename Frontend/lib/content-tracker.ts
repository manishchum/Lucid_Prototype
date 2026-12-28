/**
 * Podcast / explainer-video consumption tracker (web). Mirrors the mobile tracker
 * (Lucid_Mobile/src/utils/contentSession.ts): keep the accounting rules in sync.
 *
 * - One session per continuous listen/watch of one file. Watched time is the media position that
 *   actually advanced while playing, so seeking/scrubbing never inflates it.
 * - Sessions are cumulative; the latest snapshot is re-sent until the session closes and the
 *   backend merges (never shrinks), so retries and late flushes are safe.
 * - Best effort and silent: never throws, never blocks playback.
 */
import { auth } from "@/lib/firebase";
import { fetchWithAuth } from "@/lib/fetch-with-auth";

export type ContentType = "podcast" | "video";

const API_URL = process.env.NEXT_PUBLIC_BACKEND_URL;
const MAX_PLAYBACK_RATE = 2.5;
const SLACK_SECONDS = 1;
const END_REQUIRES_WATCHED_RATIO = 0.5;
const FLUSH_INTERVAL_MS = 30_000;
const IDLE_NEW_SESSION_MS = 5 * 60_000;
const BATCH = 20;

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

  update(input: { positionSec: number; durationSec: number; playing: boolean }, nowMs: number): void {
    const pos = Number.isFinite(input.positionSec) && input.positionSec > 0 ? input.positionSec : 0;
    if (Number.isFinite(input.durationSec) && input.durationSec > 0) {
      this.duration = Math.max(this.duration, input.durationSec);
    }
    if (input.playing) {
      if (this.lastPlaying && this.lastPos !== null) {
        const wall = Math.max(0, (nowMs - this.lastTs) / 1000);
        const delta = pos - this.lastPos;
        if (delta > 0 && delta <= wall * MAX_PLAYBACK_RATE + SLACK_SECONDS) this.watched += delta;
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

interface Queued { owner: string; closed: boolean; snap: SessionSnapshot }

class ContentTracker {
  private streams = new Map<ContentType, { acc: SessionAccumulator; owner: string; lastFlush: number }>();
  private queue = new Map<string, Queued>();
  private flushing = false;
  private listening = false;

  private owner(): string | null {
    try { return auth?.currentUser?.uid ?? null; } catch { return null; }
  }

  private ensureListeners() {
    if (this.listening || typeof window === "undefined") return;
    this.listening = true;
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") this.flush(true);
    });
    window.addEventListener("pagehide", () => this.flush(true));
  }

  onUpdate(
    stream: ContentType,
    meta: SessionMeta,
    input: { positionSec: number; durationSec: number; playing: boolean },
  ): void {
    try {
      this.ensureListeners();
      const now = Date.now();
      const owner = this.owner();
      if (!owner) return;

      let cur = this.streams.get(stream);
      if (cur) {
        const changed =
          cur.owner !== owner ||
          cur.acc.meta.processedModuleId !== meta.processedModuleId ||
          cur.acc.meta.language !== meta.language;
        const idleTooLong = !cur.acc.isPlaying && input.playing && now - cur.acc.idleSinceMs > IDLE_NEW_SESSION_MS;
        if (changed || idleTooLong) {
          this.close(stream);
          cur = undefined;
        }
      }
      if (!cur) {
        if (!input.playing) return; // opening/viewing is not consumption
        cur = { acc: new SessionAccumulator(meta, now), owner, lastFlush: now };
        this.streams.set(stream, cur);
      }

      const wasPlaying = cur.acc.isPlaying;
      cur.acc.update(input, now);
      this.stage(cur.acc, owner, false);

      if ((wasPlaying && !input.playing) || now - cur.lastFlush >= FLUSH_INTERVAL_MS) {
        cur.lastFlush = now;
        this.flush(false);
      }
    } catch {
      /* tracking must never affect playback */
    }
  }

  close(stream: ContentType): void {
    const cur = this.streams.get(stream);
    if (!cur) return;
    this.streams.delete(stream);
    this.stage(cur.acc, cur.owner, true);
    this.flush(false);
  }

  private stage(acc: SessionAccumulator, owner: string, closed: boolean) {
    if (acc.isEmpty) return;
    this.queue.set(acc.sessionId, { owner, closed, snap: acc.snapshot() });
  }

  async flush(keepalive: boolean): Promise<void> {
    if (this.flushing && !keepalive) return;
    this.flushing = true;
    try {
      const owner = this.owner();
      if (!owner || !API_URL) return;
      for (const [id, q] of this.queue) if (q.owner !== owner) this.queue.delete(id);

      const pending = [...this.queue.values()];
      for (let i = 0; i < pending.length; i += BATCH) {
        const chunk = pending.slice(i, i + BATCH);
        try {
          const res = await fetchWithAuth(`${API_URL}/api/content-events`, {
            method: "POST",
            body: JSON.stringify({ events: chunk.map((c) => c.snap) }),
            keepalive,
          });
          if (res.ok || res.status === 400 || res.status === 422) {
            // 4xx validation errors will never succeed; drop instead of retrying forever.
            for (const c of chunk) if (c.closed || !res.ok) this.queue.delete(c.snap.session_id);
          } else {
            break;
          }
        } catch {
          break; // offline / token problem: retry on the next flush
        }
      }
    } finally {
      this.flushing = false;
    }
  }
}

export const contentTracker = new ContentTracker();
