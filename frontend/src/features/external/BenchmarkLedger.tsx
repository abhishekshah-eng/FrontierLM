import clsx from "clsx";
import { ChevronDown, Info, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { Button, buttonClass } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { useDeleteExternalScore, useLedger } from "@/hooks/queries";
import type { Ledger, LedgerGroup, LedgerRow } from "@/lib/api/types";
import { fmtAgo, matchesQuery } from "@/lib/format";

import { AddScoreDrawer } from "./AddScoreDrawer";
import {
  OrgLogo,
  ScaleBar,
  UseInRanking,
  VersusBar,
  WhoRanIt,
  fmtGap,
  fmtValue,
} from "./parts";

const WHO_HELP =
  "Verified rows were run by the benchmark's maintainers or an independent evaluator. Lab-reported rows come from the developer's own announcements and are kept apart.";

export function BenchmarkLedger({ slug }: { slug: string }) {
  const ledger = useLedger(slug);
  const [q, setQ] = useState("");
  const [adding, setAdding] = useState(false);

  return (
    <Card className="mt-6">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-5 py-4">
        <div>
          <h2 className="text-base font-semibold tracking-tight text-stone-900">
            Benchmark ledger
          </h2>
          <p className="mt-0.5 text-xs text-stone-500">
            Results others have published for this model, with who ran each one
            and where it was published.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search benchmarks"
            className="h-8 w-48 rounded-md border border-stone-300 bg-white px-2.5 text-xs placeholder:text-stone-400 focus:border-brand-500 focus:outline-none"
          />
          <Button variant="secondary" size="sm" onClick={() => setAdding(true)}>
            <Plus className="h-3.5 w-3.5" /> Lab-reported score
          </Button>
          <Link to="/sources" className={buttonClass("ghost", "sm")}>
            Sources →
          </Link>
        </div>
      </div>

      {ledger.isLoading ? (
        <Spinner />
      ) : ledger.error ? (
        <ErrorState error={ledger.error} />
      ) : (
        <LedgerBody ledger={ledger.data!} q={q} />
      )}
      <AddScoreDrawer
        open={adding}
        onClose={() => setAdding(false)}
        modelSlug={slug}
        labName={ledger.data?.lab?.name}
      />
    </Card>
  );
}

function LedgerBody({ ledger, q }: { ledger: Ledger; q: string }) {
  const filter = (rows: LedgerRow[]) =>
    rows.filter((r) =>
      matchesQuery(
        q,
        r.benchmark.name,
        r.setting,
        r.runner,
        r.source.name,
        r.source_label,
      ),
    );
  const groups = ledger.groups
    .map((g) => ({ ...g, rows: filter(g.rows) }))
    .filter((g) => g.rows.length);
  const labRows = filter(ledger.lab_reported);

  if (!ledger.results) {
    return (
      <EmptyState
        title="No published results linked to this model yet"
        description={
          ledger.pending_suggestions
            ? `${ledger.pending_suggestions} names in the sources look like this model. Confirm them to bring their results in.`
            : "Results appear here once a source publishes them under a name that matches this model."
        }
        action={
          <Link className="link" to="/sources?tab=matching&state=suggested">
            Review model matches →
          </Link>
        }
      />
    );
  }

  return (
    <>
      <SourceStrip ledger={ledger} />
      {!groups.length && !labRows.length && (
        <EmptyState title="No benchmarks match your search" />
      )}
      {groups.map((g, i) => (
        <CategorySection key={g.key} group={g} defaultOpen={i === 0 || !!q} />
      ))}
      {!!labRows.length && (
        <LabReported
          rows={labRows}
          lab={ledger.lab?.name ?? ledger.model.provider}
          defaultOpen={!groups.length || !!q}
        />
      )}
    </>
  );
}

function SourceStrip({ ledger }: { ledger: Ledger }) {
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-line bg-subtle px-5 py-2.5 text-xs text-stone-600">
      <span>
        <strong className="font-semibold text-stone-900">
          {ledger.results}
        </strong>{" "}
        results ·{" "}
        <strong className="font-semibold text-stone-900">
          {ledger.benchmarks}
        </strong>{" "}
        benchmarks
      </span>
      {ledger.sources.map((s) => (
        <a
          key={s.slug}
          href={s.homepage ?? undefined}
          target="_blank"
          rel="noreferrer noopener"
          title={[s.citation, s.license && `Licence: ${s.license}`]
            .filter(Boolean)
            .join("\n")}
          className="inline-flex items-center gap-1.5 hover:text-stone-900"
        >
          <OrgLogo src={s.logo} name={s.name} size={14} />
          {s.name}
          {s.license && <span className="text-stone-400">({s.license})</span>}
        </a>
      ))}
      <span className="ml-auto text-stone-400">
        Synced {fmtAgo(ledger.last_synced_at)}
      </span>
    </div>
  );
}

