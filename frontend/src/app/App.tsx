import { useEffect, useState } from "react";
import { AdminApp } from "../admin/AdminApp";
import { ExperimentView } from "../experiment/ExperimentView";
import { useExperiment } from "../experiment/useExperiment";
import { Home } from "../home/Home";
import { clearRoomCode, clearToken, readRoomCode, readToken, releaseSeat } from "../session/api";
import { WaitingRoom } from "../session/WaitingRoom";

function isAdminHash(hash: string): boolean {
  return hash === "#/admin" || hash.startsWith("#/admin/") || hash.startsWith("#/admin?");
}

function readInviteCodeFromUrl(): string | null {
  const raw = new URLSearchParams(window.location.search).get("code");
  const trimmed = raw?.trim().toUpperCase() ?? "";
  return trimmed || null;
}

function clearInviteCodeFromUrl(): void {
  const params = new URLSearchParams(window.location.search);
  if (!params.has("code")) return;
  params.delete("code");
  const nextQuery = params.toString();
  const nextUrl = `${window.location.pathname}${nextQuery ? `?${nextQuery}` : ""}${window.location.hash}`;
  window.history.replaceState(null, "", nextUrl);
}

function PlaySession({
  code,
  onBackToHome,
}: {
  code: string | null;
  onBackToHome(): void;
}) {
  const { state, claim, leaveWaitingRoom, sendMessage, sendVote } = useExperiment(code);
  const { session } = state;
  // The label arrives with the start snapshot; until then keep the generic waiting text.
  const started =
    state.status === "joined" &&
    session !== null &&
    session.phase !== "waiting" &&
    session.ownLabel !== null;
  const canRejoin = Boolean(code ?? readRoomCode());

  return (
    <div className={`app-shell${started ? "" : " is-centered"}`}>
      <main className="stage" aria-live="polite">
        {started ? (
          <ExperimentView state={{ ...state, session }} onSend={sendMessage} onVote={sendVote} />
        ) : (
          <WaitingRoom
            status={state.status}
            error={state.error}
            errorCode={state.errorCode}
            canRejoin={canRejoin}
            onLeave={() => void leaveWaitingRoom()}
            onJoin={() => void claim()}
            onBackToHome={onBackToHome}
          />
        )}
      </main>
    </div>
  );
}

function PlayerFlow() {
  const [session, setSession] = useState<{ code: string | null } | null>(() => {
    const code = readInviteCodeFromUrl();
    // A saved seat can resume without an invite in the URL.
    return code || readToken() ? { code } : null;
  });

  const handleJoin = (enteredCode: string) => {
    setSession({ code: enteredCode });
  };

  const handleBackToHome = () => {
    // Free a seat that is still in the waiting room, so the next arrival is not
    // sent to a new run. The server refuses this for a run that has started.
    const token = readToken();
    if (token) releaseSeat(token);
    clearToken();
    clearRoomCode();
    clearInviteCodeFromUrl();
    setSession(null);
  };

  if (!session) {
    return (
      <div className="app-shell is-centered">
        <main className="stage" aria-live="polite">
          <Home onJoin={handleJoin} />
        </main>
      </div>
    );
  }

  return <PlaySession code={session.code} onBackToHome={handleBackToHome} />;
}

export function App() {
  const [hash, setHash] = useState(() => window.location.hash);

  useEffect(() => {
    const onHashChange = () => setHash(window.location.hash);
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  if (isAdminHash(hash)) {
    return <AdminApp hash={hash} />;
  }

  return <PlayerFlow />;
}
