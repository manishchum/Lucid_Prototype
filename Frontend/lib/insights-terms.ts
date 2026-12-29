/**
 * One glossary for the whole Content insights page, written for a non-technical reader.
 * Every column label, hover explanation and the "How this is measured" card read from here,
 * so a number is always called the same thing and explained the same way.
 */

export interface Term {
  label: string
  /** One or two plain sentences, shown on hover and in the guide. */
  hint: string
}

export const TERMS = {
  play: {
    label: "Play",
    hint: "One time someone listens to a podcast or watches a video. If they stop for more than 5 minutes, or change the language, the next time counts as a new play.",
  },
  plays: {
    label: "Plays",
    hint: "How many times it was played.",
  },
  learners: {
    label: "Learners",
    hint: "People who played it at least once. Someone who plays it ten times is still one learner.",
  },
  totalTime: {
    label: "Total time",
    hint: "All the time the audio or video was really playing, added up. Skipping ahead adds nothing.",
  },
  avgPlayLength: {
    label: "Average length of a play",
    hint: "Total time divided by the number of plays.",
  },
  timePerLearner: {
    label: "Time per learner",
    hint: "Total time divided by the number of learners.",
  },
  finished: {
    label: "Finished it",
    hint: "Share of learners who finished. They either played at least 90% of it in total, or played more than half of it and reached the end.",
  },
  actuallyPlayed: {
    label: "Actually played",
    hint: "On average, how much of it learners really listened to or watched. 100% means all of it. Skipping ahead does not count.",
  },
  gotAsFar: {
    label: "How far they got",
    hint: "On average, the furthest point learners reached, even if they skipped ahead to get there. Compare it with 'Actually played': a big gap means people are skipping around.",
  },
  tried: {
    label: "Tried it",
    hint: "Of the learners who opened this module, the share who played this podcast or video.",
  },
  openedBy: {
    label: "Opened by",
    hint: "Learners who opened this module, whether or not they played its podcast or video.",
  },
  length: {
    label: "Length",
    hint: "How long the podcast or video is.",
  },
} satisfies Record<string, Term>

export const PODCAST_LABEL = "Podcast"
export const VIDEO_LABEL = "Explainer video"

export function typeLabel(t: "podcast" | "video"): string {
  return t === "podcast" ? PODCAST_LABEL : VIDEO_LABEL
}

export function platformLabel(p: string): string {
  return p === "web" ? "Website" : p === "mobile" ? "Mobile app" : p
}

/** Hover text for the quiz-result groups. */
export const OUTCOME_GROUP_HINTS = {
  podcast_only: "Played the podcast but not the video before their latest quiz attempt.",
  video_only: "Watched the video but not the podcast before their latest quiz attempt.",
  both: "Played both the podcast and the video before their latest quiz attempt.",
  neither: "Opened the module but did not play its podcast or video (recorded after tracking began).",
} as const
