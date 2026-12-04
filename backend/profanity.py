"""Blocks slurs and obscene words in player names and emails.

    is_profane(text) -> bool         display names, guest names
    is_profane_email(email) -> bool  the part before the @

Two lists, because the hard part is not blocking real names (Cassandra, Dickson,
Scunthorpe, therapist):

- STRONG words are caught anywhere, even inside other text and through
  disguises: case, accents, leetspeak (f4g, $h1t), separators (f.u.c.k) and
  stretched letters (fuuuck). They are chosen so they rarely occur inside
  ordinary words.
- WEAK words are common inside ordinary words (ass in "class", cum in
  "cucumber", rape in "grape"), so they only count as a whole word. Words are
  split on spaces, punctuation, digits and camelCase, so "BigAss" or "ass_123"
  is caught but "Cassandra" is not.

shortcut: a WEAK word glued to another in lowercase ("bigass") gets through; add
it to STRONG if one shows up. Mild words (damn, hell, crap) are allowed on purpose.
"""

from __future__ import annotations

import re
import unicodedata

STRONG = [
    # Slurs
    "nigger", "nigga", "faggot", "fagot", "tranny", "wetback", "golliwog", "towelhead",
    "raghead", "sandnigger", "kyke", "retarded",
    # Obscenities
    "fuck", "fck", "cunt", "shit", "bitch", "whore", "slut", "twat", "bastard",
    "dickhead", "cocksucker", "jizz", "dildo", "porn", "bollocks", "wanker",
    "blowjob", "handjob", "rimjob", "titties", "pussies", "hitler", "molest", "killyourself",
]

WEAK = {
    # Slurs that are also parts of ordinary words or names
    "fag", "fags", "kike", "spic", "chink", "coon", "gook", "jap", "paki", "gyp", "beaner",
    "darkie", "negro", "dyke", "retard", "nazi", "pedo", "paedo", "incel", "kys",
    # Obscenities that are also parts of ordinary words
    "fuk", "ass", "asshole", "arse", "dick", "cock", "cum", "tit", "tits", "boob", "boobs",
    "pussy", "piss", "prick", "wank", "sex", "sexy", "anal", "anus", "penis", "vagina",
    "rape", "rapist", "horny", "nude", "nudes", "milf", "douche", "bugger", "skank", "hoe",
}

# Names and words that contain a STRONG word but are fine.
ALLOWED = ["scunthorpe", "shiitake", "shitake", "kshitij", "snigger", "slutsk", "matsushita"]

LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "8": "b",
                      "@": "a", "$": "s", "!": "i", "|": "i", "+": "t"})

# Each letter may repeat ("fuuuck"), so build f+u+c+k+ for every STRONG word.
_STRONG_RE = re.compile("|".join("".join(f"{re.escape(c)}+" for c in w) for w in STRONG))


def _plain(text: str) -> str:
    """Lowercase, accents off, leetspeak decoded."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower().translate(LEET)


def _has_strong(text: str) -> bool:
    letters = re.sub(r"[^a-z]", "", _plain(text))
    for ok in ALLOWED:
        letters = letters.replace(ok, "")
    return bool(_STRONG_RE.search(letters))


def _words(text: str) -> set[str]:
    """Whole words, split on camelCase, separators and digits; each also leet-decoded."""
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    words = set()
    for chunk in re.findall(r"[^\s._\-,]+", text):
        words.add(re.sub(r"[^a-z]", "", _plain(chunk)))  # a$$ -> ass
        words.update(re.findall(r"[a-z]+", chunk.lower()))  # ass123 -> ass
    return words


def _has_weak(text: str) -> bool:
    for word in _words(text):
        if word in WEAK or word.removesuffix("s") in WEAK or word.removesuffix("es") in WEAK:
            return True
    return False


def is_profane(text: str) -> bool:
    return _has_strong(text) or _has_weak(text)


def is_profane_email(email: str) -> bool:
    # Domains are someone else's choice (sussex.ac.uk), so only the part before the @.
    return is_profane(email.rsplit("@", 1)[0].replace("+", " "))
