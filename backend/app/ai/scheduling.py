import random

from app.session.config import BotSettings


def chat_offsets(duration: float, seat_count: int, settings: BotSettings,
                 pace: float, rng: random.Random) -> list[float]:
    """Independent, uneven turns; large rooms and quiet voices spend more time reading."""
    if duration < 4:
        return []
    rate = {"quiet": 1.4, "normal": 3.5, "chatty": 6.5}[settings.talkativeness]
    expected = rate * (duration / 60) ** .65 * (3 / seat_count) ** .7 * pace
    count = min(16, int(expected) + int(rng.random() < expected % 1))
    if count and rng.random() < .12:
        count -= 1
    short = duration < 20
    if short and seat_count <= 4 and settings.talkativeness != "quiet":
        count = max(count, 1)  # a room of three should not sit silent through a short round
    if not count:
        return []
    last = duration - (2 if duration >= 15 else max(1.0, duration * .15))
    latest_first = min(last, 6 + seat_count * .65)
    if short:
        latest_first = min(latest_first, max(1.5, duration * .3))
    first = rng.uniform(1.2 if duration >= 15 else .6, latest_first)
    if count == 1 and rng.random() < .35:
        first = rng.uniform(first, last)
    offsets = [first] + sorted(rng.uniform(first, last) for _ in range(count - 1))
    return [t for i, t in enumerate(offsets) if i == 0 or t - offsets[i - 1] >= 2.5]


def typing_delay(text: str, speed: str, rng: random.Random, squeeze: float = 1.0) -> float:
    """`squeeze` below 1 shortens the pause in rounds that only last a few seconds."""
    scale = {"slow": 1.55, "normal": 1.0, "fast": .68}[speed] * squeeze
    return max(1.2 * squeeze, (rng.uniform(.8, 2.1) + len(text) * rng.uniform(.035, .085)) * scale)


def next_post_time(now: float, last_post: float, gap: float = 1.15) -> float:
    return max(now, last_post + max(1.15, gap))
