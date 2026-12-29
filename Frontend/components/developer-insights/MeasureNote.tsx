import { ChevronDown, HelpCircle } from "lucide-react"
import { formatDateTz } from "@/lib/insights-format"
import { TERMS } from "@/lib/insights-terms"

interface Props {
  /** Anchor id so a link elsewhere on the page can open the guide. */
  id?: string
  /** When recording began (ISO). Shown in the "good to know" list when known. */
  trackingStartedAt?: string | null
  /** Name of the time zone currently selected, e.g. "India (IST)". */
  timezoneLabel?: string
  /** Time zone id used to format the start date. */
  timezone?: string
  /** Whether team accounts are currently left out. */
  excludeInternal?: boolean
}

function Term({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <div className="rounded-lg bg-slate-50 p-3">
      <dt className="text-sm font-semibold text-slate-900">{name}</dt>
      <dd className="mt-1 text-sm leading-relaxed text-slate-600">{children}</dd>
    </div>
  )
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</h3>
      <dl className="grid gap-2 md:grid-cols-2">{children}</dl>
    </section>
  )
}

export function MeasureNote({ id, trackingStartedAt, timezoneLabel, timezone, excludeInternal = true }: Props) {
  return (
    <details id={id} className="group rounded-2xl border border-slate-200 bg-white text-sm text-slate-600 scroll-mt-4">
      <summary className="flex cursor-pointer list-none items-center gap-3 px-4 py-3 [&::-webkit-details-marker]:hidden">
        <HelpCircle className="h-5 w-5 shrink-0 text-indigo-500" aria-hidden="true" />
        <span className="flex-1">
          <span className="block font-medium text-slate-900">How this is measured</span>
          <span className="block text-xs text-slate-500">A plain-English guide to every number on this page</span>
        </span>
        <ChevronDown className="h-4 w-4 shrink-0 text-slate-400 transition-transform group-open:rotate-180" aria-hidden="true" />
      </summary>

      <div className="space-y-5 border-t border-slate-100 px-4 py-4">
        <p className="leading-relaxed">
          This page shows how learners use the <b>podcasts</b> and <b>explainer videos</b> that come with each module, in the
          mobile app and on the website. Nothing here is based on opinions or surveys: it is counted from what learners
          actually played.
        </p>

        <Group title="The basics">
          <Term name={TERMS.play.label}>{TERMS.play.hint}</Term>
          <Term name={TERMS.learners.label}>{TERMS.learners.hint}</Term>
          <Term name={TERMS.totalTime.label}>
            {TERMS.totalTime.hint} Time spent paused does not count either.
          </Term>
          <Term name="Averages">
            <span className="block"><b className="font-medium text-slate-800">{TERMS.avgPlayLength.label}:</b> {TERMS.avgPlayLength.hint}</span>
            <span className="mt-1 block"><b className="font-medium text-slate-800">{TERMS.timePerLearner.label}:</b> {TERMS.timePerLearner.hint}</span>
          </Term>
        </Group>

        <Group title="Reading the percentages">
          <Term name={TERMS.actuallyPlayed.label}>
            {TERMS.actuallyPlayed.hint} If a learner plays it in several goes, we add them up.
          </Term>
          <Term name={TERMS.gotAsFar.label}>{TERMS.gotAsFar.hint}</Term>
          <Term name={TERMS.finished.label}>{TERMS.finished.hint}</Term>
          <Term name={TERMS.tried.label}>{TERMS.tried.hint}</Term>
        </Group>

        <div className="rounded-lg border border-indigo-100 bg-indigo-50/60 p-3 text-sm leading-relaxed text-slate-700">
          <div className="mb-1 font-semibold text-slate-900">A quick example</div>
          Priya opens a 10-minute podcast, listens for 4 minutes, then drags the bar to the very end and stops.
          <ul className="mt-1.5 list-disc space-y-0.5 pl-5">
            <li><b>Actually played:</b> 40% (she listened to 4 of the 10 minutes).</li>
            <li><b>How far she got:</b> 100% (she reached the end).</li>
            <li><b>Finished it:</b> No (she did not really play at least half of it).</li>
          </ul>
          A big gap between the first two numbers across many learners usually means people skip to the end.
        </div>

        <Group title="The other sections">
          <Term name="Most and least played">
            Every module with a podcast or video that was played in this period, side by side. Click a module name to see it in detail.
          </Term>
          <Term name="Not played yet">
            Modules that have a podcast or video but nobody played it in this period. &ldquo;{TERMS.openedBy.label}&rdquo; shows how many
            learners opened the module anyway, so you can tell &ldquo;nobody saw it&rdquo; from &ldquo;people saw it but did not play it&rdquo;.
          </Term>
          <Term name="When people listen and watch">
            Counts the hour a play <i>started</i>, in the time zone you choose. &ldquo;Average per day&rdquo; evens out weeks where some
            weekdays appear more often than others.
          </Term>
          <Term name="Podcast, video and quiz results">
            Groups learners by what they played <i>before</i> their latest quiz attempt, and shows how each group did. This is a
            comparison, not proof: learners choose what to play, so do not read it as &ldquo;this format causes better scores&rdquo;.
            Groups with fewer than 10 quiz-takers are marked &ldquo;Small group&rdquo; because a few people can swing the numbers.
            Only the latest quiz attempt counts, so a retake replaces the earlier result.
          </Term>
        </Group>

        <section className="space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Good to know</h3>
          <ul className="list-disc space-y-1 pl-5 leading-relaxed">
            <li>
              Recording began
              {trackingStartedAt ? <> on <b>{formatDateTz(trackingStartedAt, timezone)}</b></> : null}. There is no history before that, and
              learners who have not updated to the newest version of the mobile app are not counted until they do.
            </li>
            <li>A play appears here a few minutes after the learner stops. One that is still going shows what has been played so far.</li>
            <li>
              {excludeInternal
                ? "Accounts used by our own team are left out, so test plays do not inflate the numbers. You can switch this off in the filters."
                : "Accounts used by our own team are included right now, so test plays may be counted. You can leave them out in the filters."}
            </li>
            <li>
              Days and hours follow the time zone you pick{timezoneLabel ? <> (currently <b>{timezoneLabel}</b>)</> : null}, and a time period
              always means whole days.
            </li>
            <li>A very small number of learners can make a percentage look dramatic. Look at the number of learners next to it.</li>
          </ul>
        </section>
      </div>
    </details>
  )
}
