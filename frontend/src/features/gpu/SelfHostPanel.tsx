import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { Check, Lock, Plus, Server } from "lucide-react";
import { useCallback, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { Card, CardHeader } from "@/components/ui/Card";
import { ErrorState, Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { gpuApi } from "@/lib/api/endpoints";
import type { GpuMachine } from "@/lib/api/types";

import { acceleratorSummary, bytes, vllmSummary } from "./format";
import { modelName, ModelPicker, useMachineModels } from "./ModelsSection";
import { VllmPicker } from "./VllmSection";

const USABLE = ["ready", "warning"];

function Step({
  n,
  title,
  subtitle,
  done,
  locked,
  children,
}: {
  n: number;
  title: string;
  subtitle?: ReactNode;
  done?: boolean;
  locked?: boolean;
  children?: ReactNode;
}) {
  return (
    <Card className={clsx("overflow-x-auto", locked && "bg-stone-50/60")}>
      <CardHeader
        title={
          <span
            className={clsx(
              "flex items-center gap-2.5",
              locked && "text-stone-400",
            )}
          >
            <span
              className={clsx(
                "flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
                done
                  ? "bg-brand-600 text-white"
                  : locked
                    ? "bg-stone-200 text-stone-500"
                    : "bg-stone-900 text-white",
              )}
            >
              {done ? (
                <Check className="h-3.5 w-3.5" />
              ) : locked ? (
                <Lock className="h-3 w-3" />
              ) : (
                n
              )}
            </span>
            {title}
          </span>
        }
        subtitle={subtitle}
      />
      {!locked && children}
    </Card>
  );
}

function why(m: GpuMachine): string | null {
  if (USABLE.includes(m.status)) return null;
  if (m.status === "checking" || m.status === "new") return "Being checked";
  if (m.status === "unreachable")
    return "Can't connect: open the machine to fix it";
  return "Failed its check: open the machine to see why";
}

function MachineChoice({
  machine: m,
  selected,
  onSelect,
}: {
  machine: GpuMachine;
  selected: boolean;
  onSelect: () => void;
}) {
  const blocked = why(m);
  return (
    <div
      role="radio"
      aria-checked={selected}
      aria-disabled={!!blocked}
      tabIndex={blocked ? -1 : 0}
      onClick={() => !blocked && onSelect()}
      onKeyDown={(e) =>
        !blocked && (e.key === "Enter" || e.key === " ") && onSelect()
      }
      className={clsx(
        "rounded-lg border p-4 text-left text-sm transition-colors",
        blocked
          ? "cursor-not-allowed border-line bg-stone-50"
          : "cursor-pointer hover:border-stone-400",
        selected ? "border-brand-600 ring-1 ring-brand-600" : "border-line",
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="truncate font-medium text-stone-900">{m.name}</div>
          <div className="truncate font-mono text-xs text-stone-500">
            {m.username}@{m.host}
            {m.port !== 22 ? `:${m.port}` : ""}
          </div>
        </div>
        <StatusBadge status={m.status} />
      </div>
      <dl className="mt-3 grid grid-cols-[5rem_1fr] gap-y-1 text-xs">
        <dt className="text-stone-500">Accelerators</dt>
        <dd className="truncate text-stone-800">{acceleratorSummary(m)}</dd>
        <dt className="text-stone-500">Memory</dt>
        <dd className="text-stone-800">
          {bytes(m.facts.accelerator_memory_total)}
        </dd>
        <dt className="text-stone-500">vLLM</dt>
        <dd className="text-stone-800">{vllmSummary(m)}</dd>
        <dt className="text-stone-500">Disk free</dt>
        <dd className="text-stone-800">{bytes(m.facts.disk_free)}</dd>
      </dl>
      <div className="mt-3 flex items-center justify-between text-xs">
        <span className={clsx(blocked ? "text-amber-700" : "text-transparent")}>
          {blocked ?? "."}
        </span>
        <Link
          to={`/gpu/${m.id}`}
          onClick={(e) => e.stopPropagation()}
          className="text-brand-700 hover:underline"
        >
          Open machine
        </Link>
      </div>
    </div>
  );
}

/** Models page tab: machine → vLLM → model → fit check → launch. Choices live in the URL. */
export function SelfHostPanel() {
  const [params, setParams] = useSearchParams();
  const machineId = params.get("machine");
  const vllmKey = params.get("vllm");
  const modelId = params.get("model");

  const set = useCallback(
    (changes: Record<string, string | null>) =>
      setParams(
        (p) => {
          const next = new URLSearchParams(p);
          Object.entries(changes).forEach(([k, v]) =>
            v ? next.set(k, v) : next.delete(k),
          );
          return next;
        },
        { replace: true },
      ),
    [setParams],
  );
  const pickVllm = useCallback((k: string | null) => set({ vllm: k }), [set]);
  const pickModel = useCallback(
    (id: string | null) => set({ model: id }),
    [set],
  );

  const machines = useQuery({
    queryKey: ["gpu", "machines"],
    queryFn: gpuApi.machines,
    refetchInterval: (q) =>
      q.state.data?.some((m) => m.status === "checking") ? 3000 : false,
  });
  const list = machines.data ?? [];
  const machine =
    list.find((m) => m.id === machineId && USABLE.includes(m.status)) ?? null;

  if (machines.isLoading) return <Spinner />;
  if (machines.error) return <ErrorState error={machines.error} />;

  return (
    <div className="space-y-5">
      <Step
        n={1}
        title="Choose a GPU machine"
        subtitle="Machines you've connected and checked. vLLM and the model go onto the one you pick."
        done={!!machine}
      >
        <div className="grid gap-3 p-5 sm:grid-cols-2 xl:grid-cols-3">
          {list.map((m) => (
            <MachineChoice
              key={m.id}
              machine={m}
              selected={m.id === machine?.id}
              onSelect={() =>
                m.id !== machine?.id &&
                set({ machine: m.id, vllm: null, model: null })
              }
            />
          ))}
          <Link
            to="/gpu/new"
            className="flex min-h-[10rem] flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-stone-300 p-4 text-sm text-stone-600 hover:border-stone-400 hover:text-stone-900"
          >
            {list.length ? (
              <Plus className="h-5 w-5" />
            ) : (
              <Server className="h-5 w-5" />
            )}
            <span className="font-medium">
              {list.length
                ? "Add another machine"
                : "Connect your first GPU machine"}
            </span>
            <span className="text-center text-xs text-stone-500">
              Over SSH. FrontierLM checks its GPUs, drivers and disk.
            </span>
          </Link>
        </div>
      </Step>

      <Step
        n={2}
        title="vLLM"
        subtitle={
          machine
            ? `Pick the vLLM to serve with on ${machine.name}, or install one.`
            : "Choose a machine first."
        }
        done={!!machine && !!vllmKey}
        locked={!machine}
      >
        {machine && (
          <VllmPicker
            machine={machine}
            selected={vllmKey}
            onSelect={pickVllm}
          />
        )}
      </Step>

      <Step
        n={3}
        title="Model"
        subtitle={
          machine
            ? "Download from Hugging Face straight onto the machine, or use a model that's already there."
            : "Choose a machine first."
        }
        done={!!machine && !!modelId}
        locked={!machine}
      >
        {machine && (
          <ModelPicker
            machine={machine}
            selected={modelId}
            onSelect={pickModel}
          />
        )}
      </Step>

      <Step
        n={4}
        title="Check it fits, then configure"
        subtitle="Coming next: memory needed against the GPUs, then context length, precision and parallelism."
        locked
      />
      <Step
        n={5}
        title="Launch"
        subtitle="Coming after that: start the server and benchmark it like any other model."
        locked
      />

      {machine && <Summary machine={machine} vllm={vllmKey} model={modelId} />}
    </div>
  );
}

function Summary({
  machine,
  vllm,
  model,
}: {
  machine: GpuMachine;
  vllm: string | null;
  model: string | null;
}) {
  const { models } = useMachineModels(machine.id);
  const chosen = models.data?.find((r) => r.id === model);
  if (!vllm || !chosen) return null;
  return (
    <p className="rounded-lg border border-brand-200 bg-brand-50/60 px-5 py-3.5 text-sm text-stone-800">
      <span className="font-medium">{modelName(chosen)}</span> on{" "}
      <span className="font-medium">{machine.name}</span> is ready for the fit
      check.
    </p>
  );
}
