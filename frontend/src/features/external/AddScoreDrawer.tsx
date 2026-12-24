import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/Button";
import { Drawer } from "@/components/ui/Drawer";
import { Field, inputClass } from "@/components/ui/Field";
import {
  useAddExternalScore,
  useExternalBenchmarks,
  useExternalCategories,
} from "@/hooks/queries";

const NEW = "__new__";

/** Record a number a lab published (system card, launch post), with the link to where it says so. */
export function AddScoreDrawer({
  open,
  onClose,
  modelSlug,
  labName,
}: {
  open: boolean;
  onClose: () => void;
  modelSlug: string;
  labName?: string;
}) {
  const benchmarks = useExternalBenchmarks();
  const categories = useExternalCategories();
  const add = useAddExternalScore();
  const [bench, setBench] = useState("");
  const [form, setForm] = useState({
    name: "",
    category: "",
    unit: "%",
    value: "",
    setting: "",
    source_url: "",
    source_label: "",
    as_of: "",
    notes: "",
    runner: "",
  });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    add.mutate(
      {
        model_slug: modelSlug,
        ...(bench === NEW
          ? {
              benchmark_name: form.name.trim(),
              category: form.category || undefined,
              unit: form.unit.trim() || "%",
            }
          : { benchmark_key: bench }),
        value: Number(form.value),
        setting: form.setting.trim() || undefined,
        runner: form.runner.trim(),
        source_url: form.source_url.trim(),
        source_label: form.source_label.trim() || undefined,
        as_of: form.as_of || undefined,
        notes: form.notes.trim() || undefined,
      },
      {
        onSuccess: () => {
          setForm((f) => ({ ...f, value: "", setting: "", notes: "" }));
          onClose();
        },
      },
    );
  };

  const chosen = benchmarks.data?.find((b) => b.key === bench);
  const unit = bench === NEW ? form.unit : chosen?.unit;
  const canSubmit =
    (bench === NEW ? form.name.trim() : bench) &&
    form.value !== "" &&
    !Number.isNaN(Number(form.value)) &&
    form.source_url.trim() &&
    form.runner.trim();

  return (
    <Drawer open={open} onClose={onClose} title="Add a lab-reported score">
      <form onSubmit={submit} className="space-y-4">
        <p className="text-sm text-stone-600">
          For numbers a lab published: the model's developer (system card,
          launch post) or another lab (a paper, a blog post). They appear under
          “Other lab-reported results”, credited to whoever reported them, and
          are never ranked.
        </p>
        <Field label="Benchmark">
          <select
            className={`${inputClass} w-full`}
            value={bench}
            onChange={(e) => setBench(e.target.value)}
            required
          >
            <option value="" disabled>
              Choose a benchmark…
            </option>
            <option value={NEW}>+ A benchmark not listed</option>
            {benchmarks.data?.map((b) => (
              <option key={b.key} value={b.key}>
                {b.name}
                {b.unit !== "%" ? ` (${b.unit})` : ""}
              </option>
            ))}
          </select>
        </Field>
        {bench === NEW && (
          <div className="grid grid-cols-3 gap-3">
            <div className="col-span-3">
              <Field label="Name">
                <input
                  className={`${inputClass} w-full`}
                  value={form.name}
                  onChange={set("name")}
                  placeholder="e.g. SWE-bench Pro"
                  required
                />
              </Field>
            </div>
            <div className="col-span-2">
              <Field label="Category">
                <select
                  className={`${inputClass} w-full`}
                  value={form.category}
                  onChange={set("category")}
                >
                  <option value="">Uncategorized</option>
                  {categories.data?.map((c) => (
                    <option key={c.key} value={c.key}>
                      {c.label}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <Field label="Unit">
              <input
                className={`${inputClass} w-full`}
                value={form.unit}
                onChange={set("unit")}
              />
            </Field>
          </div>
        )}
        <div className="grid grid-cols-2 gap-3">
          <Field
            label={`Score${unit ? ` (${unit})` : ""}`}
            hint={unit === "%" ? "As a percentage: 62.4, not 0.624" : undefined}
          >
            <input
              className={`${inputClass} w-full`}
              inputMode="decimal"
              value={form.value}
              onChange={set("value")}
              required
            />
          </Field>
          <Field label="Published on">
            <input
              type="date"
              className={`${inputClass} w-full`}
              value={form.as_of}
              onChange={set("as_of")}
            />
          </Field>
        </div>
        <Field
          label="Setting"
          hint="Effort, tools, harness: whatever the lab states for this number"
        >
          <input
            className={`${inputClass} w-full`}
            value={form.setting}
            onChange={set("setting")}
            placeholder="e.g. High effort, no tools"
          />
        </Field>
        <Field label="Where it was published">
          <input
            type="url"
            className={`${inputClass} w-full`}
            value={form.source_url}
            onChange={set("source_url")}
            placeholder="https://…"
            required
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Link text">
            <input
              className={`${inputClass} w-full`}
              value={form.source_label}
              onChange={set("source_label")}
              placeholder="e.g. System card"
            />
          </Field>
          <Field
            label="Reported by"
            hint={
              labName && form.runner.trim() !== labName ? (
                <button
                  type="button"
                  className="link"
                  onClick={() => setForm((f) => ({ ...f, runner: labName }))}
                >
                  It was {labName}
                </button>
              ) : undefined
            }
          >
            <input
              className={`${inputClass} w-full`}
              value={form.runner}
              onChange={set("runner")}
              placeholder="The lab or team that published it"
              required
            />
          </Field>
        </div>
        <Field label="Notes">
          <textarea
            className={`${inputClass} h-20 w-full py-2`}
            value={form.notes}
            onChange={set("notes")}
          />
        </Field>
        {add.error && (
          <p className="text-sm text-rose-700">
            {(add.error as Error).message}
          </p>
        )}
        <div className="flex justify-end gap-2 border-t border-line pt-4">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={!canSubmit} loading={add.isPending}>
            Add score
          </Button>
        </div>
      </form>
    </Drawer>
  );
}
