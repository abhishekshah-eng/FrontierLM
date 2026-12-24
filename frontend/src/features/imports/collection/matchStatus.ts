import type { Tone } from "@/components/ui/Badge";
import type { MatchStatus } from "@/lib/api/types";

/** How a reference in a record was matched to a file in the archive (backend collection/resolver.py). */
export const MATCH: Record<MatchStatus, { label: string; tone: Tone; hint: string; ok: boolean }> = {
  manual_match: { label: "Pinned", tone: "violet", hint: "You chose the file for this reference.", ok: true },
  exact_match: { label: "Exact", tone: "green", hint: "The path exists exactly as written.", ok: true },
  normalized_match: { label: "Normalized", tone: "green", hint: "Matched after fixing slashes, ./ or URL encoding.", ok: true },
  prefix_match: { label: "Prefix", tone: "sky", hint: "An absolute path was mapped to the archive by a folder rule.", ok: true },
  suffix_match: { label: "Suffix", tone: "sky", hint: "Exactly one file ends with the same folders and name.", ok: true },
  filename_match: { label: "File name", tone: "amber", hint: "Matched by file name only (opt-in).", ok: true },
  external_url: { label: "URL", tone: "neutral", hint: "Kept as a remote URL.", ok: true },
  inline: { label: "Inline", tone: "neutral", hint: "Embedded data (data: URI).", ok: true },
  ambiguous: { label: "Ambiguous", tone: "amber", hint: "Several files fit — pin the right one.", ok: false },
  not_found: { label: "Not found", tone: "red", hint: "No file in this dataset matches the path.", ok: false },
};
export const STATUS_ORDER = Object.keys(MATCH) as MatchStatus[];
export const isProblem = (s: MatchStatus) => !MATCH[s]?.ok;
export const countProblems = (by: Partial<Record<MatchStatus, number>>) =>
  Object.entries(by).reduce((n, [k, v]) => n + (isProblem(k as MatchStatus) ? (v ?? 0) : 0), 0);