function SectionHeader({
  label,
  count,
  open,
  onToggle,
  hint,
}: {
  label: string;
  count: number;
  open: boolean;
  onToggle: () => void;
  hint?: string;
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={open}
      title={hint || undefined}
      className="flex w-full items-center justify-between border-b border-line px-5 py-3.5 text-left hover:bg-subtle"
    >
      <span className="text-sm font-semibold text-stone-900">
        {label}{" "}
        <span className="ml-1.5 font-normal text-stone-500">
          {count} {count === 1 ? "row" : "rows"}
        </span>
      </span>
      <ChevronDown
        className={clsx(
          "h-4 w-4 text-stone-500 transition-transform",
          open && "rotate-180",
        )}
      />
    </button>
  );
}

function BenchmarkCell({ row }: { row: LedgerRow }) {
  const name = row.benchmark.url ? (
    <a
      href={row.benchmark.url}
      target="_blank"
      rel="noreferrer noopener"
      className="hover:text-brand-700"
    >
      {row.benchmark.name}
    </a>
  ) : (
    row.benchmark.name
  );
  return (
    <td
      className="whitespace-normal align-top"
      title={`Listed by ${row.source.name} as “${row.external_name}”`}
    >
      <div className="font-medium text-stone-900">{name}</div>
      {row.setting && (
        <div className="text-xs text-stone-500">{row.setting}</div>
      )}
      {row.notes && (
        <div className="mt-0.5 max-w-sm text-xs text-stone-500">
          {row.notes}
        </div>
      )}
    </td>
  );
}

function WhoHeader() {
  return (
    <th>
      <span className="inline-flex items-center gap-1" title={WHO_HELP}>
        Who ran it <Info className="h-3 w-3" />
      </span>
    </th>
  );
}

function CategorySection({
  group,
  defaultOpen,
}: {
  group: LedgerGroup;
  defaultOpen: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section>
      <SectionHeader
        label={group.label}
        count={group.rows.length}
        open={open}
        onToggle={() => setOpen((o) => !o)}
        hint={group.description}
      />
      {open && (
        <div className="overflow-x-auto border-b border-line">
          <table className="table-base">
            <thead>
              <tr>
                <th>Benchmark</th>
                <th className="text-right">Score</th>
                <th>Versus best verified row</th>
                <th className="text-right">Gap</th>
                <WhoHeader />
                <th>Use in ranking</th>
              </tr>
            </thead>
            <tbody>
              {group.rows.map((r) => (
                <tr key={r.id}>
                  <BenchmarkCell row={r} />
                  <td className="text-right align-top text-base font-semibold tabular-nums text-stone-900">
                    {fmtValue(r.value, r.benchmark.unit)}
                    {r.stderr !== null && (
                      <div className="text-xs font-normal text-stone-500">
                        ± {r.stderr.toFixed(1)}
                      </div>
                    )}
                  </td>
                  <td className="align-top">
                    <VersusBar row={r} />
                  </td>
                  <td className="text-right align-top text-sm tabular-nums text-stone-600">
                    {fmtGap(r)}
                  </td>
                  <td className="whitespace-normal align-top">
                    <WhoRanIt row={r} />
                  </td>
                  <td className="align-top">
                    <UseInRanking row={r} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function LabReported({
  rows,
  lab,
  defaultOpen,
}: {
  rows: LedgerRow[];
  lab: string;
  defaultOpen: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const remove = useDeleteExternalScore();
  return (
    <section>
      <SectionHeader
        label={`Reported by ${lab}`}
        count={rows.length}
        open={open}
        onToggle={() => setOpen((o) => !o)}
        hint="The developer's own numbers. Shown for reference; they never count towards rankings."
      />
      {open && (
        <div className="overflow-x-auto">
          <table className="table-base">
            <thead>
              <tr>
                <th>Benchmark</th>
                <th className="text-right">Score</th>
                <th>On a 0–100 scale</th>
                <WhoHeader />
                <th>Use in ranking</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <BenchmarkCell row={r} />
                  <td className="text-right align-top text-base font-semibold tabular-nums text-stone-900">
                    {fmtValue(r.value, r.benchmark.unit)}
                  </td>
                  <td className="align-top">
                    <ScaleBar value={r.value} unit={r.benchmark.unit} />
                  </td>
                  <td className="whitespace-normal align-top">
                    <WhoRanIt row={r} />
                  </td>
                  <td className="align-top">
                    <UseInRanking row={r} />
                  </td>
                  <td className="align-top">
                    {r.editable && (
                      <button
                        type="button"
                        title="Delete this entry"
                        disabled={remove.isPending}
                        onClick={() =>
                          confirm(
                            `Delete ${r.benchmark.name} (${fmtValue(r.value, r.benchmark.unit)})?`,
                          ) && remove.mutate(r.id)
                        }
                        className="rounded p-1 text-stone-400 hover:bg-stone-100 hover:text-rose-700"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
