/**
 * Podcast / explainer-video consumption tracker (web). Mirrors the mobile tracker
 * (Lucid_Mobile/src/utils/contentTracker.ts): keep the accounting rules in sync.
 * The pure accounting lives in lib/content-session.ts (unit-checked by scripts/content-session.check.ts).
 *
 * - One session per continuous listen/watch of one file. Watched time is the media position that
 *   actually advanced while playing, so seeking/scrubbing never inflates it.
 * - Sessions are cumulative; the latest snapshot is re-sent until the session closes and the
 *   backend merges (never shrinks), so retries and late flushes are safe.
 * - The queue is persisted in localStorage (same key/shape as mobile) so a closed tab loses nothing.
 * - Best effort and silent: never throws, never blocks playback.
 */
import { auth } from "@/lib/firebase";
import { fetchWithAuth } from "@/lib/fetch-with-auth";
import {
  SessionAccumulator,
  type ContentType,
  type SessionMeta,
  type SessionSnapshot,
} from "@/lib/content-session";

export {
  SessionAccumulator,
  toServerLanguage,
  newSessionId,
  type ContentType,
  type SessionMeta,
  type SessionSnapshot,
} from "@/lib/content-session";

const API_URL = process.env.NEXT_PUBLIC_BACKEND_URL;
const STORAGE_KEY = "@content_sessions_v1";
const FLUSH_INTERVAL_MS = 30_000;
const IDLE_NEW_SESSION_MS = 5 * 60_000;
const MAX_QUEUE = 60;
const MAX_AGE_MS = 4 * 24 * 3600_000;
const BATCH = 20;

interface Queued {
  owner: string; // firebase uid
  closed: boolean;
  savedAt: number;
  snap: SessionSnapshot;
}

class ContentTracker {
  private streams = new Map<ContentType, { acc: SessionAccumulator; owner: string; lastFlush: number }>();
  private queue = new Map<string, Queued>();
  private flushing = false;
  private pendingFlush = false;
  private listening = false;
  private loaded = false;

  private owner(): string | null {
    try { return auth?.currentUser?.uid ?? null; } catch { return null; }
  }

  private ensureListeners() {
    if (this.listening || typeof window === "undefined") return;
    this.listening = true;
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") {
        this.persist();
        this.flush(true);
      }
    });
    window.addEventListener("pagehide", () => {
      this.persist();
      this.flush(true);
    });
  }

  /** Load sessions left by a previous page/tab (lazily, on the first flush). Never throws. */
  private load(): void {
    if (this.loaded) return;
    this.loaded = true;
    try {
      if (typeof window === "undefined") return;
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const items: Array<[string, Queued]> = JSON.parse(raw);
      if (!Array.isArray(items)) return;
      const cutoff = Date.now() - MAX_AGE_MS;
      for (const entry of items) {
        const [id, q] = entry ?? [];
        if (typeof id === "string" && q && q.savedAt > cutoff && q.snap && !this.queue.has(id)) {
          // A session persisted by an earlier page can no longer grow.
          this.queue.set(id, { ...q, closed: true });
        }
      }
      this.trim();
    } catch {
      /* corrupt / blocked storage: ignore */
    }
  }

  private persist(): void {
    this.load(); // merge stored entries first so an early persist never overwrites them
    try {
      if (typeof window === "undefined") return;
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify([...this.queue.entries()]));
    } catch {
      /* private mode / quota: ignore */
    }
  }

  private trim(): void {
    while (this.queue.size > MAX_QUEUE) {
      const oldest = [...this.queue.entries()].sort((a, b) => a[1].savedAt - b[1].savedAt)[0];
      if (!oldest) break;
      this.queue.delete(oldest[0]);
    }
  }

  onUpdate(
    stream: ContentType,
    meta: SessionMeta,
    input: { positionSec: number; durationSec: number; playing: boolean; rate?: number },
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
    try {
      const cur = this.streams.get(stream);
      if (!cur) return;
      this.streams.delete(stream);
      this.stage(cur.acc, cur.owner, true);
      this.flush(false);
    } catch {
      /* ignore */
    }
  }

  private stage(acc: SessionAccumulator, owner: string, closed: boolean) {
    if (acc.isEmpty) return;
    this.queue.set(acc.sessionId, { owner, closed, savedAt: Date.now(), snap: acc.snapshot() });
    this.trim();
  }

  async flush(keepalive: boolean): Promise<void> {
    if (this.flushing && !keepalive) {
      this.pendingFlush = true; // run once more when the current flush finishes
      return;
    }
    this.flushing = true;
    let rateLimited = false;
    try {
      this.load();
      const owner = this.owner();
      if (!owner || !API_URL) return;
      for (const [id, q] of this.queue) if (q.owner !== owner) this.queue.delete(id);

      const pending = [...this.queue.values()];
      for (let i = 0; i < pending.length; i += BATCH) {
        const chunk = pending.slice(i, i + BATCH);
        try {
          const res = await fetchWithAuth(`${API_URL}/api/content-events`, {
            method: "POST",
            body: JSON.stringify({
              client_sent_at: new Date().toISOString(),
              events: chunk.map((c) => c.snap),
            }),
            keepalive,
          });
          if (res.ok) {
            for (const c of chunk) if (c.closed) this.queue.delete(c.snap.session_id);
          } else if (res.status === 400 || res.status === 422) {
            // Validation errors will never succeed; drop instead of retrying forever.
            for (const c of chunk) this.queue.delete(c.snap.session_id);
          } else {
            // 429 (rate limited), 5xx, auth problems: keep the whole queue, stop this flush and
            // wait for the next scheduled one (no tight retry).
            if (res.status === 429) rateLimited = true;
            break;
          }
        } catch {
          break; // offline / token problem: retry on the next flush
        }
      }
    } catch {
      /* ignore */
    } finally {
      this.persist();
      this.flushing = false;
      if (this.pendingFlush) {
        this.pendingFlush = false;
        if (!rateLimited) void this.flush(false); // after a 429 wait for the next scheduled flush
      }
    }
  }
}

export const contentTracker = new ContentTracker();
