import random
import re
from dataclasses import dataclass

from app.ai.validation import BARE_GREETING, GREETING, IDENTITY, clean_chat, normal
from app.session.config import BotSettings


@dataclass(frozen=True)
class Persona:
    voice: str
    pace: float
    candidate: str
    home: str = "berlin"  # what the bot says when asked where it is from


VOICES = {
    "reserved": "Quiet and tentative. Often a fragment, rarely a joke. Do not hedge every line.",
    "dry": "Understated, sometimes amused. A dry aside now and then, not a joke every turn.",
    "warm": "Easygoing and slightly more sociable. Brief agreement, no praise or hosting the chat.",
    "impatient": "Blunt, a little restless. Willing to decide and move on, without being rude.",
}

# Every line is written the casual way (lower case, no apostrophes) and restyled for the
# other tones in `_tone`. Lines are grouped only by moment: length is chosen per turn from
# the word count, so a pool mixes one-word reactions, 5 to 8 word lines and full sentences.
# Most people open with a bare hi or hey, so those are weighted and may be said twice.
GREETINGS = (("hi", 5), ("hey", 5), ("hello", 4), ("hiya", 1), ("heya", 1), ("yo", 1),
             ("hey all", 1), ("hi all", 1), ("hi everyone", 1), ("hey everyone", 1),
             ("hey there", 1), ("hi there", 1))
SLANG_GREETINGS = {"heya", "yo"}

REACTIONS = {
    "reserved": (
        "maybe", "not sure", "hmm", "could be", "i guess", "still thinking", "hard to tell",
        "true", "possibly", "hm ok", "yeah maybe", "dunno yet",
        "not sure what i think yet", "hard to tell from this much", "i keep changing my mind",
        "still trying to work it out", "could go either way i think",
        "honestly still not sure who to pick",
        "i was going to say something and then lost it",
        "i think i need a bit longer to make up my mind",
        "i can sort of see it but im still not sure",
        "i keep changing my mind when someone else says something",
        "i havent really settled on anything just yet",
        "not much to go on so im mostly guessing here",
    ),
    "dry": (
        "lol", "well then", "bold", "wild", "that tracks", "sure why not", "no pressure then",
        "alright then", "classic", "great start", "ha ok", "tough crowd",
        "well this is going great", "no pressure or anything", "big decision for a small chat",
        "feels like we are all guessing", "we are really nailing this",
        "love how decisive we all are",
        "i had a plan for about three seconds there",
        "i thought picking a name would be easier than this",
        "thats one way of making a decision i suppose",
        "im putting way too much thought into this",
        "this is somehow harder than it looked a minute ago",
        "we could be here a while at this rate lol",
    ),
    "warm": (
        "same", "yeah", "fair enough", "oh ok", "i get you", "sounds fine", "yeah probably",
        "ah right", "yeah true", "makes sense", "haha yeah", "oh nice",
        "yeah kinda leaning that way too", "yeah i can see that", "that makes sense to me",
        "im fine with whatever honestly", "happy to go with the group", "yeah thats fair i think",
        "i was thinking something like that a little earlier too",
        "im happy to go along with that for now",
        "i dont mind either way at this point honestly",
        "i missed that for a second but i see what you mean",
        "yeah i think most of us are in the same spot",
        "im easy either way so whatever people want works",
    ),
    "impatient": (
        "ok", "sure", "fine by me", "works for me", "anyway", "well", "lets pick", "no idea",
        "ok so", "right then", "come on", "ok next",
        "can we just pick someone", "lets just decide and move on",
        "we are overthinking this a bit", "ok so who is it", "im ready whenever the vote opens",
        "any name works at this point",
        "im probably making this harder than it needs to be",
        "i dont think another minute will help me decide",
        "id rather pick someone now and see what happens",
        "ive read that twice and still have no idea",
        "im just waiting for the vote to open now tbh",
        "we could talk all day but its one vote in the end",
    ),
}
# Agreeing lines are wrong after a line the bot cannot really agree with.
AGREE = frozenset((
    "same", "yeah", "fair enough", "i get you", "sounds fine", "yeah probably", "yeah true",
    "makes sense", "haha yeah", "oh nice", "sure", "ok", "works for me", "fine by me",
    "that tracks", "could be", "true", "yeah maybe", "sure why not", "possibly", "maybe",
    "yeah kinda leaning that way too", "yeah i can see that", "that makes sense to me",
    "yeah thats fair i think", "i was thinking something like that a little earlier too",
    "im happy to go along with that for now", "i missed that for a second but i see what you mean",
))
WAITING = (
    "so", "right", "now what", "here we go", "hmm ok", "where to start", "no idea yet",
    "so how does this work", "anyone got a plan", "not sure where to start",
    "i was waiting for someone else to say something first",
    "i dont really know where to start with this",
    "im still figuring out what we are meant to talk about",
)
WAITING_VOICE = {
    "reserved": ("um", "not sure what to say", "ill mostly read for a bit i think"),
    "dry": ("riveting so far", "off to a flying start", "this is going to be a long minute"),
    "warm": ("ok this is fun", "so what do we think", "so what is everyone thinking so far"),
    "impatient": ("so who are we picking", "ok lets get going", "so who wants it"),
}
QUESTIONS = (
    "idk", "depends", "no clue", "no idea yet", "hard to say", "dunno", "not sure tbh",
    "honestly no idea how to call this", "your guess is as good as mine",
    "was kind of hoping someone else knew", "not sure there is a right answer",
    "hard to say without much more to go on", "i dont think any of us really know yet",
    "id only be guessing if i tried to answer that",
)
ADDRESSED = ("hm?", "yeah?", "still here", "thinking about it", "not sure yet", "me? no idea",
             "oh sorry was reading", "im here", "give me a sec")
