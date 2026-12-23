import clsx from "clsx";
import { FileAudio, FileText, FileVideo } from "lucide-react";

import { Badge } from "@/components/ui/Badge";
import { assetUrl } from "@/lib/api/endpoints";
import type { SampleAsset } from "@/lib/api/types";

const LETTERS = "ABCDEFGHIJ";

function str(v: unknown): string {
  if (v === null || v === undefined) return "";
  return typeof v === "string" ? v : JSON.stringify(v);
}

export function AssetThumb({ asset }: { asset: SampleAsset }) {
  const src = asset.asset_id ? assetUrl(asset.asset_id) : asset.url;
  if (!src) return <Badge>{asset.kind}</Badge>;
  if (asset.kind === "image")
    return (
      <a href={src} target="_blank" rel="noreferrer" className="block">
        <img src={src} alt={asset.name ?? "image"} loading="lazy" className="h-24 w-24 rounded-md border border-line bg-stone-50 object-contain" />
      </a>
    );
  if (asset.kind === "audio") return <audio src={src} controls preload="none" className="h-9 w-64" />;
  const Icon = asset.kind === "video" ? FileVideo : asset.kind === "audio" ? FileAudio : FileText;
  return (
    <a href={src} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-xs font-medium text-brand-700 hover:underline">
      <Icon className="h-4 w-4" /> {asset.name ?? asset.kind}
    </a>
  );
}

/** Renders a canonical sample: question/text/prompt, options (answer highlighted), reference, assets. */
export function SampleBody({
  input,
  reference,
  assets,
  compact,
}: {
  input: Record<string, unknown>;
  reference: Record<string, unknown>;
  assets?: SampleAsset[];
  compact?: boolean;
}) {
  const choices = Array.isArray(input.choices) ? (input.choices as unknown[]) : null;
  const main = str(input.question ?? input.text ?? input.prompt);
  const answer = str(reference.answer ?? reference.label);
  const rest = Object.entries(input).filter(([k]) => !["question", "text", "prompt", "choices"].includes(k));
  return (
    <div className="space-y-2">
      {main && <p className={clsx("whitespace-pre-wrap text-stone-900", compact && "line-clamp-3")}>{main}</p>}
      {rest.length > 0 && !compact && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
          {rest.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="font-mono text-stone-500">{k}</dt>
              <dd className="truncate text-stone-700" title={str(v)}>{str(v)}</dd>
            </div>
          ))}
        </dl>
      )}
      {choices && (
        <ol className="grid gap-1 sm:grid-cols-2">
          {choices.map((c, i) => (
            <li
              key={i}
              className={clsx(
                "rounded-md border px-2 py-1 text-sm",
                LETTERS[i] === answer ? "border-emerald-200 bg-emerald-50 font-medium text-emerald-800" : "border-line bg-stone-50",
              )}
            >
              {LETTERS[i]}. {str(c)}
            </li>
          ))}
        </ol>
      )}
      {!choices && answer && (
        <p className="text-sm">
          <span className="text-stone-500">Reference · </span>
          <span className="font-medium text-emerald-800">{answer}</span>
        </p>
      )}
      {assets && assets.length > 0 && (
        <div className="flex flex-wrap gap-2 pt-1">
          {assets.map((a, i) => (
            <AssetThumb key={a.asset_id ?? a.url ?? i} asset={a} />
          ))}
        </div>
      )}
    </div>
  );
}
