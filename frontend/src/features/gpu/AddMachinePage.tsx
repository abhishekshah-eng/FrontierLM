import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { KeyRound, Lock, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Field, inputClass } from "@/components/ui/Field";
import { PageHeader } from "@/components/ui/PageHeader";
import { ErrorState, Spinner } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { gpuApi } from "@/lib/api/endpoints";
import type { GpuSettings, HostKey } from "@/lib/api/types";

interface Form {
  name: string;
  host: string;
  port: string;
  username: string;
  auth: "key" | "password";
  privateKey: string;
  passphrase: string;
  password: string;
  workspace: string;
}

const fromSettings = (s: GpuSettings): Form => ({
  name: "",
  host: "",
  port: String(s.ssh_port),
  username: s.username,
  auth: s.auth_methods[0],
  privateKey: "",
  passphrase: "",
  password: "",
  workspace: s.workspace,
});

const hostKeyFile = (algorithm: string) =>
  `/etc/ssh/ssh_host_${algorithm.includes("ed25519") ? "ed25519" : algorithm.includes("ecdsa") ? "ecdsa" : "rsa"}_key.pub`;

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function AddMachinePage() {
  const settings = useQuery({
    queryKey: ["gpu", "settings"],
    queryFn: gpuApi.settings,
  });
  if (settings.isLoading) return <Spinner />;
  if (settings.error || !settings.data)
    return <ErrorState error={settings.error} />;
  return <AddMachineForm settings={settings.data} />;
}