HOMES = ("berlin", "hamburg", "munich", "cologne", "leipzig", "frankfurt", "stuttgart",
         "dresden", "vienna", "hannover")
# Small talk people make while waiting. A player who cannot answer "where are you from"
# stands out at once, so each kind has plain short answers. {me} is the bot's own label.
SMALLTALK = {
    "from": (r"\bwhere\b[^?]*\b(?:from|live|based|located)\b|\bwhere (?:r|are) (?:u|you|y'?all|we|all|everyone)\b|"
             r"\bfrom where\b|\bwhich (?:city|country)\b",
             ("{home}", "{home} hbu", "im from {home}", "{home}, you?", "near {home}", "{home} here")),
    "how": (r"\bhow (?:r|are) (?:u|you|y'?all|we all|things)\b|\bhow'?s it going\b|"
            r"\bhow(?:'?s| is) every(?:one|body)\b|\bwhat'?s up\b|\bwass?up\b|\bhow (?:u|you) doing\b",
            ("good hbu", "fine you?", "not bad", "all good", "tired lol", "good good", "ok i guess")),
    "name": (r"\bwhat(?:'?s| is) (?:ur|your) name\b|\bwho (?:r|are) (?:u|you)\b|\bur name\b",
             ("{me} apparently lol", "just {me} today", "thought we stay anonymous", "{me} lol")),
    "age": (r"\bhow old\b|\b(?:ur|your) age\b",
            ("old enough lol", "bit personal lol", "rather not say haha", "twenties")),
    "work": (r"\bwhat (?:do|r|are) (?:u|you) (?:do|study|studying|working)\b|\b(?:u|you) (?:a )?student\b|"
             r"\b(?:u|you) (?:study|work)\b",
             ("student", "still studying", "just a student", "studying, you?")),
    "ping": (r"\b(?:r|are) (?:u|you) (?:there|here|alive|awake|still)\b|\banyone (?:there|here)\b|"
             r"\bu there\b|\bsay something\b|\bwhy (?:so )?(?:quiet|silent)\b|"
             r"^(?:hello+|hey+|hi+|yo|oi)?[\s,]*player [a-t][\s?!.]*$",
             ("here", "yeah here", "im here", "sorry was reading", "yep", "still here", "here lol",
              "yes sorry")),
}
# Asked the same thing again.
SMALLTALK_AGAIN = {"from": ("{home} lol", "still {home}", "{home} as i said")}
# Somebody raised who is real. Never answer that, never agree, just move along.
BRUSHOFF = ("lol anyway", "so who are we picking then", "weird question", "anyway", "ok then",
            "lol what", "moving on", "ok whatever", "bit random", "can we get back to the vote")
