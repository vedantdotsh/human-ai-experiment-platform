import { StatusCard } from "../ui/StatusCard";

type Props = {
  status: "idle" | "joining" | "joined" | "left" | "ended" | "error";
  error: string | null;
  errorCode: string | null;
  canRejoin: boolean;
  onLeave(): void;
  onJoin(): void;
  onBackToHome(): void;
};

// The waiting room shows only the breathing shape, one generic line and Leave:
// nothing about who or how many are here.
export function WaitingRoom({
  status,
  error,
  errorCode,
  canRejoin,
  onLeave,
  onJoin,
  onBackToHome,
}: Props) {
  switch (status) {
    case "idle":
    case "joining":
      return <p className="joining-note stage-enter">Joining…</p>;
    case "joined":
      return (
        <section className="waiting-stage stage-enter">
          <div className="blob-stage" aria-hidden="true">
            <div className="blob-halo" />
            <div className="blob-core" />
          </div>
          <h1 className="waiting-title">Waiting for other participants</h1>
          <button type="button" className="btn btn-secondary" onClick={onLeave}>
            Leave
          </button>
        </section>
      );
    case "left":
      return (
        <StatusCard icon="left" title="You left the waiting room">
          {canRejoin && (
            <button type="button" className="btn btn-primary" onClick={onJoin}>
              Join again
            </button>
          )}
          <button
            type="button"
            className={`btn ${canRejoin ? "btn-secondary" : "btn-primary"}`}
            onClick={onBackToHome}
          >
            Main screen
          </button>
        </StatusCard>
      );
    case "ended":
      return (
        <StatusCard icon="info" title="This run is no longer available" hint="This session has ended">
          {canRejoin && (
            <button type="button" className="btn btn-primary" onClick={onJoin}>
              Join a new run
            </button>
          )}
          <button
            type="button"
            className={`btn ${canRejoin ? "btn-secondary" : "btn-primary"}`}
            onClick={onBackToHome}
          >
            Main screen
          </button>
        </StatusCard>
      );
    case "error": {
      const notFound = errorCode === "room_not_found";
      return (
        <StatusCard
          icon="info"
          title={notFound ? "Room not found" : "Not ready"}
          hint={error ?? undefined}
        >
          {notFound ? (
            <>
              <button type="button" className="btn btn-primary" onClick={onBackToHome}>
                Main screen
              </button>
              {canRejoin && (
                <button type="button" className="btn btn-secondary" onClick={onJoin}>
                  Retry
                </button>
              )}
            </>
          ) : (
            <>
              {canRejoin && (
                <button type="button" className="btn btn-primary" onClick={onJoin}>
                  Retry
                </button>
              )}
              <button
                type="button"
                className={`btn ${canRejoin ? "btn-secondary" : "btn-primary"}`}
                onClick={onBackToHome}
              >
                Main screen
              </button>
            </>
          )}
        </StatusCard>
      );
    }
  }
}
