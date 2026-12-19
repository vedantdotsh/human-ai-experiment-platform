import assert from "node:assert/strict";
import { test } from "node:test";
import { initialState, reduce } from "./reducer.ts";

const voting = {
  type: "session.snapshot",
  phase: "voting",
  round: 2,
  phase_seq: 4,
  server_time: 100000,
  deadline: 120000,
  own_label: "Player B",
  players: ["Player A", "Player B", "Player C"],
  messages: [
    { number: 1, author: "Player B", round: 1, text: "Any ideas?", ts: 10000 },
    { number: 2, author: "Player C", round: 2, text: "Let's vote.", ts: 90000 },
  ],
  vote_options: ["Player A", "Player C"],
  ballots_cast: 2,
  own_vote: "Player C",
  vote1_totals: { "Player A": 2, "Player B": 1, "Player C": 0 },
  results: null,
};

function receive(state, message) {
  return reduce(state, { type: "server", message });
}

test("reconnecting during voting restores the seat, chat and ballot without duplicates", () => {
  const before = receive(initialState, { ...voting, server_time: 95000, ballots_cast: 1, own_vote: null });
  const reconnected = receive(before, structuredClone(voting));
  const { session } = receive(reconnected, { type: "message.created", ...voting.messages[1] });

  assert.equal(session.ownLabel, "Player B");
  assert.deepEqual(session.players, voting.players);
  assert.deepEqual(session.voteOptions, voting.vote_options);
  assert.deepEqual(session.messages, voting.messages);
  assert.equal(session.deadline, voting.deadline);
  assert.equal(session.ballotsCast, 2);
  assert.equal(session.ownVote, "Player C");
});

test("results after reconnect clear the active ballot and keep both rounds' totals distinct", () => {
  const reconnected = receive(initialState, voting);
  const finished = receive(reconnected, {
    type: "phase.changed", phase: "results", round: null, phase_seq: 5, server_time: 120000, deadline: null,
  });
  const results = { winner: "Player C", totals: { "Player A": 1, "Player B": 0, "Player C": 2 } };
  const { session } = receive(finished, { type: "results.ready", ...results });

  assert.equal(session.phase, "results");
  assert.equal(session.ballotsCast, null);
  assert.equal(session.ownVote, null);
  assert.deepEqual(session.vote1Totals, voting.vote1_totals);
  assert.deepEqual(session.results, results);
});
