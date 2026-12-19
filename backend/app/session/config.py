from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

MAX_HUMANS = 10
MAX_AI = 10
MIN_SEATS = 3
KEYS = {
    "humans",
    "ai",
    "chat_seconds",
    "vote_seconds",
    "start_delay_min_seconds",
    "start_delay_max_seconds",
    "waiting_grace_seconds",
    "allow_self_vote",
    "ai_model",
    "ai_call_timeout_seconds",
    "bot",
    "ai_models",
}


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class BotSettings:
    talkativeness: str = "normal"
    tone: str = "casual"
    message_length: str = "short"
    reply_speed: str = "normal"
    typos: bool = False
    stance: str = "neutral"
    custom_instruction: str = ""
    # "" uses the server default model, "scripted" uses no model, else a model id.
    model: str = ""

    def __post_init__(self) -> None:
        for key, allowed in (
            ("talkativeness", ("quiet", "normal", "chatty")),
            ("tone", ("casual", "plain", "polite")),
            ("message_length", ("short", "mixed", "long")),
            ("reply_speed", ("slow", "normal", "fast")),
            ("stance", ("neutral", "pushes_self", "backs_others")),
        ):
            if getattr(self, key) not in allowed:
                raise ConfigError(f"bot.{key} must be one of: {', '.join(allowed)}")
        if type(self.typos) is not bool:
            raise ConfigError("bot.typos must be true or false")
        if not isinstance(self.model, str) or len(self.model) > 100 or not self.model.isprintable():
            raise ConfigError("bot.model must be a model name")
        instruction = self.custom_instruction
        if not isinstance(instruction, str) or len(instruction) > 300:
            raise ConfigError("bot.custom_instruction must be text of at most 300 characters")
        try:
            instruction.encode("utf-8")
        except UnicodeEncodeError:
            raise ConfigError("bot.custom_instruction must contain valid Unicode") from None
        if any((ord(ch) < 32 and ch not in "\n\t") or 127 <= ord(ch) <= 159 for ch in instruction):
            raise ConfigError("bot.custom_instruction cannot contain control characters")

    @classmethod
    def from_dict(cls, raw: dict) -> "BotSettings":
        if not isinstance(raw, dict):
            raise ConfigError("bot must be an object")
        if isinstance(raw.get("custom_instruction"), str):
            # Text typed on Windows arrives with \r\n line ends.
            raw = raw | {"custom_instruction": raw["custom_instruction"].replace("\r\n", "\n").replace("\r", "\n")}
        unknown = set(raw) - cls.__dataclass_fields__.keys()
        if unknown:
            raise ConfigError(f"Unknown bot settings: {', '.join(sorted(unknown))}")
        return cls(**raw)

    def snapshot(self) -> dict:
        return asdict(self)


def check_room_settings(humans: int, ai: int, chat_seconds: int, vote_seconds: int) -> None:
    for name, value, minimum, maximum in (
        ("humans", humans, 1, MAX_HUMANS),
        ("ai", ai, 0, MAX_AI),
        ("chat_seconds", chat_seconds, 5, 600),
        ("vote_seconds", vote_seconds, 5, 300),
    ):
        if type(value) is not int or not minimum <= value <= maximum:
            raise ConfigError(f"{name} must be an integer from {minimum} to {maximum}")
    if humans + ai < MIN_SEATS:
        raise ConfigError(f"A room needs at least {MIN_SEATS} seats")


@dataclass(frozen=True)
class Config:
    humans: int
    ai: int
    chat_seconds: int
    vote_seconds: int
    start_delay_min_seconds: int
    start_delay_max_seconds: int
    waiting_grace_seconds: int
    allow_self_vote: bool
    ai_model: str
    ai_call_timeout_seconds: int
    bot: BotSettings = BotSettings()
    # Models an admin may choose per room: ({"id", "label", "provider"}, ...).
    ai_models: tuple = ()

    def snapshot(self) -> dict:
        snapshot = asdict(self)
        del snapshot["ai_models"]  # server setup, not part of a run
        return snapshot


def _models(raw: dict, default: str) -> tuple:
    from app.ai.provider import PROVIDERS

    entries = raw.get("ai_models") or []
    if not isinstance(entries, list):
        raise ConfigError("config: 'ai_models' must be a list")
    models = []
    for entry in entries:
        if (not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"].strip()
                or entry.get("provider") not in PROVIDERS):
            raise ConfigError(
                f"config: each ai_models entry needs an id and a provider from {sorted(PROVIDERS)}")
        models.append({"id": entry["id"].strip(), "label": str(entry.get("label") or entry["id"]),
                       "provider": entry["provider"]})
    if default not in {m["id"] for m in models}:
        models.insert(0, {"id": default, "label": default, "provider": "mistral"})
    return tuple(models)


def _int(raw: dict, key: str, minimum: int) -> int:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ConfigError(f"config: '{key}' must be an integer >= {minimum}")
    return value


def _bool(raw: dict, key: str) -> bool:
    value = raw.get(key)
    if not isinstance(value, bool):
        raise ConfigError(f"config: '{key}' must be true or false")
    return value


def _str(raw: dict, key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"config: '{key}' must be a non-empty string")
    return value.strip()


def load_config(path: str) -> Config:
    try:
        raw = yaml.safe_load(Path(path).read_text())
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"config: cannot read {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("config: expected a YAML mapping")
    unknown = set(raw) - KEYS
    if unknown:
        raise ConfigError(f"config: unknown keys {sorted(unknown)}")
    config = Config(
        humans=_int(raw, "humans", 1),
        ai=_int(raw, "ai", 0),
        chat_seconds=_int(raw, "chat_seconds", 1),
        vote_seconds=_int(raw, "vote_seconds", 1),
        start_delay_min_seconds=_int(raw, "start_delay_min_seconds", 0),
        start_delay_max_seconds=_int(raw, "start_delay_max_seconds", 0),
        waiting_grace_seconds=_int(raw, "waiting_grace_seconds", 1),
        allow_self_vote=_bool(raw, "allow_self_vote"),
        ai_model=_str(raw, "ai_model"),
        ai_call_timeout_seconds=_int(raw, "ai_call_timeout_seconds", 1),
        bot=BotSettings.from_dict(raw.get("bot", {})),
        ai_models=_models(raw, _str(raw, "ai_model")),
    )
    if config.start_delay_max_seconds < config.start_delay_min_seconds:
        raise ConfigError("config: start_delay_max_seconds must be >= start_delay_min_seconds")
    check_room_settings(config.humans, config.ai, config.chat_seconds, config.vote_seconds)
    return config
