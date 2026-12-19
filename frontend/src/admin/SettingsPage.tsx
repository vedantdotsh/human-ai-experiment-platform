import { useState, type FormEvent } from "react";
import { errorMessage, request, type AiSettings, type BotModel } from "./api";
import { ErrorNotice } from "./shared";
import { useAdminData } from "./useAdminData";

type Provider = AiSettings["providers"][number];
type Save = (path: string, method: string, body: unknown) => Promise<boolean>;

function KeyRow({ provider, busy, save }: { provider: Provider; busy: boolean; save: Save }) {
  const [key, setKey] = useState("");
  const path = `/settings/keys/${provider.id}`;
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!key.trim()) return;
    if (await save(path, "PUT", { key: key.trim() })) setKey("");
  }
  const status = provider.source === "saved"
    ? `Key saved ${provider.hint}`.trim()
    : provider.source === "server" ? "Key from the server setup" : "No key";
  return <form className="admin-key-row" onSubmit={event => void submit(event)}>
    <div className="admin-key-name">
      <strong>{provider.label}</strong>
      <span className={`admin-bot-pill${provider.key_set ? " is-saved" : ""}`}>{status}</span>
    </div>
    <input
      type="password"
      autoComplete="new-password"
      spellCheck={false}
      aria-label={`${provider.label} API key`}
      placeholder={provider.key_set ? "Paste a new key to replace it" : "Paste API key"}
      value={key}
      maxLength={400}
      disabled={busy}
      onChange={event => setKey(event.target.value)}
    />
    <div className="admin-actions">
      <button className="btn btn-primary" disabled={busy || !key.trim()}>Save</button>
      {provider.source === "saved" && (
        <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => void save(path, "PUT", { key: "" })}>Remove</button>
      )}
    </div>
  </form>;
}

function ModelRow({
  model, isDefault, busy, save,
}: { model: BotModel; isDefault: boolean; busy: boolean; save: Save }) {
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  async function test() {
    setTesting(true); setResult(null);
    try {
      setResult(await request<{ ok: boolean; message: string }>("/settings/test", { method: "POST", body: JSON.stringify({ model: model.id }) }));
    } catch (reason) {
      setResult({ ok: false, message: errorMessage(reason) });
    } finally {
      setTesting(false);
    }
  }
  return <li className="admin-model-row">
    <div className="admin-model-name">
      <strong>{model.label}</strong>
      <code>{model.id}</code>
      {isDefault && <span className="admin-bot-pill is-saved">Default</span>}
      {!model.available && <span className="admin-bot-pill">No key</span>}
    </div>
    <div className="admin-actions">
      <button type="button" className="btn btn-secondary" disabled={busy || testing || !model.available} onClick={() => void test()}>{testing ? "Testing…" : "Test"}</button>
      {!isDefault && <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => void save("/settings/default", "PUT", { model: model.id })}>Make default</button>}
      {model.custom && <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => void save("/settings/models/remove", "POST", { model: model.id })}>Remove</button>}
    </div>
    {result && <p className={result.ok ? "admin-test-ok" : "admin-error"} role="status">{result.ok ? "✓ " : ""}{result.message}</p>}
  </li>;
}

export function SettingsPage() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [added, setAdded] = useState({ provider: "", id: "", label: "" });
  const { snapshot, error: loadError, loading, refresh, update } = useAdminData<AiSettings>("/settings", 0, undefined, busy);
  const data = snapshot?.data;

  const save: Save = async (path, method, body) => {
    if (busy) return false;
    setBusy(true); setError(null);
    try {
      const next = await request<AiSettings>(path, { method, body: JSON.stringify(body) });
      update(() => next);
      return true;
    } catch (reason) {
      setError(errorMessage(reason));
      return false;
    } finally {
      setBusy(false);
    }
  };

  async function addModel(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!data) return;
    const provider = added.provider || data.providers[0]?.id || "";
    if (await save("/settings/models", "POST", { provider, id: added.id.trim(), label: added.label.trim() })) {
      setAdded({ provider, id: "", label: "" });
    }
  }

  return <div className="stage-enter">
    <a className="admin-back" href="#/admin">← Rooms</a>
    <div className="admin-page-head"><div><span className="admin-eyebrow">Experiment control</span><h1>Settings</h1></div></div>
    <ErrorNotice message={loadError || error} />
    {!data ? <div className="card admin-panel"><p role="status">{loading ? "Loading settings…" : "The settings could not be loaded."}</p><button className="btn btn-secondary" onClick={refresh} disabled={loading}>Retry</button></div> : <>
      <section className="card admin-panel">
        <h2>API keys</h2>
        <p className="admin-muted">A key is kept on the server and never shown again. Bots use a model only when its provider has a key; otherwise they use built-in lines.</p>
        <div className="admin-key-list">
          {data.providers.map(provider => <KeyRow key={provider.id} provider={provider} busy={busy} save={save} />)}
        </div>
      </section>

      <section className="card admin-panel admin-history">
        <h2>Models</h2>
        <p className="admin-muted">The default is used by every room set to “Server default”. Each room can pick its own under Bot behaviour. Test makes one tiny real call.</p>
        <ul className="admin-model-list">
          {data.models.map(model => <ModelRow key={model.id} model={model} isDefault={model.id === data.default_model} busy={busy} save={save} />)}
        </ul>
        <form className="admin-form admin-model-add" onSubmit={event => void addModel(event)}>
          <fieldset disabled={busy}>
            <div className="admin-model-add-fields">
              <label>Provider
                <select value={added.provider || data.providers[0]?.id} onChange={event => setAdded({ ...added, provider: event.target.value })}>
                  {data.providers.map(provider => <option key={provider.id} value={provider.id}>{provider.label}</option>)}
                </select>
              </label>
              <label>Model name, as the provider writes it
                <input value={added.id} maxLength={100} required spellCheck={false} placeholder="for example mistral-large-latest" onChange={event => setAdded({ ...added, id: event.target.value })} />
              </label>
              <label>Label (optional)
                <input value={added.label} maxLength={100} onChange={event => setAdded({ ...added, label: event.target.value })} />
              </label>
            </div>
            <div className="admin-actions"><button className="btn btn-secondary" disabled={busy || !added.id.trim()}>Add model</button></div>
          </fieldset>
        </form>
      </section>
    </>}
  </div>;
}
