import { Chat } from "../messaging/Chat";
import { Results } from "../results/Results";
import { IdentityPill } from "../ui/PlayerChip";
import { RoundOneTotals } from "../voting/Totals";
import { VotePanel } from "../voting/VotePanel";
import { Countdown } from "./Countdown";
import { recallPhaseLength } from "./phaseClock";
import type { State } from "./reducer";
import { StepPills } from "./StepPills";

type Props = {
  state: State & { session: NonNullable<State["session"]> };
  onSend(text: string): void;
  onVote(target: string): void;
};

export function ExperimentView({ state, onSend, onVote }: Props) {
  const { session, clockOffset, notice } = state;
  const ownLabel = session.ownLabel ?? "";
  const seats =
    session.players.length ||
    session.voteOptions.length + (session.voteOptions.includes(ownLabel) ? 0 : 1);
  const length = session.phaseLength ?? recallPhaseLength(session.phaseSeq);
  const timer = (size?: "sm") =>
    session.deadline !== null && (
      <Countdown
        key={`${session.phaseSeq}-${session.deadline}`}
        deadline={session.deadline}
        offset={clockOffset}
        length={length}
        size={size}
      />
    );
  const roundMeta = (
    <div className="round-meta">
      <span className="round-tag">
        Round {session.round} of 2{session.phase === "voting" ? " · Vote" : ""}
      </span>
      <IdentityPill label={ownLabel} />
      {session.phase === "voting" && timer("sm")}
    </div>
  );

  return (
    <>
      <StepPills phaseSeq={session.phaseSeq} />
      {/* Keyed by phase + restart so each new phase or admin restart enters cleanly. */}
      <div className="stage stage-enter" key={`${session.phaseSeq}-${session.restartCount}`}>
        {session.phase === "discussion" && (
          <>
            {roundMeta}
            {timer()}
            {session.vote1Totals && (
              <RoundOneTotals totals={session.vote1Totals} players={session.players} />
            )}
          </>
        )}
        {session.phase === "voting" && (
          <>
            <VotePanel
              header={roundMeta}
              options={session.voteOptions}
              seats={seats}
              ownLabel={ownLabel}
              ownVote={session.ownVote}
              ballotsCast={session.ballotsCast}
              notice={notice}
              onVote={onVote}
            />
            {session.vote1Totals && (
              <RoundOneTotals totals={session.vote1Totals} players={session.players} />
            )}
          </>
        )}
        {session.phase === "results" && (
          <Results
            ownLabel={ownLabel}
            players={session.players}
            results={session.results}
            vote1Totals={session.vote1Totals}
          />
        )}
        <Chat
          messages={session.messages}
          ownLabel={session.ownLabel}
          open={session.phase === "discussion"}
          notice={session.phase === "voting" ? null : notice}
          onSend={onSend}
        />
      </div>
    </>
  );
}