CONFUSED = ("what", "huh", "hm?", "sorry what", "eh", "lost me there")
AFTERVOTE = ("huh ok", "so round two", "ok again then", "didnt expect that", "interesting",
             "here we go again", "so do we just vote the same again",
             "anyone changing their vote", "not what i expected from that vote")
# Only known topics are reused. Never copy arbitrary participant text into a bot line.
# A topic must be named outright: common words like "time" or "fair" are not topics.
TOPICS = (
    (r"\b(?:timer|clock|countdown|running out|(?:seconds|time) left|rush|rushing|hurry)\b",
     ("that timer though", "oh the timer", "its going fast",
      "i keep looking at the timer instead of reading",
      "the timer is making me forget what i was typing")),
    (r"\b(?:random|randomly|coin|dice|luck)\b",
     ("random works too", "tempted by random", "coin flip then", "could just guess",
      "the random idea is starting to sound tempting",
      "not sure my guess beats a coin flip",
      "picking at random would save a lot of typing")),
    (r"\b(?:quiet|silent|silence)\b",
     ("just reading", "still here", "taking it in",
      "i was just reading for a bit rather than typing",
      "i keep starting a message and then deleting it")),
    (r"\b(?:listen|listens|listening|interrupt)\b",
     ("listening helps", "yeah that part",
      "id pick someone who waits for the others to finish",
      "the listening thing makes sense to me actually")),
)
PREFERENCES = {
    "reserved": ("maybe {p}", "leaning {p}", "probably {p}", "{p} i think",
                 "think id go with {p}", "kind of leaning towards {p}",
                 "i think id go with {p} but im not completely sure",
                 "i keep coming back to {p} when i try to choose"),
    "dry": ("{p} gets my vote", "fine, {p}", "{p} why not", "guess its {p}",
            "going with {p} for no reason", "{p} seems as good as any",
            "ill go with {p} and hope for the best",
            "no clever reason but im picking {p}"),
    "warm": ("id go with {p}", "{p} works for me", "happy with {p}", "{p} seems alright",
             "i could see {p} doing it", "id be fine going with {p}",
             "id be happy with {p} if we are choosing now",
             "i think im going with {p} when the vote opens"),
    "impatient": ("im picking {p}", "{p} then", "lets go with {p}", "settled on {p}",
                  "im just going with {p}", "{p} and lets move on",
                  "im going with {p} so thats sorted for me",
                  "ill pick {p} when it opens and leave it there"),
}
# Round 2, after the bot already named its choice in round 1.
STICK = ("still {p}", "sticking with {p}", "{p} again", "same as before, {p}",
         "not changing, still {p}", "im sticking with {p} this time too",
         "nothing changed my mind so still {p}")
SELF = ("ill do it", "pick me then", "i can do it", "why not me", "im up for it",
        "i dont mind doing it", "happy to take it if nobody minds",
        "id be happy to do it if you want me to",
        "im up for doing it if nobody else wants to")
PICKUP = ("{p}? maybe", "{p} could work", "oh, {p}", "yeah {p} crossed my mind too",
          "someone said {p} earlier and im still thinking about that")

