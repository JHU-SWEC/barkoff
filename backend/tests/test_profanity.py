import pytest

from profanity import is_profane, is_profane_email

BLOCKED = [
    "fuck", "FUCK", "f u c k", "f.u.c.k", "fuuuuck", "fuckface", "MotherFucker",
    "sh1t", "$hit", "bullsh1t", "Bitch99", "c u n t", "nigger", "N1GG3R",
    "niggaaa", "f4ggot", "faggot", "tranny", "wetback", "dickhead", "a$$", "BigAss", "ass_123",
    "dick", "Dicks", "cum", "spic", "chink", "kike", "retard", "rapist", "the rapist",
    "pornstar", "fùck", "kys", "kill yourself", "Hitler", "pedo",
]

ALLOWED = [
    "Cassandra", "Dickson", "Scunthorpe", "Matsushita", "therapist", "raccoon", "Spice Girl",
    "Hancock", "Sussex", "assassin", "class act", "grape", "cucumber", "Shiitake",
    "Kshitij", "Fukuda", "analyst", "Uranus", "Good Boy", "Porch Alarm", "Niger", "Hello",
    "Barkley", "snigger", "Pakistan", "Japan", "Bassett", "Titus",
]


@pytest.mark.parametrize("name", BLOCKED)
def test_blocks(name):
    assert is_profane(name)


@pytest.mark.parametrize("name", ALLOWED)
def test_allows(name):
    assert not is_profane(name)


def test_email_checks_only_the_name_part():
    assert is_profane_email("fuck.you@example.com")
    assert is_profane_email("big_ass+barks@example.com")
    assert not is_profane_email("cassandra@sussex.ac.uk")
    assert not is_profane_email("dickson@example.com")
