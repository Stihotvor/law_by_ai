"""Articles that a question names by number, such as ``art. 118 KC`` (PL, EN, UK).
Strict on purpose: showing the article of a wrong law is worse than showing none.
"""

# ruff: noqa: RUF001  # Cyrillic letters and dashes are meant

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

__all__ = ["NamedArticle", "named_articles"]

_I: Final = re.IGNORECASE

_ARTICLE: Final = re.compile(r"(?<!\w)(?:art\.|art(?!\w)|artyku\w+|article|стат\w+|ст\.) ?", _I)
# A whole number only: whatever could continue it makes the reference unreadable.
_NUMBER: Final = re.compile(
    r"(\d{1,5}[a-z]{0,4})(\^\d{1,3}|[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3})?"
    r"(?![\w^⁰¹²³⁴⁵⁶⁷⁸⁹(]|[-–./]\d| (?![iowz]\b)[a-z](?![\w.])| ze zn)",
    _I,
)
_POWERS: Final = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")

# Codes a question may name, by ELI id. _ends_name refuses the words of a longer name.
_CODES: Final[tuple[tuple[str, str], ...]] = (
    (
        "DU/1964/296",
        r"kpc|k\. ?p\. ?c\.?|kodeks\w* postępowania cywilnego"
        r"|code of civil procedure|civil procedure code"
        r"|цивільн\w+ процесуальн\w+ кодекс\w*|цпк",
    ),
    (
        "DU/1997/555",
        r"kpk|k\. ?p\. ?k\.?|kodeks\w* postępowania karnego"
        r"|code of criminal procedure|criminal procedure code",
    ),
    (
        "DU/1960/168",
        r"kpa|k\. ?p\. ?a\.?|kodeks\w* postępowania administracyjnego"
        r"|code of administrative procedure|administrative procedure code",
    ),
    (
        "DU/1964/59",
        r"kro|k\. ?r\. ?o\.?|kodeks\w* rodzinn\w+ i opiekuńcz\w+"
        r"|family and guardianship code|family code|сімейн\w+ кодекс\w*",
    ),
    (
        "DU/1964/93",
        r"kc|k\. ?c\.?|kodeks\w* cywiln\w+|civil code|цивільн\w+ кодекс\w*",
    ),
    (
        "DU/1997/553",
        r"kk|k\. ?k\.?|kodeks\w* karn\w+|criminal code|penal code"
        r"|кримінальн\w+ кодекс\w*",
    ),
    (
        "DU/1974/141",
        r"kp|k\. ?p\.?|kodeks\w* pracy|labou?r code"
        r"|кодекс\w* (?:законів про )?прац\w+|трудов\w+ кодекс\w*",
    ),
    ("DU/1997/926", r"ordynacj\w+ podatkow\w+|tax ordinance"),
    ("DU/1997/483", r"konstytucj\w+|constitution|конституці\w+"),
    # Nouns in their real case forms only: "законопроект" (a bill) is not "закон".
    (
        "DU/1991/350",
        r"ustaw(?:a|y|ie|ę|ą) (?:o )?pit"
        r"|ustaw(?:a|y|ie|ę|ą) o podatku dochodowym od osób fizycznych"
        r"|updof|u\.p\.d\.o\.f\.?"
        r"|pit (?:act|law)|(?:act|law) on (?:pit|personal income tax)"
        r"|personal income tax (?:act|law)"
        r"|закон(?:у|і|ом)?(?: польщі)? про (?:пдфо|податок на доходи фізичних осіб)",
    ),
    (
        "DU/2013/1650",
        r"ustaw(?:a|y|ie|ę|ą) o cudzoziemcach"
        r"|(?:act|law) on foreigners|foreigners act"
        r"|закон(?:у|і|ом)?(?: польщі)? про іноземців",
    ),
    (
        "DU/2010/1700",
        r"ustaw(?:a|y|ie|ę|ą) o (?:równym traktowaniu"
        r"|wdrożeniu niektórych przepisów unii europejskiej w zakresie równego traktowania)"
        r"|equal treatment act|act on equal treatment"
        r"|закон(?:у|і|ом)?(?: польщі)? про рівне (?:ставлення|поводження)",
    ),
)
# Titles made of ordinary words, which a longer title or an amending act also holds.
_TITLED: Final = frozenset({"DU/1991/350", "DU/2013/1650", "DU/2010/1700"})
_AND: Final = frozenset({"i", "oraz", "and", "та", "і"})
_NAME: Final = "|".join(f"(?P<law{n}>{names})" for n, (_, names) in enumerate(_CODES))
# Between the number and the name: a paragraph or point, more numbers of a list, "of the".
_AFTER_NUMBER: Final = re.compile(
    r"(?: ?(?:§|ust\.|pkt|para(?:graph)?\.?|ч\.|п\.) ?\d+[a-z]?)*"
    r"(?: ?(?:,|i|oraz|and|та|і) ?\d+[a-z]?(?!\w))*"
    r" ?(?:, ?)?(?:(?:of|in|under|z|w) )?(?:the )?(?:(?:polish|polsk\w+|польськ\w+) )?",
    _I,
)
_LAW_AFTER: Final = re.compile(rf"(?:{_NAME})(?!\w)", _I)
_LAW_BEFORE: Final = re.compile(rf"(?<![\w.])(?:{_NAME}) ?(?:[,:] ?)?$", _I)
_WORD: Final = re.compile(r"[^\W\d_]+(?:['’ʼ][^\W\d_]+)*")
# Words that name no act. A question with any other word needs the law named.
_NEUTRAL: Final = frozenset(
    """
    a about what whats does do is are say says said show me give please text wording of the
    in under read reads open find tell how
    co mówi mówią stanowi brzmi brzmiał brzmiało treść pokaż proszę jest jaka jaki jak o w
    czym podaj otwórz znajdź według
    що каже говорить покажи дай будь ласка текст зміст про яка який як у в за відкрий знайди
    """.split()  # noqa: SIM905
)
# Words that may come right after a name, or after the number when the name is before it.
# Any other word there may make it another act: "KC Ukrainy", "k.k. skarbowy", "KC z 1950".
_FOLLOW: Final = frozenset(
    """
    what whats does do is are say says said show give please text and
    co mówi mówią stanowi brzmi brzmiał brzmiało treść pokaż proszę jest jaka jaki jak czy
    i oraz
    що каже говорить покажи текст зміст яка який як та і
    """.split()  # noqa: SIM905
)
# Poland, after the name of a code.
_POLAND: Final = re.compile(r"\W*(?:of )?(?:poland|polski|polska|польщі)(?!\w)", _I)
_NEXT: Final = re.compile(r"[\W_]*([^\W_]*)")
_PARAGRAPH: Final = re.compile(r"(?: ?(?:§|ust\.|pkt|para(?:graph)?\.?|ч\.|п\.) ?\d+[a-z]?)*", _I)