_PLAIN = {"im": "I'm", "dont": "don't", "id": "I'd", "ill": "I'll", "its": "it's",
          "havent": "haven't", "thats": "that's", "lets": "let's", "ive": "I've",
          "didnt": "didn't"}
_POLITE = {"im": "I am", "dont": "do not", "id": "I would", "ill": "I will", "its": "it is",
           "havent": "have not", "thats": "that is", "lets": "let's", "ive": "I have",
           "didnt": "did not"}
_NO_SLANG = {"idk": "not sure", "dunno": "not sure", "lol": "haha", "tbh": "honestly",
             "kinda": "kind of"}
_SLIPS = {"probably": "probaly", "thought": "thoguht", "actually": "acutally",
          "everyone": "evryone", "honestly": "honeslty", "still": "stil", "picking": "piking",
          "really": "realy", "think": "thikn", "with": "wiht", "about": "abuot",
          "guess": "geuss", "going": "goign", "someone": "somone", "what": "waht",
          "just": "jsut", "that": "taht", "something": "somethign", "easier": "easeir"}
_COMMON = frozenset((
    "a b c d e f g h i j k l m n o p q r s t the to of and you it is in that this we me my for "
    "on with so do be not no yes yeah ok okay who what why how when pick vote player hi hey "
    "hello lol idk maybe think sure fine then just one are was have im dont its lets go going "
    "but or if all any can will would should here there they them he she us our your about "
    "good bad well really very too also now still again someone anyone everyone nobody says "
    "said say want know like see get got agree same true right yep nope nah sorry thanks "
    "please wait first last next round time chat people guys best person decision maker "
    "choose choice random seems sounds makes sense honestly actually probably guess idea "
    "up out at as by from more most than did does done has had am been were"
).split())
_ASKS = re.compile(
    r"^(?:(?:ok )?so |and |but |ok |wait )?(?:how|who|what|why|which|when|anyone|anybody|"
    r"should|do we|does|are we|is it|can we)\b", re.I)


def _name(label: str, tone: str) -> str:
    """How a line refers to a player. A bare "a" or "i" would read as an ordinary word."""
    letter = label[-1]
    if tone == "polite" or letter in "AI":
        return ("player " if tone == "casual" else "Player ") + (
            letter.lower() if tone == "casual" else letter)
    return letter.lower() if tone == "casual" else letter


def _tone(line: str, tone: str) -> str:
    if tone == "casual":
        return line
    for short, full in ((_PLAIN if tone == "plain" else _POLITE) | _NO_SLANG).items():
        line = re.sub(rf"\b{short}\b", full, line)
    line = re.sub(r"\bi\b", "I", line)
    line = re.sub(r"([?.!]\s+)([a-z])", lambda m: m[1] + m[2].upper(), line)
    return line[0].upper() + line[1:]


def _mentions(text: str):
    """Players a line nominates. Bare a and i only count when written as "player a"."""
    pattern = (r"\bplayer ([a-t])\b|"
               r"\b(?:pick|picking|vote for|voting for|leaning|go with|going with|"
               r"sticking with|for|maybe|probably|still) ([b-hj-t])\b|"
               r"\b([b-hj-t]) (?:seems|sounds|works|then|gets|again|i think)\b")
    for match in re.finditer(pattern, text, re.I):
        yield "Player " + (match[1] or match[2] or match[3]).upper()


def _odd(text: str) -> bool:
    """Keyboard mash or another language: nothing a player could smoothly agree with."""
    words = re.findall(r"[a-z']+", text.lower())
    letters = sum(c.isalpha() for c in text)
    if letters >= 6 and sum(ord(c) > 127 for c in text if c.isalpha()) > .3 * letters:
        return True
    if any(len(w) >= 7 and sum(c in "aeiouy" for c in w) <= 1 for w in words):
        return True
    return len(words) >= 4 and not any(w in _COMMON for w in words)


