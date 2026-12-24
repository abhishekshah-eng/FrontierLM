import clsx from "clsx";
import { File, FileArchive, FileAudio, FileImage, FileJson, FileSpreadsheet, FileText, FileVideo, Folder } from "lucide-react";

/** File-type icon used wherever an asset is listed. Files are never rendered inline; the icon links to the file. */
const BY_EXT: [RegExp, typeof File, string][] = [
  [/\.(png|jpe?g|gif|webp|bmp|tiff?|avif|heic|svg)$/i, FileImage, "text-sky-600"],
  [/\.(mp4|mov|webm|mkv|avi)$/i, FileVideo, "text-violet-600"],
  [/\.(mp3|wav|flac|ogg|m4a)$/i, FileAudio, "text-amber-600"],
  [/\.(jsonl|ndjson|json)(\.gz)?$/i, FileJson, "text-emerald-700"],
  [/\.(csv|tsv|xlsx?|parquet)$/i, FileSpreadsheet, "text-emerald-700"],
  [/\.(zip|tar|gz|tgz|7z)$/i, FileArchive, "text-stone-500"],
  [/\.(txt|md|pdf|docx?|html?)$/i, FileText, "text-stone-600"],
];
const BY_KIND: Record<string, [typeof File, string]> = {
  image: [FileImage, "text-sky-600"],
  video: [FileVideo, "text-violet-600"],
  audio: [FileAudio, "text-amber-600"],
  document: [FileText, "text-stone-600"],
};

export function fileIcon(name: string | null | undefined, kind?: string | null): [typeof File, string] {
  if (kind && BY_KIND[kind]) return BY_KIND[kind];
  const hit = BY_EXT.find(([re]) => re.test(name ?? ""));
  return hit ? [hit[1], hit[2]] : [File, "text-stone-400"];
}

export function FileIcon({
  name,
  kind,
  folder,
  href,
  size = "sm",
  className,
}: {
  name?: string | null;
  kind?: string | null;
  folder?: boolean;
  href?: string;
  size?: "sm" | "lg";
  className?: string;
}) {
  const [Icon, tone] = folder ? [Folder, "text-brand-600"] : fileIcon(name, kind);
  const icon = <Icon className={clsx(size === "lg" ? "h-9 w-9" : "h-4 w-4", "shrink-0", tone, className)} aria-hidden />;
  return href ? (
    <a href={href} target="_blank" rel="noreferrer" title={`Open ${name ?? "file"}`} className="inline-flex hover:opacity-75">
      {icon}
    </a>
  ) : (
    icon
  );
}
