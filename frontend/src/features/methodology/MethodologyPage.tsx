import { Card } from "@/components/ui/Card";
import { PageHeader } from "@/components/ui/PageHeader";

const SECTIONS: { title: string; body: string[] }[] = [
  {
    title: "How a score is produced",
    body: [
      "Dataset version → prompt version → model deployment + inference config → stored output → evaluator → metrics.",
      "Each step is versioned and immutable. An experiment freezes all of them into a manifest (with checksums) before any API call is made.",
      "Inference and evaluation are separate: model outputs are stored once and can be re-scored with a newer evaluator at no API cost.",
    ],
  },
  {
    title: "Metrics",
    body: [
      "Accuracy = correct ÷ answered. An answer counts if the model returned any output; outputs we cannot parse into a choice count as wrong.",
      "Coverage = answered ÷ planned. Provider failures that exhausted all retries lower coverage, not accuracy — and are shown, never hidden.",
      "95% CI is the Wilson score interval on accuracy. Small samples (e.g. 10 per subject) have wide intervals; overlapping intervals mean the difference may not be real.",
      "Macro accuracy is the unweighted mean of per-subject accuracies; the headline score is the micro average over all questions (the standard MMLU convention).",
    ],
  },
  {
    title: "Comparable conditions",
    body: [
      "Rows are labelled “Comparable” when they share the most common conditions on that leaderboard: dataset version, split, prompt version, number of shots, sample scope and evaluator.",
      "Rows measured differently are labelled “Different conditions” — still shown, but not an apples-to-apples comparison. Hover the label to see the exact conditions.",
      "We never interpolate or estimate missing scores. A model without a run on a benchmark simply has no score there.",
    ],
  },
  {
    title: "Sampling",
    body: [
      "Subsets are drawn per subject with a seeded hash, so the same seed always selects the same questions on any machine.",
      "Few-shot exemplars are the first k items of the dev split for the same subject (the original MMLU protocol).",
    ],
  },
  {
    title: "Reliability",
    body: [
      "Jobs are idempotent (one per sample × model × generation). Transient errors (rate limits, timeouts, 5xx) are retried with exponential backoff that honours the provider's Retry-After.",
      "Run-fatal errors (invalid key, exhausted daily quota, unknown model) pause the run instead of burning through every remaining job; fix the cause and press Resume.",
      "Every failed attempt is recorded with a standard error code for the failure-analysis view.",
    ],
  },
];

export function MethodologyPage() {
  return (
    <>
      <PageHeader eyebrow="Methodology" title="How FrontierLM scores models" description="The rules behind every number on this site." />
      <div className="grid gap-4 md:grid-cols-2">
        {SECTIONS.map((s) => (
          <Card key={s.title} className="p-6">
            <h2 className="text-base font-semibold text-stone-900">{s.title}</h2>
            <ul className="mt-3 list-disc space-y-2 pl-5 text-sm text-stone-600">
              {s.body.map((b) => <li key={b}>{b}</li>)}
            </ul>
          </Card>
        ))}
      </div>
    </>
  );
}
