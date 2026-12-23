import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Drawer } from "@/components/ui/Drawer";
import { ErrorState, Spinner } from "@/components/ui/States";
import { useInferenceConfig } from "@/hooks/queries";
import { fmtDateTime } from "@/lib/format";

import { ConfigSummary } from "./ConfigSummary";

export function ConfigDetailDrawer({
  configKey,
  onClose,
  onEdit,
}: {
  configKey: string | null;
  onClose: () => void;
  onEdit: (yaml: string) => void;
}) {
  const { data, isLoading, error } = useInferenceConfig(configKey);
  const [version, setVersion] = useState<number | null>(null);
  useEffect(() => setVersion(null), [configKey]);

  const shown = data ? (data.versions.find((v) => v.version === version) ?? data.latest) : undefined;

  return (
    <Drawer open={!!configKey} onClose={onClose} title={<span className="font-mono text-sm">{configKey}</span>}>
      {isLoading ? (
        <Spinner />
      ) : error ? (
        <ErrorState error={error} />
      ) : shown ? (
        <div className="space-y-5 text-sm">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-semibold text-stone-900">{shown.name}</h3>
              <Badge tone="brand">v{shown.version}</Badge>
              {shown.version === data!.latest.version && <Badge tone="green">latest</Badge>}
              <Badge tone="neutral">{shown.model?.display_name}</Badge>
            </div>
            {shown.description && <p className="mt-1 text-stone-600">{shown.description}</p>}
            <div className="mt-2">
              <ConfigSummary params={shown.params} options={shown.provider_options} />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="flex items-center gap-2 text-xs text-stone-600">
              Version
              <select
                className="rounded-md border border-stone-300 px-2 py-1 text-xs"
                value={shown.version}
                onChange={(e) => setVersion(Number(e.target.value))}
              >
                {data!.versions.map((v) => (
                  <option key={v.id} value={v.version}>
                    v{v.version} · {fmtDateTime(v.created_at)} · {v.source}
                  </option>
                ))}
              </select>
            </label>
            <Button size="sm" variant="secondary" onClick={() => onEdit(data!.latest.yaml_source)}>
              New version…
            </Button>
          </div>

          <section>
            <h4 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-stone-500">YAML</h4>
            <pre className="code-block">{shown.yaml_source || "# (no source)"}</pre>
          </section>

          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-stone-500">
            <dt>Source</dt>
            <dd className="font-mono text-stone-700">{shown.source}</dd>
            <dt>Checksum</dt>
            <dd className="truncate font-mono text-stone-700" title={shown.checksum}>{shown.checksum.slice(0, 16)}…</dd>
            <dt>Created</dt>
            <dd className="text-stone-700">{fmtDateTime(shown.created_at)}</dd>
          </dl>
        </div>
      ) : null}
    </Drawer>
  );
}
