import clsx from "clsx";
import { GitBranch, Globe, Upload } from "lucide-react";
import { type SimpleIcon, siGithub, siKaggle } from "simple-icons";

import { HuggingFaceMark } from "@/components/ui/HuggingFaceMark";

export type SourceKind = "huggingface" | "github" | "kaggle" | "url" | "upload" | "dataset_version";

export const SOURCE_LABEL: Record<SourceKind, string> = {
  huggingface: "Hugging Face",
  github: "GitHub",
  kaggle: "Kaggle",
  url: "Web URL",
  upload: "Upload",
  dataset_version: "Derived sample",
};

/** Where a dataset came from: a source dict ({type, repo|url}) → a logo kind. */
export function sourceKind(source: Record<string, unknown> | undefined | null): SourceKind {
  const type = String(source?.type ?? "upload");
  if (type === "huggingface") return "huggingface";
  if (type === "dataset_version") return "dataset_version";
  if (type === "url") {
    const host = (() => {
      try {
        return new URL(String(source?.url)).hostname;
      } catch {
        return "";
      }
    })();
    if (host.endsWith("huggingface.co") || host.endsWith("hf.co")) return "huggingface";
    if (host.endsWith("github.com") || host.endsWith("githubusercontent.com")) return "github";
    if (host.endsWith("kaggle.com")) return "kaggle";
    return "url";
  }
  return "upload";
}

/** Short human detail: "openai/gsm8k", "example.com", "Uploaded file", "from MMLU v1". */
export function sourceDetail(source: Record<string, unknown> | undefined | null): string {
  const type = String(source?.type ?? "upload");
  if (type === "huggingface") return String(source?.repo ?? "");
  if (type === "url") {
    try {
      const u = new URL(String(source?.url));
      const hf = u.pathname.match(/^\/datasets\/([^/]+\/[^/]+)/);
      return hf ? hf[1] : u.hostname;
    } catch {
      return "URL";
    }
  }
  if (type === "dataset_version") return `from ${source?.dataset_slug} v${source?.version}`;
  return "Uploaded files";
}

const BRAND: Partial<Record<SourceKind, SimpleIcon>> = { github: siGithub, kaggle: siKaggle };

export function SourceLogo({ kind, size = "md" }: { kind: SourceKind; size?: "sm" | "md" }) {
  const icon = BRAND[kind];
  const box = clsx(
    "inline-flex shrink-0 items-center justify-center rounded-md border border-line bg-tile",
    size === "md" ? "h-9 w-9" : "h-6 w-6",
  );
  const px = size === "md" ? 18 : 13;
  if (kind === "huggingface")
    return (
      <span className={box} title={SOURCE_LABEL[kind]}>
        <HuggingFaceMark size={px + 2} />
      </span>
    );
  if (icon)
    return (
      <span className={box} title={SOURCE_LABEL[kind]}>
        <svg role="img" viewBox="0 0 24 24" width={px} height={px} fill={`#${icon.hex}`} aria-label={icon.title}>
          <path d={icon.path} />
        </svg>
      </span>
    );
  const Icon = kind === "dataset_version" ? GitBranch : kind === "url" ? Globe : Upload;
  return (
    <span className={clsx(box, "text-stone-600")} title={SOURCE_LABEL[kind]}>
      <Icon className={size === "md" ? "h-4 w-4" : "h-3 w-3"} />
    </span>
  );
}
