import { useState, type FormEvent } from "react";
import "./home.css";

type Props = {
  onJoin(code: string): void;
};

/** App mark copied from assets/icon.svg so the frontend Docker build is self-contained. */
function AppIcon() {
  return (
    <svg
      className="home-icon"
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 64 64"
      role="img"
      aria-label="Decision Maker Experiment"
    >
      <rect width="64" height="64" rx="14" fill="#0f766e" />
      <path
        d="M32 19 L19 43 H45 Z"
        fill="none"
        stroke="#99f6e4"
        strokeWidth="2.5"
        strokeLinejoin="round"
      />
      <g
        fill="#ffffff"
        fontFamily="ui-sans-serif, system-ui, -apple-system, sans-serif"
        fontSize="11"
        fontWeight="700"
        textAnchor="middle"
      >
        <circle cx="32" cy="19" r="9" />
        <circle cx="19" cy="43" r="9" />
        <circle cx="45" cy="43" r="9" />
      </g>
      <g
        fill="#0f766e"
        fontFamily="ui-sans-serif, system-ui, -apple-system, sans-serif"
        fontSize="11"
        fontWeight="700"
        textAnchor="middle"
      >
        <text x="32" y="19" dy="0.35em">
          A
        </text>
        <text x="19" y="43" dy="0.35em">
          B
        </text>
        <text x="45" y="43" dy="0.35em">
          C
        </text>
      </g>
    </svg>
  );
}

export function Home({ onJoin }: Props) {
  const [rawCode, setRawCode] = useState("");
  const normalized = rawCode.replace(/\s+/g, "").toUpperCase();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!normalized) return;
    onJoin(normalized);
  };

  return (
    <section className="home-stage stage-enter">
      <div className="home-mark">
        <div className="home-halo" aria-hidden="true" />
        <AppIcon />
      </div>

      <h1 className="home-title">Decision Maker Experiment</h1>
      <p className="home-subtitle">
        Join a room with an invite code for two rounds of chat and voting.
      </p>

      <div className="card home-card">
        <form className="home-form" autoComplete="off" onSubmit={submit}>
          <label className="home-label" htmlFor="invite-code">
            Join with an invite code
          </label>
          <div className="home-row">
            <input
              id="invite-code"
              className="home-code-input"
              type="text"
              value={rawCode}
              // Length is limited after spaces are removed, so a pasted "A B C 2 3 4" survives.
              onChange={(e) => setRawCode(e.target.value.replace(/\s+/g, "").toUpperCase().slice(0, 12))}
              placeholder="ABC123"
              autoCapitalize="characters"
              autoCorrect="off"
              spellCheck={false}
              inputMode="text"
            />
            <button type="submit" className="btn btn-primary" disabled={!normalized}>
              Join
            </button>
          </div>
        </form>
      </div>

      <nav className="home-footer" aria-label="Organizer">
        <a className="home-admin-link" href="#/admin">
          Admin
        </a>
      </nav>
    </section>
  );
}
