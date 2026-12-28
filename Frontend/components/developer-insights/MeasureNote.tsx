export function MeasureNote() {
  return (
    <details className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-600">
      <summary className="cursor-pointer font-medium text-slate-800">How this is measured</summary>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        <li><b>Session:</b> one continuous listen or watch. A pause longer than 5 minutes, or a switch of language or track, starts a new session.</li>
        <li><b>Time:</b> media time actually played. Skipping ahead or scrubbing does not count, and a session is capped at 1.5x the content length.</li>
        <li><b>Completed:</b> at least 90% of the content played, or the end reached.</li>
        <li><b>Avg % watched:</b> time actually played divided by the content length, per session, averaged. Skipping ahead does not raise it.</li>
        <li><b>Avg furthest point:</b> how far into the content each session got, averaged. Skipping ahead raises it, so compare it with % watched.</li>
        <li><b>Learner:</b> a distinct user with at least one session in the range.</li>
        <li><b>Peak times:</b> when the session started, in IST.</li>
        <li><b>Format groups:</b> learners with activity on a module, grouped by the formats they used in the range. &ldquo;Neither&rdquo; means activity without a tracked podcast or video session.</li>
        <li><b>Quiz result:</b> latest attempt only (a retake replaces the earlier result).</li>
        <li>Tracking started at launch: there is no earlier history, and learners on an old app version are not counted until they update.</li>
      </ul>
    </details>
  )
}