_PICK_ASK = re.compile(r"\b(?:vot\w*|pick\w*|choos\w*|choice|decision maker)\b", re.I)


def _named(text: str) -> set[str]:
    """Players a line speaks to or about by label."""
    named = {"Player " + m.upper() for m in re.findall(r"\bplayer ([a-t])\b", text, re.I)}
    direct = re.match(r"^(?:hey |ok |so )?([b-hj-t])(?:[,:]| (?:what|you|are|do|who|any|where|how)\b)",
                      text, re.I)
    if direct:
        named.add("Player " + direct[1].upper())
    return named


def _intent(text: str) -> str | None:
    return next((kind for kind, (pattern, _) in SMALLTALK.items() if re.search(pattern, text, re.I)),
                None)


def _smalltalk(others, own_label: str, used):
    """Small talk in the last three lines that this bot should still answer: (kind, key)."""
    for _, text in reversed(others[-3:]):
        kind = _intent(text)
        if kind is None or IDENTITY.search(text):
            continue
        named = _named(text)
        if named and own_label not in named:
            continue
        key = f"st:{kind}:{normal(text)}"
        if f"{key}:{own_label}" in used:
            continue
        # Asked to the room, a couple of answers are enough. Asked by name, always answer.
        if not named and sum(1 for mark in used if mark.startswith(key + ":")) >= 2:
            continue
        return kind, key
    return None


def reply_chance(text: str, own_label: str, bots: int) -> float:
    """How likely a bot answers a new line right away instead of at its next planned turn."""
    named = _named(text)
    if own_label in named:
        return 1.0
    if named:
        return 0.0
    if _intent(text):
        return min(1.0, 1.5 / bots)
    if "?" in text or (len(text.split()) >= 3 and _ASKS.search(text)):
        return min(.7, 1.0 / bots)
    return 0.0


def _question(others, own_label: str):
    """The newest open question in the last two lines: (key, addressed to this bot or None)."""
    for _, text in reversed(others[-2:]):
        named = _named(text)
        asks = "?" in text or (len(text.split()) >= 3 and _ASKS.search(text))
        if not asks:
            # "player b you pick" speaks to B without a "?"; "i think player b is fine" does not.
            own = re.escape(own_label)
            if not re.search(rf"^(?:hey |ok |so |and )?{own}\b|\b{own}[\s!.]*$", text, re.I):
                continue
        return normal(text), (own_label in named if named else None)
    return None


def chat_moment(messages, own_label, round_number, progress, rng, *, duration: float = 60.0,
                round_start: int = 0, used=frozenset()) -> str:
    """What kind of line fits now. Only this round's lines are live conversation."""
    current = messages[round_start:]
    others = [(a, t) for a, t in current[-10:] if a != own_label]
    if (round_number == 1 and progress * duration < max(4.5, .28 * duration)
            and not any(a == own_label for a, _ in messages)
            and all(GREETING.fullmatch(t) for _, t in current[-8:])):
        # The first couple of people say hi. After that fewer bother, so no roll call.
        said = sum(bool(GREETING.fullmatch(t)) for _, t in current)
        if rng.random() < (1 if said < 2 else {2: .6, 3: .35, 4: .15}.get(said, 0)):
            return "greeting"
    if others and current[-1][0] != own_label:
        last = others[-1][1]
        if IDENTITY.search(last):
            roll = rng.random()
            if roll < .75:
                return "brushoff" if roll < .55 else "silent"
        elif _odd(last) and "odd:" + normal(last) not in used:
            roll = rng.random()
            if roll < .6:
                return "confused" if roll < .35 else "silent"
    probed = any(IDENTITY.search(t) for _, t in others[-3:])
    if _smalltalk(others, own_label, used):
        return "smalltalk"
    question = None if probed else _question(others, own_label)
    if question and question[1] and f"qa:{question[0]}:{own_label}" not in used:
        # Asked by name: answer before anything else, with a pick if that was the question.
        if not any(_PICK_ASK.search(t) for _, t in others[-2:]):
            return "addressed"
        if f"pref:{round_number}:{own_label}" not in used:
            return "preference"  # otherwise it has already said who it picks
    if (round_number == 2 and progress < .35 and "after:" + own_label not in used
            and not any(a == own_label for a, _ in current) and rng.random() < .5):
        return "aftervote"
    if progress > .64 and f"pref:{round_number}:{own_label}" not in used and rng.random() < .55:
        return "preference"
    if not others or all(GREETING.fullmatch(t) for _, t in others):
        return "waiting"
    if question:
        key, to_me = question
        answered = sum(1 for mark in used if mark.startswith(f"qa:{key}:"))
        if f"qa:{key}:{own_label}" not in used:
            if to_me is None and answered < 2 and rng.random() < .45:
                return "question"
    return "pickup" if rng.random() < .5 else "reaction"


