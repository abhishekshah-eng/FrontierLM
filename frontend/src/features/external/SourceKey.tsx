import { ArrowUpRight, KeyRound } from "lucide-react";
import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, inputClass } from "@/components/ui/Field";
import { useRemoveSourceKey, useSaveSourceKey } from "@/hooks/queries";
import type { ExternalSource } from "@/lib/api/types";

/** The API key a source uses: none yet, one entered here (stored encrypted), or the env var. */
export function SourceKey({ source }: { source: ExternalSource }) {
  const [open, setOpen] = useState(false);
  const remove = useRemoveSourceKey();
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
      {source.key_source === null ? (
        <Button size="sm" variant="primary" onClick={() => setOpen(true)}>
          <KeyRound className="h-3.5 w-3.5" /> Configure API key
        </Button>
      ) : (
        <>
          <span className="inline-flex items-center gap-1 text-stone-600">
            <KeyRound className="h-3.5 w-3.5 text-emerald-600" />
            {source.key_source === "stored" ? (
              <>
                Key <span className="font-mono">{source.key_hint}</span>
              </>
            ) : (
              <>
                Key from <span className="font-mono">{source.key_hint}</span> in
                .env
              </>
            )}
          </span>
          <button type="button" className="link" onClick={() => setOpen(true)}>
            {source.key_source === "stored" ? "Replace" : "Use another key"}
          </button>
          {source.key_source === "stored" && (
            <button
              type="button"
              className="font-medium text-rose-700 hover:underline disabled:opacity-50"
              disabled={remove.isPending}
              onClick={() =>
                confirm(`Remove the API key for ${source.name}?`) &&
                remove.mutate(source.slug)
              }
            >
              Remove
            </button>
          )}
        </>
      )}
      <KeyDialog source={source} open={open} onClose={() => setOpen(false)} />
    </div>
  );
}

function KeyDialog({
  source,
  open,
  onClose,
}: {
  source: ExternalSource;
  open: boolean;
  onClose: () => void;
}) {
  const save = useSaveSourceKey();
  const [value, setValue] = useState("");
  const close = () => {
    setValue("");
    save.reset();
    onClose();
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate(
      { slug: source.slug, apiKey: value.trim() },
      { onSuccess: close },
    );
  };
  return (
    <Dialog open={open} onClose={close} title={`${source.name} API key`}>
      <form onSubmit={submit} className="space-y-4">
        <Field
          label="API key"
          hint={
            <>
              Stored encrypted and only used to fetch from {source.name}; it is
              never shown again.
              {source.credential_ref && (
                <>
                  {" "}
                  Overrides{" "}
                  <span className="font-mono">{source.credential_ref}</span> in
                  .env.
                </>
              )}
            </>
          }
        >
          <input
            type="password"
            autoComplete="off"
            spellCheck={false}
            autoFocus
            className={`${inputClass} w-full font-mono`}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder={
              source.key_source === "stored"
                ? `Replaces ${source.key_hint}`
                : "Paste the key"
            }
          />
        </Field>
        {source.credential_url && (
          <a
            href={source.credential_url}
            target="_blank"
            rel="noreferrer noopener"
            className="link inline-flex items-center gap-1 text-sm"
          >
            Where to get a {source.name} key{" "}
            <ArrowUpRight className="h-3.5 w-3.5" />
          </a>
        )}
        {save.error && (
          <p className="text-sm text-rose-700">
            {(save.error as Error).message}
          </p>
        )}
        <div className="flex items-center justify-between gap-2 border-t border-line pt-4">
          <span className="text-xs text-stone-500">
            {source.enabled
              ? "A sync starts as soon as it's saved."
              : "The source is disabled; enable it to sync."}
          </span>
          <div className="flex gap-2">
            <Button type="button" variant="secondary" onClick={close}>
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={value.trim().length < 8}
              loading={save.isPending}
            >
              Save key
            </Button>
          </div>
        </div>
      </form>
    </Dialog>
  );
}
