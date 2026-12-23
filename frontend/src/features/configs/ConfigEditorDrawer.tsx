import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Drawer } from "@/components/ui/Drawer";
import { ErrorState } from "@/components/ui/States";
import { useCreateConfig, useValidateConfig } from "@/hooks/queries";

/** YAML editor with live server-side validation (same rules as `frontierlm configs sync`). */
export function ConfigEditorDrawer({
  initialYaml,
  onClose,
  onSaved,
}: {
  initialYaml: string | null;
  onClose: () => void;
  onSaved: (configKey: string) => void;
}) {
  const [yaml, setYaml] = useState(initialYaml ?? "");
  const validate = useValidateConfig();
  const create = useCreateConfig();
  const { mutate: runValidate } = validate;

  useEffect(() => setYaml(initialYaml ?? ""), [initialYaml]);
  useEffect(() => {
    if (!yaml.trim()) return;
    const t = setTimeout(() => runValidate(yaml), 400);
    return () => clearTimeout(t);
  }, [yaml, runValidate]);

  const v = validate.data;
  const save = () => create.mutate(yaml, { onSuccess: (cfg) => onSaved(cfg.config_key) });

  return (
    <Drawer open={initialYaml !== null} onClose={onClose} title="Inference config (YAML)">
      <div className="space-y-4 text-sm">
        <p className="text-slate-600">
          File name / id convention: <code className="rounded bg-slate-100 px-1">&lt;model-id&gt;--&lt;variant&gt;</code>. Saving
          identical content is a no-op; changed content becomes a new version — older versions stay attached to past experiments.
        </p>
        <textarea
          className="h-96 w-full rounded-lg border-0 bg-slate-900 p-3 font-mono text-xs leading-relaxed text-slate-100 ring-1 ring-slate-700 focus:ring-2 focus:ring-brand-500"
          spellCheck={false}
          value={yaml}
          onChange={(e) => setYaml(e.target.value)}
        />
        <div className="min-h-[3rem] rounded-lg border border-slate-200 p-3">
          {validate.isPending && !v ? (
            <span className="text-xs text-slate-500">Validating…</span>
          ) : v?.valid ? (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Badge tone="green">✓ Valid</Badge>
              <span className="font-mono">{v.config_key}</span>
              {v.current_version === null ? (
                <Badge tone="brand">new config → v1</Badge>
              ) : v.changed ? (
                <Badge tone="brand">changes → v{v.current_version + 1}</Badge>
              ) : (
                <Badge>identical to v{v.current_version}</Badge>
              )}
            </div>
          ) : v ? (
            <ul className="space-y-1 text-xs text-rose-700">
              {v.errors.map((e) => (
                <li key={e}>✗ {e}</li>
              ))}
            </ul>
          ) : (
            <span className="text-xs text-slate-500">Start typing to validate.</span>
          )}
        </div>
        {create.error && <ErrorState error={create.error} />}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={save} loading={create.isPending} disabled={!v?.valid || v.changed === false}>
            Save
          </Button>
        </div>
      </div>
    </Drawer>
  );
}
