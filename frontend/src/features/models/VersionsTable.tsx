import clsx from "clsx";
import { ArrowRight, Plus } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import { ModelLogo } from "@/components/ui/ModelLogo";
import { ProviderLogo } from "@/components/ui/ProviderLogo";
import type { Deployment, Model, ProviderInfo } from "@/lib/api/types";
import { fmtContext, fmtUsd } from "@/lib/format";
import { blendedPrice, listingsOf, modeLabel } from "@/lib/models";

/**
 * This model on every provider that serves it (its SKUs), then the other versions in its family,
 * each on its providers. Picking one of this model's rows selects that provider for the page.
 */
export function VersionsTable({
  model,
  siblings,
  providers,
  selected,
  onSelect,
}: {
  model: Model;
  siblings: Model[];
  providers: ProviderInfo[];
  selected: string | null;
  onSelect: (deploymentId: string) => void;
}) {
  const navigate = useNavigate();
  const rows = listingsOf([model, ...siblings], providers);
  const skus = model.deployments.length;
  const subtitle = [
    `${skus} provider${skus === 1 ? "" : "s"} serve this model`,
    siblings.length
      ? `${siblings.length} other version${siblings.length === 1 ? "" : "s"} in ${model.family}`
      : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <Card className="mb-6">
      <CardHeader
        title="Providers, versions & SKUs"
        subtitle={subtitle}
        actions={
          <Link
            to="/models/new"
            className="link inline-flex items-center gap-1 text-sm"
          >
            <Plus className="h-3.5 w-3.5" /> Add provider
          </Link>
        }
      />
      <div className="overflow-x-auto">
        <table className="table-base">
          <thead>
            <tr>
              <th>Model</th>
              <th>Provider</th>
              <th>Model ID</th>
              <th>Context</th>
              <th>Blended $ / 1M</th>
              <th>Rate limit</th>
              <th>Credential</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map(({ key, model: r, deployment: d, provider: p }) => {
              const self = r.id === model.id;
              const active = self && !!d && d.id === selected;
              const open = () =>
                self
                  ? d && onSelect(d.id)
                  : navigate(
                      d ? `/models/${r.slug}?via=${d.id}` : `/models/${r.slug}`,
                    );
              const where = d ? deploymentWhere(d) : "";
              return (
                <tr
                  key={key}
                  onClick={open}
                  className={clsx(
                    "cursor-pointer",
                    active && "bg-brand-50/60 hover:bg-brand-50/60",
                  )}
                >
                  <td
                    className={clsx(
                      "border-l-2",
                      active ? "border-l-brand-600" : "border-l-transparent",
                    )}
                  >
                    <div className="flex items-center gap-2.5">
                      <ModelLogo
                        provider={r.provider}
                        model={`${r.slug} ${r.display_name}`}
                        size="sm"
                      />
                      <span className="text-sm font-medium text-stone-900">
                        {r.display_name}
                      </span>
                      {!self && <Badge tone="neutral">Other version</Badge>}
                    </div>
                  </td>
                  <td>
                    {p ? (
                      <div className="flex items-center gap-2">
                        <ProviderLogo provider={p.id} size="sm" />
                        <div>
                          <div className="text-sm text-stone-900">{p.name}</div>
                          {where && (
                            <div className="text-xs text-stone-500">
                              {where}
                            </div>
                          )}
                        </div>
                      </div>
                    ) : (
                      <span className="text-sm text-stone-400">
                        Not connected
                      </span>
                    )}
                  </td>
                  <td className="text-sm text-stone-700">
                    {d?.provider_model_id ?? "—"}
                  </td>
                  <td>
                    <div className="tabular-nums">
                      {fmtContext(r.context_window)}
                    </div>
                    <div className="text-xs text-stone-500">
                      {modeLabel(r.capabilities)}
                    </div>
                  </td>
                  <td className="tabular-nums">{fmtUsd(blendedPrice(r))}</td>
                  <td className="text-sm text-stone-700">
                    {d?.rate_limit_rpm ? `${d.rate_limit_rpm} RPM` : "—"}
                  </td>
                  <td className="text-sm">
                    {!d ? (
                      "—"
                    ) : !d.credential_ref ? (
                      <span className="text-stone-500">Not required</span>
                    ) : d.credential_configured ? (
                      <div>
                        <span className="text-stone-900">{d.credential_hint ?? "••••"}</span>{" "}
                        <span className="text-emerald-700">✓</span>
                        {!d.credential_ref.startsWith("cred:") && (
                          <div className="text-xs text-stone-500">from {d.credential_ref}</div>
                        )}
                      </div>
                    ) : (
                      <div>
                        <span className="text-amber-700">Key missing</span>
                        <div className="text-xs text-stone-500">set {d.credential_ref}</div>
                      </div>
                    )}
                  </td>
                  <td className="text-right">
                    {!self && (
                      <ArrowRight className="ml-auto h-4 w-4 text-stone-400" />
                    )}
                    {active && (
                      <span className="text-xs font-medium text-brand-700">
                        Selected
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/** Where a deployment runs: a cloud project and region, or a self-hosted server and its GPUs. */
function deploymentWhere(d: Deployment): string {
  const str = (v: unknown) => (typeof v === "string" && v ? v : null);
  const st = d.settings ?? {};
  if (d.pathway === "gpu") {
    let host: string | null = null;
    try {
      host = d.endpoint_url ? new URL(d.endpoint_url).host : null;
    } catch {
      host = null;
    }
    const count = typeof st.gpu_count === "number" ? st.gpu_count : null;
    const gpu = str(st.gpu) ? `${count && count > 1 ? `${count}× ` : ""}${st.gpu}` : null;
    return [host, gpu, str(st.quantization), str(st.engine)].filter(Boolean).join(" · ");
  }
  return [str(st.project_id), str(st.location)].filter(Boolean).join(" · ");
}