def word_budget(settings: BotSettings, moment: str, rng: random.Random) -> int:
    if moment == "greeting":
        return 3
    if moment in ("brushoff", "confused", "addressed", "smalltalk"):
        return 6
    budgets, weights = {
        "short": ([2, 3, 4, 5, 7], [2, 3, 4, 3, 1]),
        "mixed": ([3, 5, 8, 12], [2, 3, 4, 2]),
        "long": ([5, 9, 13, 16], [1, 2, 4, 4]),
    }[settings.message_length]
    return rng.choices(budgets, weights=weights, k=1)[0]


def _slip(line: str, rng: random.Random) -> str:
    """One small typing slip in a longer line: a known common slip, else two swapped letters."""
    words = line.split()
    spots = [i for i, w in enumerate(words)
             if w.isalpha() and w.lower() != "player" and (w.lower() in _SLIPS or len(w) >= 6)]
    if len(words) < 2 or not spots:
        return line
    i = rng.choice(spots)
    word = words[i]
    if word.lower() in _SLIPS:
        slipped = _SLIPS[word.lower()]
        words[i] = slipped.capitalize() if word[0].isupper() else slipped
    else:
        k = rng.randrange(2, len(word) - 2)
        words[i] = word[:k] + word[k + 1] + word[k] + word[k + 2:]
    return " ".join(words)