function AddMachineForm({ settings }: { settings: GpuSettings }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [form, setForm] = useState<Form>(() => fromSettings(settings));
  const [hostKey, setHostKey] = useState<HostKey | null>(null);
  const set = <K extends keyof Form>(k: K, v: Form[K]) =>
    setForm((f) => ({ ...f, [k]: v }));

  useEffect(() => setHostKey(null), [form.host, form.port]);

  const port = Number(form.port);
  const secretOk =
    form.auth === "key" ? form.privateKey.trim() !== "" : form.password !== "";
  const ready =
    form.name.trim() &&
    form.host.trim() &&
    port > 0 &&
    port < 65536 &&
    form.username.trim() &&
    secretOk;

  const scan = useMutation({
    mutationFn: () => gpuApi.scan(form.host.trim(), port),
    onSuccess: setHostKey,
  });
  const create = useMutation({
    mutationFn: () =>
      gpuApi.create({
        name: form.name.trim(),
        host: form.host.trim(),
        port,
        username: form.username.trim(),
        auth_method: form.auth,
        private_key: form.auth === "key" ? form.privateKey : undefined,
        passphrase:
          form.auth === "key" && form.passphrase ? form.passphrase : undefined,
        password: form.auth === "password" ? form.password : undefined,
        host_key: hostKey!.public_key,
        workspace: form.workspace.trim() || undefined,
      }),
    onSuccess: (m) => {
      qc.invalidateQueries({ queryKey: ["gpu", "machines"] });
      navigate(`/gpu/${m.id}`);
    },
  });

  return (
    <div className="space-y-8">
      <PageHeader
        title="Add a machine"
        description="Connect a GPU machine over SSH. FrontierLM checks its accelerators, drivers, disk and any vLLM already installed."
        actions={
          <Link to="/gpu" className="text-sm text-brand-700 hover:underline">
            ← Back to GPU servers
          </Link>
        }
      />

      <section>
        <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-stone-500">
          1 · Connection
        </h2>
        <Card>
          <div className="grid gap-5 p-5 sm:grid-cols-2">
            <Field label="Name" hint="How it's listed in FrontierLM.">
              <input
                className={clsx(inputClass, "w-full")}
                placeholder="lab-a100-01"
                value={form.name}
                onChange={(e) => set("name", e.target.value)}
              />
            </Field>
            <Field label="Username" hint="The SSH login on the machine.">
              <input
                className={clsx(inputClass, "w-full font-mono")}
                placeholder="ubuntu"
                value={form.username}
                onChange={(e) => set("username", e.target.value)}
              />
            </Field>
            <Field
              label="Host"
              hint="Hostname or IP address. For a machine on this computer use host.docker.internal."
            >
              <input
                className={clsx(inputClass, "w-full font-mono")}
                placeholder="10.0.0.12"
                value={form.host}
                onChange={(e) => set("host", e.target.value)}
              />
            </Field>
            <Field label="SSH port">
              <input
                className={clsx(inputClass, "w-full font-mono")}
                inputMode="numeric"
                value={form.port}
                onChange={(e) => set("port", e.target.value.replace(/\D/g, ""))}
              />
            </Field>

            <div className="sm:col-span-2">
              <div className="mb-1.5 flex items-center justify-between">
                <span className="text-sm font-medium text-stone-800">
                  Sign in with
                </span>
                {settings.auth_methods.length > 1 && (
                  <Tabs
                    tabs={settings.auth_methods.map((a) => ({
                      value: a,
                      label: a === "key" ? "SSH key" : "Password",
                    }))}
                    value={form.auth}
                    onChange={(v) => set("auth", v)}
                  />
                )}
              </div>
              {form.auth === "key" ? (
                <div className="space-y-3">
                  <textarea
                    className={clsx(
                      inputClass,
                      "h-36 w-full py-2 font-mono text-xs",
                    )}
                    placeholder={
                      "-----BEGIN OPENSSH PRIVATE KEY-----\n…\n-----END OPENSSH PRIVATE KEY-----"
                    }
                    spellCheck={false}
                    value={form.privateKey}
                    onChange={(e) => set("privateKey", e.target.value)}
                  />
                  <input
                    type="password"
                    className={clsx(inputClass, "w-full font-mono")}
                    placeholder="Passphrase (only if the key has one)"
                    autoComplete="off"
                    value={form.passphrase}
                    onChange={(e) => set("passphrase", e.target.value)}
                  />
                </div>
              ) : (
                <input
                  type="password"
                  className={clsx(inputClass, "w-full font-mono")}
                  autoComplete="off"
                  value={form.password}
                  onChange={(e) => set("password", e.target.value)}
                />
              )}
              <p className="mt-1.5 flex items-center gap-1.5 text-xs text-stone-500">
                <Lock className="h-3.5 w-3.5" /> Encrypted before it's stored
                and never shown again.
              </p>
            </div>

            <div className="sm:col-span-2">
              <Field
                label="Workspace"
                hint="Folder on the machine for models, vLLM installs and server logs. Each login user gets their own."
              >
                <input
                  className={clsx(inputClass, "w-full font-mono")}
                  value={form.workspace}
                  onChange={(e) => set("workspace", e.target.value)}
                />
              </Field>
            </div>
          </div>
          <div className="flex items-center gap-3 border-t border-line bg-subtle px-5 py-4">
            <Button
              variant="secondary"
              disabled={!ready || scan.isPending}
              onClick={() => scan.mutate()}
            >
              <KeyRound className="h-4 w-4" />{" "}
              {scan.isPending
                ? "Connecting…"
                : hostKey
                  ? "Connect again"
                  : "Connect"}
            </Button>
            <span className="text-xs text-stone-500">
              {scan.error ? (
                <span className="text-rose-700">{message(scan.error)}</span>
              ) : ready ? (
                "Reads the machine's host key first."
              ) : (
                "Fill in the connection details."
              )}
            </span>
          </div>
        </Card>
      </section>

      {hostKey && (
        <section>
          <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-stone-500">
            2 · Verify the machine
          </h2>
          <Card>
            <CardHeader
              title="Host key"
              subtitle="Confirm this is your machine. FrontierLM remembers it and refuses to connect if it changes."
            />
            <dl className="grid gap-3 px-5 py-4 text-sm sm:grid-cols-[140px_1fr]">
              <dt className="text-stone-500">Type</dt>
              <dd className="font-mono">{hostKey.algorithm}</dd>
              <dt className="text-stone-500">Fingerprint</dt>
              <dd className="break-all font-mono">{hostKey.fingerprint}</dd>
              <dt className="text-stone-500">Check it</dt>
              <dd className="text-stone-600">
                On the machine, run{" "}
                <code className="rounded bg-stone-100 px-1 py-0.5 font-mono text-xs">
                  ssh-keygen -lf {hostKeyFile(hostKey.algorithm)}
                </code>{" "}
                and compare.
              </dd>
            </dl>
            <div className="flex items-center gap-3 border-t border-line bg-subtle px-5 py-4">
              <Button
                variant="primary"
                disabled={create.isPending}
                onClick={() => create.mutate()}
              >
                <ShieldCheck className="h-4 w-4" />{" "}
                {create.isPending ? "Signing in…" : "Trust and add machine"}
              </Button>
              <span className="text-xs text-stone-500">
                {create.error ? (
                  <span className="text-rose-700">{message(create.error)}</span>
                ) : (
                  "Signs in, saves the machine, then runs the check."
                )}
              </span>
            </div>
          </Card>
        </section>
      )}
    </div>
  );
}
