import clsx from "clsx";
import { File, FileAudio, FileText, FileVideo, ImageOff } from "lucide-react";
import { useState } from "react";

const IMAGE = /\.(png|jpe?g|gif|webp|bmp|tiff?|avif|heic)$/i;
export const isImagePath = (p: string | null | undefined) => !!p && IMAGE.test(p);

const ICON: Record<string, typeof File> = { video: FileVideo, audio: FileAudio, document: FileText };

/** Square thumbnail for an asset; non-images and broken images fall back to a file-type icon. */
export function Thumb({
  src,
  kind,
  alt,
  size = 64,
  href,
  className,
}: {
  src: string | null;
  kind?: string | null;
  alt: string;
  size?: number;
  href?: string;
  className?: string;
}) {
  const [broken, setBroken] = useState(false);
  const Icon = broken ? ImageOff : (ICON[kind ?? ""] ?? File);
  const box = (
    <span
      className={clsx("flex shrink-0 items-center justify-center overflow-hidden rounded-md border border-line bg-[#f6f5f1]", className)}
      style={{ width: size, height: size }}
      title={alt}
    >
      {src && !broken ? (
        <img src={src} alt={alt} loading="lazy" decoding="async" className="h-full w-full object-cover" onError={() => setBroken(true)} />
      ) : (
        <Icon className="h-5 w-5 text-stone-400" />
      )}
    </span>
  );
  return href ? (
    <a href={href} target="_blank" rel="noreferrer" className="block transition-opacity hover:opacity-90">
      {box}
    </a>
  ) : (
    box
  );
}
