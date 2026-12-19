import { useEffect, useState, type JSX } from "react";
import { StatusCard } from "../ui/StatusCard";
import { AUTH_CHANGED, getToken, logout } from "./api";
import { Login } from "./Login";
import { Rooms } from "./Rooms";
import { RoomPage } from "./RoomPage";
import { RunPage } from "./RunPage";
import { SettingsPage } from "./SettingsPage";
import "./admin.css";

export function AdminApp(): JSX.Element {
  const [token, setToken] = useState(getToken);
  const [hash, setHash] = useState(() => window.location.hash);
  useEffect(() => {
    const auth = () => setToken(getToken());
    const route = () => setHash(window.location.hash);
    window.addEventListener(AUTH_CHANGED, auth);
    window.addEventListener("hashchange", route);
    return () => { window.removeEventListener(AUTH_CHANGED, auth); window.removeEventListener("hashchange", route); };
  }, []);
  const route = /^#\/admin\/(rooms|runs)\/([^/?#]+)\/?$/.exec(hash);
  return <div className="admin-shell">
    <header className="admin-nav">
      <a className="admin-brand" href="#/admin">Experiment <span>admin</span></a>
      <nav aria-label="Admin navigation">
        {token && <a href="#/admin">Rooms</a>}
        {token && <a href="#/admin/settings">Settings</a>}
        <a href="#/">Main screen</a>
        {token && <button className="admin-text-button" onClick={logout}>Sign out</button>}
      </nav>
    </header>
    <main className="admin-main" key={token ?? "signed-out"}>
      {!token ? <Login /> : route ? (
        route[1] === "rooms" ? <RoomPage key={route[2]} id={route[2]} /> : <RunPage key={route[2]} id={route[2]} />
      ) : /^#\/admin\/settings\/?$/.test(hash) ? <SettingsPage /> : /^#\/admin(?:\/rooms)?\/?$/.test(hash) ? <Rooms /> : (
        <StatusCard icon="info" title="Page not found" hint="Choose a room to continue."><a className="btn btn-primary" href="#/admin">Back to rooms</a></StatusCard>
      )}
    </main>
  </div>;
}
