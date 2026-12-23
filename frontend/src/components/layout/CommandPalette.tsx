import clsx from "clsx";
import { Boxes, FileCode2, FlaskConical, LayoutList, Search, Trophy } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { useBenchmarks, useInferenceConfigs, useModels } from "@/hooks/queries";

import { MORE_NAV, NAV } from "./nav";

type Item = { label: string; sub: string; to: string; icon: typeof Search };

/** Ctrl/⌘ K search across pages, models, benchmarks and inference configs. */
export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const models = useModels();
  const benchmarks = useBenchmarks();
  const configs = useInferenceConfigs();

  useEffect(() => {
    if (open) {
      setQ("");
      setActive(0);
      setTimeout(() => input.current?.focus(), 0);
    }
  }, [open]);

  const items = useMemo<Item[]>(() => {
    const all: Item[] = [
      ...[...NAV, ...MORE_NAV].map((n) => ({ label: n.label, sub: "Page", to: n.to, icon: LayoutList })),
      { label: "Run benchmark", sub: "Action", to: "/experiments/new", icon: FlaskConical },
      ...(models.data ?? []).map((m) => ({ label: m.display_name, sub: `Model · ${m.provider}`, to: `/models/${m.slug}`, icon: Boxes })),
      ...(benchmarks.data ?? []).map((b) => ({ label: b.name, sub: "Benchmark", to: `/benchmarks/${b.slug}`, icon: Trophy })),
      ...(configs.data ?? []).map((c) => ({
        label: c.config_key,
        sub: `Config · ${c.name}`,
        to: `/configs?model=${c.model?.slug ?? ""}`,
        icon: FileCode2,
      })),
    ];
    const needle = q.trim().toLowerCase();
    return (needle ? all.filter((i) => `${i.label} ${i.sub}`.toLowerCase().includes(needle)) : all).slice(0, 12);
  }, [q, models.data, benchmarks.data, configs.data]);

  if (!open) return null;
  const go = (item: Item | undefined) => {
    if (!item) return;
    navigate(item.to);
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-stone-900/30 px-4 pt-[12vh]" onClick={onClose}>
      <div className="w-full max-w-xl overflow-hidden rounded-lg border border-line bg-white shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-2.5 border-b border-line px-4">
          <Search className="h-4 w-4 text-stone-500" />
          <input
            ref={input}
            className="h-12 flex-1 bg-transparent text-base outline-none placeholder:text-stone-400"
            placeholder="Search models, benchmarks, configs, pages…"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setActive(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") (e.preventDefault(), setActive((a) => Math.min(a + 1, items.length - 1)));
              if (e.key === "ArrowUp") (e.preventDefault(), setActive((a) => Math.max(a - 1, 0)));
              if (e.key === "Enter") go(items[active]);
              if (e.key === "Escape") onClose();
            }}
          />
          <span className="kbd">Esc</span>
        </div>
        <ul className="max-h-96 overflow-y-auto py-1.5">
          {items.map((item, i) => (
            <li key={`${item.to}-${item.label}`}>
              <button
                className={clsx("flex w-full items-center gap-3 px-4 py-2 text-left text-sm", i === active ? "bg-stone-100" : "hover:bg-stone-50")}
                onMouseEnter={() => setActive(i)}
                onClick={() => go(item)}
              >
                <item.icon className="h-4 w-4 text-stone-500" />
                <span className="flex-1 truncate font-medium text-stone-900">{item.label}</span>
                <span className="text-xs text-stone-500">{item.sub}</span>
              </button>
            </li>
          ))}
          {!items.length && <li className="px-4 py-6 text-center text-sm text-stone-500">No results</li>}
        </ul>
      </div>
    </div>
  );
}