def pick_line(messages, own_label: str, persona: Persona, settings: BotSettings,
              moment: str, budget: int, used: set[str], rng: random.Random, *,
              round_number: int = 1, round_start: int = 0) -> str | None:
    """Reserve a fresh line now, including concurrent turns still being typed.

    Exhausting suitable lines means silence, never recycling a line or padding it.
    `used` lasts the whole run, across rounds and admin restarts. Besides lines it holds
    marks such as "pref:1:Player B", so a bot names its choice once per round.
    """
    if moment == "silent":
        return None
    tone = settings.tone
    p = _name(persona.candidate, tone)
    current = messages[round_start:]
    others = [(a, t) for a, t in current[-10:] if a != own_label]
    marks: list[str] = []
    avoid: frozenset[str] = frozenset()
    if others:
        named = set(_mentions(others[-1][1]))
        asked = "?" in others[-1][1] or _ASKS.search(others[-1][1])
        if (asked or (named and persona.candidate not in named) or _odd(others[-1][1])
                or any(IDENTITY.search(t) for _, t in others[-3:])):
            avoid = AGREE
    weights = None
    if moment == "greeting":
        pool = [g for g, _ in GREETINGS if tone == "casual" or g not in SLANG_GREETINGS]
        weights = dict(GREETINGS)
    elif moment == "waiting":
        pool = WAITING + WAITING_VOICE[persona.voice]
    elif moment in ("question", "addressed"):
        pool = QUESTIONS if moment == "question" else ADDRESSED
        question = _question(others, own_label)
        if question:
            marks.append(f"qa:{question[0]}:{own_label}")
    elif moment == "smalltalk":
        talk = _smalltalk(others, own_label, used)
        if talk is None:
            return None
        kind, key = talk
        again = f"told:{kind}:{own_label}" in used
        pool = SMALLTALK_AGAIN.get(kind, SMALLTALK[kind][1]) if again else SMALLTALK[kind][1]
        home = persona.home if tone == "casual" else persona.home.title()
        pool = tuple(line.replace("{home}", home).replace("{me}", _name(own_label, "polite").lower()
                                                           if tone == "casual" else own_label)
                     for line in pool)
        marks += [f"{key}:{own_label}", f"told:{kind}:{own_label}"]
        avoid = frozenset()
    elif moment == "brushoff":
        pool = BRUSHOFF
    elif moment == "confused":
        pool = CONFUSED
        if others:
            marks.append("odd:" + normal(others[-1][1]))
    elif moment == "aftervote":
        pool = AFTERVOTE
        marks.append("after:" + own_label)
    elif moment == "preference":
        marks.append(f"pref:{round_number}:{own_label}")
        if settings.stance == "pushes_self":
            pool = SELF
        elif round_number == 2 and f"pref:1:{own_label}" in used:
            pool = STICK
        else:
            pool = PREFERENCES[persona.voice]
    else:
        pool = REACTIONS[persona.voice]
        if moment == "pickup":
            heard = [t for _, t in others[-6:]]
            topics = [(pattern, lines) for pattern, lines in TOPICS
                      if "topic:" + pattern not in used
                      and any(re.search(pattern, t, re.I) for t in heard)]
            undecided = not any(mark.endswith(":" + own_label) and mark.startswith("pref:")
                                for mark in used)
            if topics:
                pattern, pool = rng.choice(topics)
                marks.append("topic:" + pattern)
            elif (undecided and settings.stance != "pushes_self"
                  and f"candidate:{own_label}" not in used
                  and any(persona.candidate in set(_mentions(t)) for t in heard)):
                pool = PICKUP
                marks.append(f"candidate:{own_label}")

    previous = [text for _, text in messages]
    bare_taken = all(g in used for g in ("hi", "hey", "hello"))
    options, chances = [], []
    for raw in pool:
        if raw in avoid:
            continue
        line = _tone(raw.replace("{p}", p), tone)
        size = len(line.split())
        repeatable = moment == "greeting" and bare_taken and BARE_GREETING.fullmatch(line)
        if (normal(line) in used and not repeatable) or clean_chat(
                line, previous, budget, moment == "greeting")[0] is None:
            continue
        options.append(line)
        # A larger budget asks for a line that uses it, not the shortest one that fits.
        chances.append(weights[raw] if weights else
                       .02 + min(1, size / min(budget, 11)) ** 3 if budget >= 6 else 1)
    if not options:
        return None
    line = rng.choices(options, weights=chances, k=1)[0]
    used.add(normal(line))
    used.update(marks)
    if settings.typos and moment != "greeting" and rng.random() < .1:
        slipped = _slip(line, rng)
        if normal(slipped) not in used and clean_chat(slipped, previous, budget)[0]:
            line = slipped
            used.add(normal(line))
    return line


def fallback_ballot(own_label: str, message_authors: list[str], allow_self_vote: bool,
                    rng: random.Random, players: list[str], stance: str = "neutral",
                    candidate: str | None = None, committed: bool = False) -> str:
    """`candidate` is who the bot leans to. Once it said so in chat it votes that way."""
    labels = [label for label in players if allow_self_vote or label != own_label]
    if stance == "pushes_self" and allow_self_vote:
        return own_label
    if stance == "backs_others":
        labels = [label for label in labels if label != own_label]
    if committed and candidate in labels:
        return candidate
    weights = [(1 + message_authors.count(label)) * (3 if label == candidate else 1)
               for label in labels]
    return rng.choices(labels, weights=weights, k=1)[0]
