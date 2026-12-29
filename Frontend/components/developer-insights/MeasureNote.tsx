export function MeasureNote() {
  return (
    <details className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-600">
      <summary className="cursor-pointer font-medium text-slate-800">How this is measured</summary>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        <li><b>Session:</b> one continuous listen or watch. A pause longer than 5 minutes, or a switch of language or track, starts a new session. Sessions still playing are included.</li>
        <li><b>Time:</b> media time actually played. Skipping ahead or scrubbing does not count, and a session is capped at 1.5x the content length.</li>
        <li><b>Learner:</b> a distinct user with at least one session in the range. Numbers are per learner and module, so many sessions by one learner count once.</li>
        <li><b>% of learners who completed:</b> a learner completed a module format when any of their sessions completed, or their total time played reached 90% of its length.</li>
        <li><b>Avg % watched:</b> time actually played divided by content length, per learner, averaged. Skipping ahead does not raise it.</li>
        <li><b>Avg furthest point:</b> how far into the content each learner got, averaged. Skipping ahead raises it, so compare it with % watched.</li>
        <li><b>Reach:</b> % of learners who opened the module that played this format.</li>
        <li><b>Peak times and trend:</b> when sessions started, in the selected timezone.</li>
        <li><b>Internal staff:</b> accounts on the company email domain are excluded while the toggle is on.</li>
        <li><b>Format groups:</b> learners grouped by the formats they used in the range. This is observational: learners choose their format.</li>
        <li><b>Quiz result:</b> latest attempt only (a retake replaces the earlier result).</li>
        <li>Tracking started at launch: there is no earlier history, and learners on an old app version are not counted until they update.</li>
      </ul>
    </details>
  )
}
