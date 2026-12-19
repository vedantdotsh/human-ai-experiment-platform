import type { CSSProperties } from "react";
import type { Totals } from "../realtime/socket";
import { useCountUp, useGrown } from "../ui/motion";
import { PlayerChip } from "../ui/PlayerChip";

function orderedLabels(totals: Totals, players?: string[]): string[] {
  const keys = Object.keys(totals);
  if (!players || players.length === 0) return keys;
  const seen = new Set(players);
  return [...players, ...keys.filter((k) => !seen.has(k))];
}

function letterClass(label: string): string {
  return label.replace(/^Player\s+/i, "").trim().slice(0, 1).toLowerCase();
}

function ratio(n: number, scale: number): CSSProperties {
  const value = scale > 0 ? Math.min(1, n / scale) : 0;
  return { "--ratio": value.toFixed(4) } as CSSProperties;
}

function Count({ value, className }: { value: number; className: string }) {
  return <span className={className}>{useCountUp(value)}</span>;
}

/** Option H's round 1 totals chart. Vertical columns for 3 seats; horizontal bars for 4 to 20. */
export function RoundOneTotals({ totals, players }: { totals: Totals; players?: string[] }) {
  const grown = useGrown();
  const labels = orderedLabels(totals, players);
  const maxVal = labels.reduce((acc, label) => Math.max(acc, totals[label] ?? 0), 0);
  const compact = labels.length > 3;
  const scale = compact ? Math.max(3, maxVal) : Math.max(labels.length, maxVal, 1);

  return (
    <section className="card totals-card" aria-label="Round 1 totals">
      <div className="totals-header">
        <h2 className="totals-title">Round 1 totals</h2>
        <span className="totals-note">Totals only</span>
      </div>
      {compact ? (
        <div className={`hchart${labels.length >= 6 ? " is-two-col" : ""}`}>
          {labels.map((label) => {
            const value = totals[label] ?? 0;
            return (
              <div className="hchart-row" key={label}>
                <div className="hchart-who">
                  <PlayerChip label={label} />
                  <span className="hchart-name">{label}</span>
                </div>
                <div className="hchart-track">
                  <div
                    className={`hchart-bar is-${letterClass(label)}${value === 0 ? " is-zero" : ""}${grown ? " is-grown" : ""}`}
                    style={ratio(value, scale)}
                  />
                </div>
                <Count value={value} className="hchart-value" />
              </div>
            );
          })}
        </div>
      ) : (
        <div className="column-chart">
          {labels.map((label) => {
            const value = totals[label] ?? 0;
            return (
              <div className="column-item" key={label}>
                <div className="column-plot">
                  <Count value={value} className="column-value" />
                  <div
                    className={`column-bar is-${letterClass(label)}${value === 0 ? " is-zero" : ""}${grown ? " is-grown" : ""}`}
                    style={ratio(value, scale)}
                  />
                </div>
                <div className="column-label">
                  <PlayerChip label={label} />
                  <span>{label}</span>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

/** Option H's grouped round 1 / round 2 chart for the results screen. */
export function ResultsChart({
  round1,
  round2,
  players,
}: {
  round1: Totals | null;
  round2: Totals;
  players?: string[];
}) {
  const grown = useGrown();
  const labels = orderedLabels(round2, players);
  const maxVal = labels.reduce(
    (acc, label) => Math.max(acc, round2[label] ?? 0, round1 ? (round1[label] ?? 0) : 0),
    0,
  );
  const compact = labels.length > 3;
  const scale = compact ? Math.max(3, maxVal) : Math.max(labels.length, maxVal, 1);

  const bar = (value: number, round: "r1" | "r2") => (
    <div className="bar-slot">
      <Count value={value} className="bar-num" />
      <div
        className={`bar-fill is-${round}${value === 0 ? " is-zero" : ""}${grown ? " is-grown" : ""}`}
        style={ratio(value, scale)}
      />
    </div>
  );

  return (
    <section className="card results-chart-card" aria-label="Vote totals">
      <div className="chart-legend">
        {round1 && (
          <span className="legend-item">
            <span className="legend-swatch is-r1" aria-hidden="true" />
            Round 1
          </span>
        )}
        <span className="legend-item">
          <span className="legend-swatch is-r2" aria-hidden="true" />
          Round 2
        </span>
      </div>
      {compact ? (
        <div className={`hchart is-grouped${labels.length >= 6 ? " is-two-col" : ""}`}>
          {labels.map((label) => {
            const v1 = round1 ? (round1[label] ?? 0) : null;
            const v2 = round2[label] ?? 0;
            return (
              <div className="hchart-group" key={label}>
                <div className="hchart-who">
                  <PlayerChip label={label} />
                  <span className="hchart-name">{label}</span>
                </div>
                <div className="hchart-pair">
                  {v1 !== null && (
                    <div className="hchart-line">
                      <div className="hchart-track">
                        <div
                          className={`hchart-bar is-r1${v1 === 0 ? " is-zero" : ""}${grown ? " is-grown" : ""}`}
                          style={ratio(v1, scale)}
                        />
                      </div>
                      <Count value={v1} className="hchart-num is-r1" />
                    </div>
                  )}
                  <div className="hchart-line">
                    <div className="hchart-track">
                      <div
                        className={`hchart-bar is-r2${v2 === 0 ? " is-zero" : ""}${grown ? " is-grown" : ""}`}
                        style={ratio(v2, scale)}
                      />
                    </div>
                    <Count value={v2} className="hchart-num" />
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="grouped-chart">
          {labels.map((label) => {
            const value = round2[label] ?? 0;
            return (
              <div className="grouped-player" key={label}>
                <div className="grouped-bars">
                  {round1 && bar(round1[label] ?? 0, "r1")}
                  {bar(value, "r2")}
                </div>
                <div className="grouped-foot">
                  <div className="column-label">
                    <PlayerChip label={label} />
                    <span>{label}</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
