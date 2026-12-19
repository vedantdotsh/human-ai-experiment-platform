import asyncio
import logging
import random
import time
from dataclasses import dataclass
from uuid import UUID

from psycopg_pool import AsyncConnectionPool

from app.ai import prompts
from app.ai.provider import MistralProvider, ProviderError
from app.ai.scripted import (HOMES, Persona, VOICES, chat_moment, fallback_ballot, pick_line,
                             reply_chance, word_budget)
from app.ai.scheduling import chat_offsets, next_post_time, typing_delay
from app.ai.validation import BARE_GREETING, GREETING, clean_chat, normal, parse_vote
from app.experiment.errors import Rejected
from app.experiment.phases import LABELS, duration_seconds, phase_at
from app.messaging.service import MessageService
from app.session.service import SeatService
from app.voting.service import ballot_totals, labelled
from app.voting.service import VoteService

log = logging.getLogger("ai.players")

MAX_REPLIES_PER_ROUND = 6


@dataclass(frozen=True)
class AiSeat:
    participant_id: UUID
    label: str


@dataclass
class Context:
    messages: list[tuple[str, str]]  # (author label, text), oldest first
    vote1_totals: dict[str, int] | None
    round_start: int = 0  # index of the first message of the current round


class AiPlayers:
    """Plays the AI seats with persistent voices and independent, uneven turns.
    Actions go through the same
    MessageService and VoteService as humans, so they are validated, persisted and
    broadcast identically, and anything late is rejected there."""

    def __init__(
        self,
        pool: AsyncConnectionPool,
        seats: SeatService,
        messages: MessageService,
        votes: VoteService,
        provider: MistralProvider | None,
        catalog=None,
    ) -> None:
        self._pool = pool
        self._seats = seats
        self._messages = messages
        self._votes = votes
        self._provider = provider  # the server default model, None without its key
        self._catalog = catalog
        # Live discussion per run: (phase_seq, round, deadline). Lets a bot answer at once.
        self._live: dict[UUID, tuple[int, int, float]] = {}
        self._bots: dict[UUID, list[AiSeat]] = {}
        self._replies: dict[tuple[UUID, UUID], int] = {}
        self._replying: set[tuple[UUID, UUID]] = set()
        self._rng = random.SystemRandom()
        self._tasks: dict[UUID, list[asyncio.Task]] = {}
        self._used_lines: dict[UUID, set[str]] = {}
        self._personas: dict[UUID, dict[UUID, Persona]] = {}
        self._post_locks: dict[UUID, asyncio.Lock] = {}
        self._last_post: dict[UUID, float] = {}

    # --- scheduling -----------------------------------------------------------

    def phase_started(self, session_id: UUID, phase_seq: int, deadline: float | None) -> None:
        for task in self._tasks.pop(session_id, []):
            task.cancel()
        phase, round_number = phase_at(phase_seq)
        self._live.pop(session_id, None)
        for key in [k for k in self._replies if k[0] == session_id]:
            del self._replies[key]
        if phase == "discussion" and deadline is not None:
            self._live[session_id] = (phase_seq, round_number or 0, deadline)
        if phase == "results":
            self._bots.pop(session_id, None)
            self._used_lines.pop(session_id, None)
            self._personas.pop(session_id, None)
            self._post_locks.pop(session_id, None)
            self._last_post.pop(session_id, None)
        if phase not in ("discussion", "voting") or deadline is None:
            return
        duration = duration_seconds(phase, self._seats.config_for(session_id)) or 0
        self._tasks[session_id] = [
            asyncio.create_task(
                self._plan(session_id, phase_seq, phase, round_number or 0, deadline - duration, deadline)
            )
        ]

    async def _plan(
        self, session_id: UUID, phase_seq: int, phase: str, round_number: int, start: float, deadline: float
    ) -> None:
        try:
            tasks = self._tasks.get(session_id)
            seats = await self._ai_seats(session_id)
            # A newer phase replaces the list; never add this phase's turns to it.
            if tasks is None or self._tasks.get(session_id) is not tasks:
                return
            self._bots[session_id] = seats
            for seat in seats:
                run = self._discuss if phase == "discussion" else self._vote
                tasks.append(
                    asyncio.create_task(run(session_id, seat, phase_seq, round_number, start, deadline))
                )
        except Exception:
            log.exception("could not schedule AI players")

    def message_posted(self, session_id: UUID, phase_seq: int, text: str) -> None:
        """A person wrote something. A bot that is spoken to answers within seconds,
        like people do, instead of waiting for its next planned turn."""
        live, tasks = self._live.get(session_id), self._tasks.get(session_id)
        bots = self._bots.get(session_id, [])
        if live is None or live[0] != phase_seq or tasks is None or not bots:
            return
        for seat in bots:
            key = (session_id, seat.participant_id)
            if key in self._replying or self._replies.get(key, 0) >= MAX_REPLIES_PER_ROUND:
                continue
            if self._rng.random() < reply_chance(text, seat.label, len(bots)):
                self._replying.add(key)
                self._replies[key] = self._replies.get(key, 0) + 1
                tasks.append(asyncio.create_task(self._reply(session_id, seat, *live)))

    async def _reply(
        self, session_id: UUID, seat: AiSeat, phase_seq: int, round_number: int, deadline: float
    ) -> None:
        try:
            await asyncio.sleep(self._rng.uniform(.8, 2.6))  # reading the line first
            await self._speak(session_id, seat, phase_seq, round_number, deadline)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("AI reply failed")
        finally:
            self._replying.discard((session_id, seat.participant_id))

    def _provider_for(self, session_id: UUID) -> MistralProvider | None:
        model = self._seats.config_for(session_id).bot.model
        if model == "scripted":
            return None
        if self._catalog is None:
            return self._provider
        # Read at each call, so a key or default saved in the admin area applies at once.
        return self._catalog.get(model or self._catalog.default)

    async def _ai_seats(self, session_id: UUID) -> list[AiSeat]:
        async with self._pool.connection() as c:
            cur = await c.execute(
                "SELECT id, slot FROM participants WHERE session_id = %s AND role = 'ai' ORDER BY slot",
                (session_id,),
            )
            return [AiSeat(r["id"], LABELS[r["slot"]]) for r in await cur.fetchall()]

    def _persona(self, session_id: UUID, seat: AiSeat) -> Persona:
        personas = self._personas.setdefault(session_id, {})
        if seat.participant_id not in personas:
            counts = {voice: sum(p.voice == voice for p in personas.values()) for voice in VOICES}
            voice = self._rng.choice([v for v in VOICES if counts[v] == min(counts.values())])
            pace = {"reserved": .8, "dry": .95, "warm": 1.2, "impatient": 1.05}[voice]
            others = [label for label in self._labels(session_id) if label != seat.label]
            taken = {p.home for p in personas.values()}
            personas[seat.participant_id] = Persona(
                voice, pace * self._rng.uniform(.85, 1.15), self._rng.choice(others),
                self._rng.choice([h for h in HOMES if h not in taken] or list(HOMES)),
            )
        return personas[seat.participant_id]

    def _system(self, session_id: UUID, seat: AiSeat) -> str:
        config = self._seats.config_for(session_id)
        return prompts.SYSTEM.format(
            own_label=seat.label, players=", ".join(self._labels(session_id)),
            self_vote_note=prompts.self_vote_note(config.allow_self_vote),
            persona=VOICES[self._persona(session_id, seat).voice], style=prompts.style(config.bot),
            home=self._persona(session_id, seat).home.title(),
            stance=prompts.STANCES[config.bot.stance],
        ) + prompts.room_instruction(config.bot.custom_instruction)

    # --- chat ---------------------------------------------------------------------

    async def _discuss(
        self, session_id: UUID, seat: AiSeat, phase_seq: int, round_number: int, start: float, deadline: float
    ) -> None:
        try:
            config = self._seats.config_for(session_id)
            offsets = chat_offsets(deadline - start, config.humans + config.ai, config.bot,
                                   self._persona(session_id, seat).pace, self._rng)
            for offset in offsets:
                await asyncio.sleep(max(0.0, start + offset - time.time()))
                if time.time() >= deadline - 1.2:
                    return
                await self._speak(session_id, seat, phase_seq, round_number, deadline)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("AI chat turn failed")

    async def _speak(
        self, session_id: UUID, seat: AiSeat, phase_seq: int, round_number: int, deadline: float
    ) -> None:
        if time.time() >= deadline - 1.2:
            return
        context = await self._context(session_id, round_number)
        config = self._seats.config_for(session_id)
        # Rounds of a few seconds leave no room for the usual pauses, so they shrink.
        squeeze = min(1.0, max(.4, config.chat_seconds / 15))
        budget = min(config.ai_call_timeout_seconds, deadline - time.time() - 2.0 * squeeze)
        progress = 1 - (deadline - time.time()) / config.chat_seconds
        text, meta = await self._chat_text(session_id, seat, round_number, context, budget, progress)
        if text is None:
            return
        typing = typing_delay(text, config.bot.reply_speed, self._rng, squeeze)
        if time.time() + typing > deadline - 0.3:
            log.info("AI message dropped: no time left in the phase")
            return
        await asyncio.sleep(typing)
        try:
            # Only serialize the final send, not generation or typing. Never hold
            # SeatService's lock while sleeping; MessageService acquires it itself.
            async with self._post_locks.setdefault(session_id, asyncio.Lock()):
                send_at = next_post_time(time.time(), self._last_post.get(session_id, 0),
                                         self._rng.uniform(1.15, 1.15 + 2.05 * squeeze))
                if send_at >= deadline - .3:
                    return
                await asyncio.sleep(max(0, send_at - time.time()))
                latest = await self._context(session_id, round_number)
                # A hi that was typed in time may still land a little late, as people's do.
                elapsed = config.chat_seconds - (deadline - time.time())
                greetings_open = round_number == 1 and elapsed < max(8.0, .45 * config.chat_seconds)
                if clean_chat(text, [t for _, t in latest.messages], allow_greeting=greetings_open)[0] is None:
                    return
                if GREETING.fullmatch(text) and sum(
                        bool(GREETING.fullmatch(t)) for _, t in latest.messages) >= 4:
                    return  # enough people said hi while this one was being typed
                if time.time() >= deadline - .3:
                    return
                await self._messages.submit(
                    session_id, seat.participant_id, text, phase_seq, int(time.time() * 1000), meta
                )
                self._last_post[session_id] = time.time()
        except Rejected as exc:
            log.info("AI message rejected: %s", exc.reason)

    async def _chat_text(
        self, session_id: UUID, seat: AiSeat, round_number: int, context: Context, budget: float,
        progress: float = .5,
    ) -> tuple[str | None, dict]:
        config = self._seats.config_for(session_id)
        previous = [text for _, text in context.messages]
        used = self._used_lines.setdefault(session_id, set())
        persona = self._persona(session_id, seat)
        moment = chat_moment(context.messages, seat.label, round_number, progress, self._rng,
                             duration=config.chat_seconds, round_start=context.round_start, used=used)
        if moment == "silent":
            return None, {}
        words = word_budget(config.bot, moment, self._rng)
        reason = "no_key"
        provider = self._provider_for(session_id)
        if provider is not None:
            reason = "no_time"
            if budget >= 1.0:
                try:
                    raw = await asyncio.wait_for(
                        provider.complete(
                            self._system(session_id, seat),
                            prompts.CHAT.format(
                                transcript=prompts.transcript(context.messages, seat.label),
                                round_note=prompts.round_note(round_number, context.vote1_totals),
                                own_label=seat.label,
                                moment=prompts.MOMENTS[moment], word_budget=words,
                            ),
                            max_tokens=60,
                            temperature=0.9,
                            timeout=budget,
                        ),
                        budget,
                    )
                    text, why = clean_chat(raw, previous, words, moment == "greeting")
                    if text and moment == "greeting" and not GREETING.fullmatch(text):
                        text, why = None, "expected_greeting"
                    if text and normal(text) in used and not (
                            moment == "greeting" and BARE_GREETING.fullmatch(text)):
                        text, why = None, "duplicate"
                    if text:
                        used.add(normal(text))
                        return text, {"source": "llm", "model": provider.model}
                    reason = why
                except (TimeoutError, asyncio.TimeoutError):
                    reason = "timeout"
                except ProviderError as exc:
                    reason = exc.reason
        line = pick_line(
            context.messages, seat.label, persona, config.bot, moment, words, used, self._rng,
            round_number=round_number, round_start=context.round_start,
        )
        return line, {"source": "scripted", "fallback_reason": reason}

    # --- voting -------------------------------------------------------------------

    async def _vote(
        self, session_id: UUID, seat: AiSeat, phase_seq: int, round_number: int, start: float, deadline: float
    ) -> None:
        try:
            duration = deadline - start
            await asyncio.sleep(
                max(0.0, start + self._rng.uniform(0.25 * duration, 0.75 * duration) - time.time())
            )
            context = await self._context(session_id, round_number)
            config = self._seats.config_for(session_id)
            budget = min(config.ai_call_timeout_seconds, deadline - time.time() - 1.0)
            target, meta = await self._choose(session_id, seat, round_number, context, budget)
            await self._votes.submit(
                session_id, seat.participant_id, target, phase_seq, int(time.time() * 1000), meta
            )
        except asyncio.CancelledError:
            raise
        except Rejected as exc:
            log.info("AI ballot rejected: %s", exc.reason)
        except Exception:
            log.exception("AI vote failed")

    async def _choose(
        self, session_id: UUID, seat: AiSeat, round_number: int, context: Context, budget: float
    ) -> tuple[str, dict]:
        config = self._seats.config_for(session_id)
        allow_self = config.allow_self_vote and config.bot.stance != "backs_others"
        players = self._labels(session_id)
        options = [label for label in players if allow_self or label != seat.label]
        self_note = prompts.self_vote_note(allow_self)
        reason = "no_key"
        provider = self._provider_for(session_id)
        if provider is not None:
            reason = "no_time"
            if budget >= 1.0:
                try:
                    raw = await asyncio.wait_for(
                        provider.complete(
                            self._system(session_id, seat),
                            prompts.VOTE.format(
                                transcript=prompts.transcript(context.messages, seat.label),
                                round_note=prompts.round_note(round_number, context.vote1_totals),
                                self_vote_note=self_note,
                                options=", ".join(options),
                                stance=prompts.STANCES[config.bot.stance],
                            ),
                            max_tokens=10,
                            temperature=0.3,
                            timeout=budget,
                        ),
                        budget,
                    )
                    target = parse_vote(raw, options)
                    if target:
                        return target, {"source": "llm", "model": provider.model}
                    reason = "unusable"
                except (TimeoutError, asyncio.TimeoutError):
                    reason = "timeout"
                except ProviderError as exc:
                    reason = exc.reason
        authors = [author for author, _ in context.messages]
        # A bot that named its choice in chat votes for it, so chat and ballot agree.
        said = any(mark.startswith("pref:") and mark.endswith(":" + seat.label)
                   for mark in self._used_lines.get(session_id, ()))
        target = fallback_ballot(seat.label, authors, allow_self, self._rng, players, config.bot.stance,
                                 self._persona(session_id, seat).candidate, said)
        return target, {"source": "scripted", "fallback_reason": reason}

    # --- shared -------------------------------------------------------------------

    def _labels(self, session_id: UUID) -> list[str]:
        config = self._seats.config_for(session_id)
        return [LABELS[slot] for slot in range(1, config.humans + config.ai + 1)]

    async def _context(self, session_id: UUID, round_number: int) -> Context:
        async with self._pool.connection() as c:
            cur = await c.execute(
                """
                SELECT e.payload, p.slot FROM experiment_events e
                  JOIN participants p ON p.id = e.actor_id
                 WHERE e.session_id = %s AND e.event_type = 'message' ORDER BY e.seq
                """,
                (session_id,),
            )
            rows = await cur.fetchall()
            messages = [(LABELS[r["slot"]], r["payload"]["text"]) for r in rows]
            vote1 = labelled(await ballot_totals(c, session_id, 1)) if round_number == 2 else None
        start = next((i for i, r in enumerate(rows) if r["payload"].get("round") == round_number),
                     len(rows))
        return Context(messages, vote1, start)

    async def shutdown(self) -> None:
        for tasks in self._tasks.values():
            for task in tasks:
                task.cancel()
        if self._catalog is not None:
            await self._catalog.close()
        elif self._provider is not None:
            await self._provider.close()
