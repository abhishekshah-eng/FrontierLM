import { ArrowRight, ChevronDown } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { Dialog } from "@/components/ui/Dialog";
import { useProviders } from "@/hooks/queries";
import type { Deployment, Model } from "@/lib/api/types";
import { fmtUsd } from "@/lib/format";
import { blendedPrice, modeLabel } from "@/lib/models";

/**
 * "Model family" column. Two kinds of links, both read from the data:
 *  - SKUs: the ways this same model is sold and reached (one per connection, e.g. Gemini API and Vertex AI);
 *  - related: other models that share this model's family.
 */
export function FamilyCell({
  model,
  siblings,
}: {
  model: Model;
  siblings: Model[];
}) {
  const [open, setOpen] = useState(false);
  const skus = model.deployments.length > 1 ? model.deployments : [];
  const label =
    siblings.length && skus.length
      ? `${siblings.length + skus.length} related`
      : siblings.length
        ? `${siblings.length} other version${siblings.length === 1 ? "" : "s"}`
        : skus.length
          ? `${skus.length} SKUs`
          : null;

  if (!label)
    return model.family ? (
      <div className="text-sm text-stone-900">{model.family}</div>
    ) : (
      <span className="text-sm text-stone-400">—</span>
    );

  return (
    <div onClick={(e) => e.stopPropagation()}>
      <button
        type="button"
        className="inline-flex items-center gap-1 text-sm font-medium text-brand-700 hover:underline"
        onClick={() => setOpen(true)}
      >
        {label}
        <ChevronDown className="h-3.5 w-3.5" />
      </button>
      {model.family && (
        <div className="text-xs text-stone-500">{model.family}</div>
      )}
      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        title={`${model.display_name} · Versions & SKUs`}
      >
        <p className="pb-4 text-sm text-stone-600">
          Family links for{" "}
          <span className="font-semibold text-stone-900">
            {model.display_name}
          </span>
        </p>
        <ul className="divide-y divide-line border-t border-line">
          {skus.map((d) => (
            <SkuRow key={d.id} model={model} deployment={d} />
          ))}
          {siblings.map((s) => (
            <LinkRow
              key={s.id}
              to={`/models/${s.slug}`}
              title={s.display_name}
              detail={[
                s.family ? "Same family" : null,
                modeLabel(s.capabilities),
                blendedPrice(s) != null
                  ? `${fmtUsd(blendedPrice(s))} / 1M`
                  : null,
              ]}
              action="View"
            />
          ))}
        </ul>
      </Dialog>
    </div>
  );
}

function SkuRow({
  model,
  deployment: d,
}: {
  model: Model;
  deployment: Deployment;
}) {
  const providers = useProviders();
  const via = String(d.settings.integration ?? d.adapter);
  const name = providers.data?.find((p) => p.id === via)?.name ?? via;
  const location =
    typeof d.settings.location === "string" ? d.settings.location : null;
  return (
    <LinkRow
      to={`/models/${model.slug}`}
      title={`${model.display_name} · ${name}`}
      detail={[
        "SKU",
        d.provider_model_id,
        location,
        d.is_active ? null : "inactive",
      ]}
      action="Open"
    />
  );
}

function LinkRow({
  to,
  title,
  detail,
  action,
}: {
  to: string;
  title: string;
  detail: (string | null)[];
  action: string;
}) {
  return (
    <li className="flex items-center justify-between gap-4 py-4">
      <div className="min-w-0">
        <div className="truncate text-[15px] font-medium text-stone-900">
          {title}
        </div>
        <div className="mt-1 truncate text-sm text-stone-500">
          {detail.filter(Boolean).join(" · ")}
        </div>
      </div>
      <Link
        to={to}
        className="inline-flex shrink-0 items-center gap-1.5 text-sm font-medium text-brand-700 hover:underline"
      >
        {action} <ArrowRight className="h-4 w-4" />
      </Link>
    </li>
  );
}
