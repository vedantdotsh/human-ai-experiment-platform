"""Offline reading samples: python -m tests.sample_scripted (from backend).

Uses production text/timing helpers. Human lines are fixtures, not a live recording.
"""
import heapq
import random

from app.ai.scripted import Persona, VOICES, chat_moment, pick_line, word_budget
from app.ai.scheduling import chat_offsets, next_post_time, typing_delay
from app.ai.validation import GREETING, clean_chat
from app.session.config import BotSettings


def conversation(seats=3, settings=BotSettings(), seed=42, chat=60, human=None, human2=None):
    rng = random.Random(seed)
    labels = [f"Player {chr(65 + i)}" for i in range(seats)]
    bots = labels[1:] if seats == 3 else labels[1:-1]
    voices = list(VOICES)
    rng.shuffle(voices)
    personas = {label: Persona(voices[i % len(voices)], rng.uniform(.8, 1.2),
                              rng.choice([p for p in labels if p != label]))
                for i, label in enumerate(bots)}
    transcript, used, output = [], set(), []
    last_post = -10
    for round_number in (1, 2):
        base = (round_number - 1) * 80
        round_start = len(transcript)
        squeeze = min(1.0, max(.4, chat / 15))
        events, serial, busy = [], 0, {}

        def push(at, kind, author, text=""):
            nonlocal serial
            serial += 1
            heapq.heappush(events, (at, serial, kind, author, text))

        lines = human[round_number - 1] if human is not None else [
            (1.8, "hey"), (14, "so how do we pick"), (29, "maybe whoever listens"),
            (48, "b seems fine to me")] if round_number == 1 else [
            (3, "that was close"), (22, "im sticking with b"), (44, "yeah lets see")]
        for at, text in lines:
            push(base + at, "human", labels[0], text)
        if human2 is not None:
            for at, text in human2[round_number - 1]:
                push(base + at, "human", labels[-1], text)
        elif seats > 3:
            other_human = [(9, "hello"), (26, "lots of messages"), (51, "i picked d")] if round_number == 1 else [
                (9, "i wasnt expecting that"), (26, "sticking with d"), (51, "done")]
            for at, text in other_human:
                push(base + at, "human", labels[-1], text)
        for label in bots:
            for at in chat_offsets(chat, seats, settings, personas[label].pace, rng):
                push(base + at, "start", label)
        while events:
            at, _, kind, author, text = heapq.heappop(events)
            if at >= base + chat - .3:
                continue
            if kind == "human":
                transcript.append((author, text))
                output.append((round_number, at - base, author, text))
            elif kind == "start":
                if at < busy.get(author, 0):
                    push(busy[author], kind, author)
                    continue
                if at >= base + chat - 1.2:
                    continue
                moment = chat_moment(transcript, author, round_number, (at - base) / chat, rng,
                                     duration=chat, round_start=round_start, used=used)
                budget = word_budget(settings, moment, rng)
                line = pick_line(transcript, author, personas[author], settings, moment, budget, used, rng,
                                 round_number=round_number, round_start=round_start)
                if line:
                    ready = at + typing_delay(line, settings.reply_speed, rng, squeeze)
                    busy[author] = ready
                    push(ready, "send", author, line)
            else:
                ready = next_post_time(at, last_post, rng.uniform(1.15, 1.15 + 2.05 * squeeze))
                if ready > at:
                    busy[author] = ready
                    push(ready, kind, author, text)
                    continue
                greetings_open = round_number == 1 and at - base < max(8.0, .45 * chat)
                roll_call = GREETING.fullmatch(text) and sum(
                    bool(GREETING.fullmatch(t)) for _, t in transcript) >= 4
                if not roll_call and clean_chat(
                        text, [t for _, t in transcript], allow_greeting=greetings_open)[0]:
                    transcript.append((author, text))
                    output.append((round_number, at - base, author, text))
                    last_post = at
    return output


if __name__ == "__main__":
    for title, seats, settings in [
        ("3 seats, defaults", 3, BotSettings()),
        ("3 seats, chatty / polite / long", 3,
         BotSettings(talkativeness="chatty", tone="polite", message_length="long")),
        ("3 seats, plain / mixed / typos", 3,
         BotSettings(tone="plain", message_length="mixed", typos=True)),
        ("12 seats, defaults", 12, BotSettings()),
    ]:
        print(f"\n{title}")
        for rnd, at, author, text in conversation(seats, settings):
            print(f"r{rnd} {at:04.1f}s {author}: {text}")
