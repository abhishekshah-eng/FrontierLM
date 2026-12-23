import clsx from "clsx";
import { Search } from "lucide-react";
import { useEffect, useRef } from "react";

/** Large search field with a "/" keyboard shortcut. */
export function SearchInput({
  value,
  onChange,
  placeholder,
  shortcut = true,
  size = "lg",
  className,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
  shortcut?: boolean;
  size?: "md" | "lg";
  className?: string;
}) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!shortcut) return;
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) {
        e.preventDefault();
        ref.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [shortcut]);

  return (
    <label
      className={clsx(
        "flex items-center gap-2.5 rounded-md border border-stone-300 bg-white px-3.5 focus-within:border-brand-500 focus-within:ring-2 focus-within:ring-brand-500/20",
        size === "lg" ? "h-12" : "h-10",
        className,
      )}
    >
      <Search className="h-4 w-4 shrink-0 text-stone-500" />
      <input
        ref={ref}
        className={clsx("min-w-0 flex-1 bg-transparent text-stone-900 outline-none placeholder:text-stone-500", size === "lg" ? "text-base" : "text-sm")}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      {shortcut && <span className="kbd">/</span>}
    </label>
  );
}
