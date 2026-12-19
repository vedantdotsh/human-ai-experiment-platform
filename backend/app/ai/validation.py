import re

MAX_CHARS = 240
MAX_WORDS = 18

# Reject identity discussion even when it is a denial or a claim about someone else.
# Chat is untrusted: the prompt and any custom instruction cannot bypass this gate.
IDENTITY = re.compile(
    r"\b(?:ais?|a\.i\.?|artificial|bots?|chatbots?|robots?|llms?|humans?|non-?human|"
    r"language models?|chatgpt|gpt|mistral|claude|openai|gemini|anthropic|llama|neural|"
    r"npcs?|turing|programs?|programmed|programming|algorithms?|automated|"
    r"software|machines?|computers?|code|scripts?|scripted|synthetic|prompts?|"
    r"simulated|simulation|silicon|training data|system instructions?|api key|"
    r"real (?:person|people|player)|not (?:a )?(?:real|person)|fellow (?:person|people)|"
    r"made of (?:code|flesh)|flesh and blood|computer generated)\b",
    re.I,
)
ASSISTANT = re.compile(
    r"\b(?:great (?:point|question)|good point|thanks? (?:you )?for|thank you|"
    r"on the (?:one|other) hand|to summarize|in summary|as an? assistant|"
    r"happy to help|how can i (?:help|assist)|let.s (?:focus|delve|explore)|"
    r"valid point|insightful|thoughtful (?:point|question)|certainly)\b", re.I,
)
# Checking in on the room is host talk. Asking how the group is deciding is not.
SMALLTALK = re.compile(
    r"\bhow(?: are (?:you|things)\b| you doing\b|"
    r"(?: is|.?s) every(?:one|body)(?: doing| going| today)?\s*[?!.]*$)", re.I,
)
# A whole-line greeting. "hey wait what about b" is an ordinary line, not a greeting.
GREETING = re.compile(
    r"^(?:hi|hey|hello|hiya|heya|greetings|yo)(?:\s+(?:all|everyone|everybody|there|guys|hey))?[!.? ]*$",
    re.I,
)
BARE_GREETING = re.compile(r"^(?:hi|hey|hello)[!. ]*$", re.I)
LABEL = re.compile(r"\bPlayer ([A-T])\b")
_PREFIX = re.compile(r"^\s*(?:\*\*)?Player [A-T](?:\s*\(you\))?(?:\*\*)?\s*[:\-]\s*", re.I)


def normal(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", " ".join(text.lower().split())).strip()


def is_repeat(text: str, previous: list[str], allow_greeting: bool = True) -> bool:
    """A line already in the chat. Several people may say a bare hi, just not back to back."""
    key = normal(text)
    if key not in {normal(p) for p in previous}:
        return False
    if allow_greeting and BARE_GREETING.fullmatch(text):
        return normal(previous[-1]) == key
    return True


def clean_chat(raw: str, previous: list[str], max_words: int = MAX_WORDS,
               allow_greeting: bool = True) -> tuple[str | None, str]:
    if not isinstance(raw, str):
        return None, "unusable"
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if len(lines) > 1:
        return None, "multiline"
    text = _PREFIX.sub("", lines[0] if lines else "").strip().strip("\"'`“”")
    if not text:
        return None, "empty"
    if IDENTITY.search(text):
        return None, "identity"
    if ASSISTANT.search(text) or SMALLTALK.search(text) or any(c in text for c in ";—–"):
        return None, "assistant_style"
    if not allow_greeting and GREETING.fullmatch(text):
        return None, "late_greeting"
    if len(text) > MAX_CHARS or len(text.split()) > min(max_words, MAX_WORDS):
        return None, "too_long"
    if is_repeat(text, previous, allow_greeting):
        return None, "duplicate"
    return text, "ok"


def parse_vote(raw: str, allowed: list[str]) -> str | None:
    """Exactly one distinct player must be named, and the voter must be allowed to pick it."""
    if not isinstance(raw, str):
        return None
    named = {f"Player {m}" for m in LABEL.findall(raw)}
    if len(named) != 1:
        return None
    choice = named.pop()
    return choice if choice in allowed else None
