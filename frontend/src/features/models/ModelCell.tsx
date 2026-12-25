import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { ModelLogo } from "@/components/ui/ModelLogo";

/** Logo tile + model name + "Provider · detail" line. */
export function ModelCell({
  slug,
  name,
  provider,
  detail,
  to,
}: {
  to?: string;
  slug: string;
  name: string;
  provider: string;
  detail?: ReactNode;
}) {
  return (
    <Link to={to ?? `/models/${slug}`} className="group flex items-center gap-3">
      <ModelLogo provider={provider} model={`${slug} ${name}`} />
      <div className="min-w-0">
        <div className="truncate text-[15px] font-medium text-stone-900 group-hover:text-brand-700">{name}</div>
        <div className="truncate text-xs text-stone-500">
          {provider}
          {detail && <> · {detail}</>}
        </div>
      </div>
    </Link>
  );
}