@dataclass(frozen=True)
class NamedArticle:
    """``law_key`` is ``None`` when the question names no law for the article."""

    law_key: str | None
    article: str


def _key(match: re.Match[str]) -> str:
    return next(key for n, (key, _) in enumerate(_CODES) if match.group(f"law{n}"))


def _neutral(text: str) -> bool:
    return all(word.lower() in _NEUTRAL for word in _WORD.findall(text))


def _opens_name(text: str, key: str) -> bool:
    """Whether the words before a name that stands before its number leave it certain."""
    words = [word.lower() for word in _WORD.findall(text)]
    if key not in _TITLED:
        return not words or words[-1] in _NEUTRAL
    # "Act amending the ...", "the 1997 ...": any word or number may make it another act.
    return all(w in _NEUTRAL or w in _AND for w in words) and not any(c.isdigit() for c in text)


def _ends_name(question: str, position: int, key: str | None = None) -> bool:
    """Whether nothing at *position* continues a name: the end, another article or a safe word.

    After the title of the law *key*, "and" may go on with the title ("foreigners and
    stateless persons"), so only another article may follow it.
    """
    if poland := _POLAND.match(question, position):
        position = poland.end()
    following = _NEXT.match(question, position)
    word = following.group(1) if following else ""
    titled_and = key in _TITLED and word.lower() in _AND
    if following is not None and titled_and:
        following = _NEXT.match(question, following.end())
        # With its number: "статус" starts like "стаття" and may go on with the title.
        article = following and _ARTICLE.match(question, following.start(1))
        return bool(article) and _NUMBER.match(question, article.end()) is not None
    if not word or word.lower() in _FOLLOW:
        return True
    return following is not None and _ARTICLE.match(question, following.start(1)) is not None


def _opens_next(question: str, start: int, law: re.Match[str]) -> bool:
    """Whether the name after a number belongs to the next article: "KC art. 5, KRO art. 10"."""
    following = _NEXT.match(question, law.end())
    if following is None or not _ARTICLE.match(question, following.start(1)):
        return False
    comma = "," in question[start : law.start()]
    return comma or _LAW_BEFORE.search(question, 0, start) is not None


def named_articles(question: str) -> list[NamedArticle]:
    """The articles that *question* names, in its order; empty when in doubt.

    An article with no law is returned only when the rest of the question is neutral.
    """
    # One space between words, so that no pattern repeats over spaces: a long run of them
    # must not slow the search down.
    question = " ".join(question.split())
    found: list[NamedArticle] = []
    spans: list[tuple[int, int]] = []
    for word in _ARTICLE.finditer(question):
        number = _NUMBER.match(question, word.end())
        if number is None:
            continue
        power = (number.group(2) or "").lstrip("^").translate(_POWERS)
        article = number.group(1).lower() + (f"^{power}" if power else "")
        start, end = word.start(), number.end()
        gap = _AFTER_NUMBER.match(question, end)
        law = _LAW_AFTER.match(question, gap.end() if gap else end)
        if (
            law
            and _ends_name(question, law.end(), _key(law))
            and not _opens_next(question, start, law)
        ):
            end = law.end()
        else:
            paragraph = _PARAGRAPH.match(question, end)
            end = paragraph.end() if paragraph else end
            law = _LAW_BEFORE.search(question, 0, start)
            if law:
                unsure = not _opens_name(question[: law.start()], _key(law))
                if unsure or not _ends_name(question, end):
                    law = None
                else:
                    start = law.start()
        found.append(NamedArticle(_key(law) if law else None, article))
        spans.append((start, end))
    if any(item.law_key is None for item in found):
        rest: list[str] = []
        last = 0
        for start, end in spans:
            rest.append(question[last:start])
            last = end
        rest.append(question[last:])
        left = " ".join(rest)
        # A digit left over may belong to the number: "art. 22 1" is not art. 22.
        if not _neutral(left) or any(char.isdigit() for char in left):
            found = [item for item in found if item.law_key is not None]
    return list(dict.fromkeys(found))
