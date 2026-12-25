import clsx from "clsx";
import { Plus } from "lucide-react";
import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import { ProviderLogo } from "@/components/ui/ProviderLogo";
import type { Deployment, Model, ProviderInfo } from "@/lib/api/types";
import { providerOf } from "@/lib/models";

/** Every provider this model is served through; the one you came from is highlighted. */
export function AvailableFrom({
  model,
  providers,
  selected,
  onSelect,
}: {
  model: Model;
  providers: ProviderInfo[];
  selected: string | null;
  onSelect: (deploymentId: string) => void;
}) {
  const n = model.deployments.length;
  return (
    <Card>
      <CardHeader
        title="Available from"
        subtitle={
          n
            ? `${n} provider${n === 1 ? "" : "s"} serve this model`
            : "Not connected to a provider yet"
        }
        actions={
          <Link
            to="/models/new"
            className="link inline-flex items-center gap-1 text-sm"
          >
            <Plus className="h-3.5 w-3.5" /> Add
          </Link>
        }
      />
      <ul className="divide-y divide-stone-100">
        {model.deployments.map((d) => (
          <ProviderItem
            key={d.id}
            d={d}
            providers={providers}
            active={d.id === selected}
            onSelect={() => onSelect(d.id)}
          />
        ))}
      </ul>
    </Card>
  );
}

function ProviderItem({
  d,
  providers,
  active,
  onSelect,
}: {
  d: Deployment;
  providers: ProviderInfo[];
  active: boolean;
  onSelect: () => void;
}) {
  const p = providerOf(d, providers);
  const s = d.settings as Record<string, unknown>;
  const where = [s.project_id, s.location]
    .filter((v): v is string => typeof v === "string" && !!v)
    .join(" · ");
  const keyHint =
    typeof s.key_hint === "string" ? s.key_hint : d.credential_ref;
  return (
    <li>
      <button
        type="button"
        onClick={onSelect}
        aria-pressed={active}
        className={clsx(
          "w-full border-l-2 px-5 py-3 text-left text-sm transition-colors",
          active
            ? "border-brand-600 bg-brand-50/50"
            : "border-transparent hover:bg-subtle",
        )}
      >
        <div className="flex items-center gap-2.5">
          <ProviderLogo provider={p.id} size="sm" />
          <span className="flex-1 font-medium text-stone-900">{p.name}</span>
          {!d.is_active && <Badge tone="neutral">inactive</Badge>}
          <Badge tone={d.pathway === "gpu" ? "violet" : "sky"}>
            {d.pathway.toUpperCase()}
          </Badge>
        </div>
        <dl className="mt-2 grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-xs text-stone-500">
          <dt>Model ID</dt>
          <dd className="truncate font-mono text-stone-700">
            {d.provider_model_id}
          </dd>
          {where && (
            <>
              <dt>Project</dt>
              <dd className="truncate font-mono text-stone-700">{where}</dd>
            </>
          )}
          {d.endpoint_url && (
            <>
              <dt>Endpoint</dt>
              <dd className="truncate font-mono text-stone-700">
                {d.endpoint_url}
              </dd>
            </>
          )}
          <dt>Rate limit</dt>
          <dd className="text-stone-700">
            {d.rate_limit_rpm ? `${d.rate_limit_rpm} RPM` : "none"}
          </dd>
          <dt>Credential</dt>
          <dd
            className={clsx(
              "truncate",
              d.credential_configured ? "text-emerald-700" : "text-amber-700",
            )}
          >
            {d.credential_ref
              ? `${keyHint} ${d.credential_configured ? "✓" : "· missing"}`
              : "not required"}
          </dd>
        </dl>
      </button>
    </li>
  );
}
