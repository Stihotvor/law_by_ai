"""Rule-based extraction of links between laws from Polish law text.

``extract_links`` is a pure function of the law key and the text, so the same
document always gives the same links. It makes no LLM call.

It reads these forms:

- a publication, ``Dz. U. z 2024 r. poz. 1061`` or ``Dz. U. Nr 16, poz. 93``, which is
  the ELI id of the target;
- a mention, ``ustawy z dnia 23 kwietnia 1964 r. - Kodeks cywilny``, which gets its id
  from the publication next to it, or from the same mention elsewhere in the text;
- a code by its name, ``art. 5 Kodeksu cywilnego``;
- an article of the same law, ``w art. 7 ust. 2``.

What the rules cannot resolve is returned as ``Unresolved``. It is never guessed. The
text is untrusted: every scan is linear and every look around is bounded.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from core.document_links import DocumentLink
from core.law_keys import article_key, check_law_key
from storage.memgraph import Edge, Relationship

__all__ = [
    "Extraction",
    "FoundLink",
    "Reason",
    "Unresolved",
    "article_references",
    "extract_links",
]

# Characters between a mention and its publication: the longest act titles fit.
_MAX_TITLE: Final = 400
# The title of a document stands in its first characters.
_MAX_HEADING: Final = 2000
# Characters after an act where the words that amend it can stand.
_MAX_AMENDING: Final = 200
# Evidence kept for a person: matches the column document_link.quote (String(300)).
MAX_QUOTE: Final = 300
# Most links and most unresolved references of one document. The Civil Code has about
# 1,100 articles; the cap only stops a hostile text from filling the database.
MAX_LINKS: Final = 20_000
# Longest numeric article range that is expanded ("art. 5-9").
_MAX_RANGE: Final = 50

_I: Final = re.IGNORECASE
_SUPERSCRIPTS: Final = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_TO_SUPERSCRIPTS: Final = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
_NUMBER: Final = r"\d{1,5}[a-z]{0,4}[⁰¹²³⁴⁵⁶⁷⁸⁹]{0,3}(?![\w⁰¹²³⁴⁵⁶⁷⁸⁹])"
_MONTHS: Final = (
    "stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|sierpnia|września|października"
    "|listopada|grudnia"
)

_QUOTED: Final = re.compile(r"„[^„”\"]*[”\"]")
_HEADER: Final = re.compile(rf"^[^\S\n]*(Art)\.\s*({_NUMBER})\s*\.", re.MULTILINE)
_PUBLICATION: Final = re.compile(
    r"\b(Dz\.\s?U\.|M\.\s?P\.)\s*(?:z\s+(\d{4})\s*r\.\s*,?\s*)?(?:Nr\s*\d{1,4}\s*,\s*)?"
    r"poz\.\s*(\d{1,6})\b"
)
_MENTION: Final = re.compile(
    r"\b(ustaw(?:a|y|ie|ę|ą)|(?:rozporządzeni|dekre|uchwał|obwieszczeni)\w{0,4}(?:(?!\bustaw)[^;(),.]){0,150}?)"
    rf"\s+z\s+dnia\s+(\d{{1,2}}\s+(?:{_MONTHS})\s+(\d{{4}}))\s*r\.",
    _I,
)
_ARTICLE_WORD: Final = re.compile(r"\bart\.\s*(?=\d)", _I)
_DETAIL: Final = re.compile(
    r"\s*,?\s*(?:(?:i|oraz|lub|albo|do|w\s+zw\.\s+z)\s+|[-\u2013]\s*)?"
    r"(?:(art\.|ust\.|pkt|lit\.|§|zdanie|zd\.|tiret)\s*)?"
    rf"({_NUMBER}|[a-z]{{1,2}}(?!\w)|pierwsze\b|drugie\b|trzecie\b|wstęp\w*)",
    _I,
)
_SEPARATED: Final = re.compile(r"\s*(?:,|i\s|oraz\s|lub\s|albo\s|[-\u2013])", _I)
_OWN_LAW: Final = re.compile(r"\s*niniejsz\w+\s+ustaw", _I)
# Words after an article number that say the article belongs to another act.
_OTHER_ACT: Final = re.compile(
    r"\s*(?:(?:tej|tego|wymienion\w+|zmienian\w+|powołan\w+|ww\.|cyt\w*\.?)\s+)?"
    r"(?:ustaw|rozporządze|kodeks|dyrektyw|konwencj|protoko|umow|traktat|konstytucj|regulamin"
    r"|statut|praw[ao]\b|ordynacj|dekret|uchwał|decyzj|załącznik|karty\b)\w*",
    _I,
)
_REPEAL: Final = re.compile(
    r"(?<!nie )\b(?:trac(?:i|ą)\s+moc(?:\s+obowiązującą)?|uchyla\s+się)\b", _I
)
# Text that may stand between a repeal phrase and the act it names.
_LIST_FILLER: Final = re.compile(
    r"[\s;:,.)\-\u2013]|\b\d{1,3}[a-z]?\b|\b(?:i|oraz|z\s+dniem)\b", _I
)
_AMENDING: Final = re.compile(
    r"\b(?:wprowadza\s+się|otrzymuj\w+|uchyla\s+się|dodaje\s+się|skreśla\s+się|zastępuje\s+się)\b",
    _I,
)
_AFTER_ONLY: Final = re.compile(r"\b(?:po|przed)\s*$", _I)
_CHANGES_LIST: Final = re.compile(r"\bogłoszon\w+\s+w\s*$", _I)
_EU_ACT: Final = re.compile(
    r"parlamentu\s+europejskiego|komisji\s+\(?(?:UE|WE|EWG)|\brady\s+\(", _I
)
_OWN_TITLE: Final = re.compile(r"(?:ustawa|rozporządzenie|dekret|uchwała|obwieszczenie)\b", _I)
_WORDS: Final = re.compile(r"\w+")

# Codes that a text names without a publication. The key is the original publication.
_CODES: Final[tuple[tuple[str, str, str], ...]] = (
    (r"kodeks\w*\s+postępowania\s+cywilnego", "kodeks postępowania cywilnego", "DU/1964/296"),
    (r"kodeks\w*\s+postępowania\s+karnego", "kodeks postępowania karnego", "DU/1997/555"),
    (
        r"kodeks\w*\s+postępowania\s+administracyjnego",
        "kodeks postępowania administracyjnego",
        "DU/1960/168",
    ),
    (r"kodeks\w*\s+rodzinn\w+\s+i\s+opiekuńcz\w+", "kodeks rodzinny i opiekuńczy", "DU/1964/59"),
    (r"kodeks\w*\s+cywiln\w+", "kodeks cywilny", "DU/1964/93"),
    (r"kodeks\w*\s+karn\w+\s+skarbow\w+", "kodeks karny skarbowy", "DU/1999/930"),
    (r"kodeks\w*\s+karn\w+\s+wykonawcz\w+", "kodeks karny wykonawczy", "DU/1997/557"),
    (r"kodeks\w*\s+karn\w+", "kodeks karny", "DU/1997/553"),
    (r"kodeks\w*\s+pracy", "kodeks pracy", "DU/1974/141"),
    (r"kodeks\w*\s+spółek\s+handlowych", "kodeks spółek handlowych", "DU/2000/1037"),
    (r"kodeks\w*\s+wykroczeń", "kodeks wykroczeń", "DU/1971/114"),
    (r"ordynacj\w+\s+podatkow\w+", "ordynacja podatkowa", "DU/1997/926"),
    (r"konstytucj\w+\s+rzeczypospolitej\s+polskiej", "konstytucja", "DU/1997/483"),
)
_CODE_AT: Final = tuple((re.compile(rf"\s*({p})", _I), name, key) for p, name, key in _CODES)

# An inflected name is a reference. "Kodeks cywilny" itself stands in titles.
_CODE_WORD: Final = re.compile(r"\b(?:kodeks\w+|ordynacj[iąę]|konstytucj\w+)", _I)


class Reason(StrEnum):
    """Why a reference has no target."""

    NO_PUBLICATION = "no_publication"  # an act by date and title, with no Dz. U. anywhere
    NO_YEAR = "no_year"  # a publication with no year and no act date
    UNCLEAR_ACT = "unclear_act"  # "art. 5 tej ustawy"
    UNKNOWN_ARTICLE = "unknown_article"  # an own article that the text does not have


@dataclass(frozen=True)
class FoundLink:
    """A link and the text that shows it."""

    edge: Edge
    quote: str


@dataclass(frozen=True)
class Unresolved:
    """A reference with no known target."""

    source_key: str
    relationship: Relationship
    reason: Reason
    quote: str


@dataclass(frozen=True)
class Extraction:
    """Articles and links of one law. ``truncated`` says that ``MAX_LINKS`` cut them."""

    law_key: str
    articles: tuple[str, ...]
    links: tuple[FoundLink, ...]
    unresolved: tuple[Unresolved, ...]
    truncated: bool

    def rows(self) -> list[DocumentLink]:
        """The links, then the unresolved references, as the store keeps them."""
        found = [
            DocumentLink(
                link.edge.source_key,
                link.edge.relationship.value,
                link.edge.target_key,
                None,
                link.quote,
            )
            for link in self.links
        ]
        missed = [
            DocumentLink(u.source_key, u.relationship.value, None, u.reason.value, u.quote)
            for u in self.unresolved
        ]
        return found + missed


@dataclass
class _Act:
    """An act named in the text: a mention, a publication, or both."""

    start: int
    end: int
    surface: str = ""
    date: str | None = None
    title: str = ""
    key: str | None = None
    relationship: Relationship = Relationship.CITES


@dataclass(frozen=True)
class _ArticleRef:
    start: int
    end: int
    numbers: tuple[str, ...]


type _Miss = tuple[str, Relationship, Reason, str]


@dataclass
class _Collector:
    law: str
    links: dict[Edge, str] = field(default_factory=dict[Edge, str])
    unresolved: dict[_Miss, None] = field(default_factory=dict["_Miss", None])
    truncated: bool = False

    def link(self, source: str, relationship: Relationship, target: str, quote: str) -> None:
        if source == target or target == self.law:
            return
        edge = Edge(source, relationship, target)
        if edge in self.links:
            return
        if len(self.links) >= MAX_LINKS:
            self.truncated = True
            return
        self.links[edge] = quote

    def miss(self, source: str, relationship: Relationship, reason: Reason, quote: str) -> None:
        if len(self.unresolved) >= MAX_LINKS:
            self.truncated = True
            return
        self.unresolved.setdefault((source, relationship, reason, quote))


def _mask_quotes(text: str) -> str:
    """Blank quoted text, with the same length: it is the wording of another act.

    Three passes handle a quote in a quote. An opening mark with no closing mark
    blanks nothing.
    """
    for _ in range(3):
        masked = _QUOTED.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), text)
        if masked == text:
            break
        text = masked
    return text


def _article_number(raw: str) -> str:
    """``22¹`` to ``22^1``."""
    plain = raw.rstrip("⁰¹²³⁴⁵⁶⁷⁸⁹")
    power = raw[len(plain) :].translate(_SUPERSCRIPTS)
    return f"{plain}^{power}" if power else plain


def _headers(text: str) -> tuple[list[tuple[int, str]], set[int]]:
    """Start and number of each article, and the positions of all header words.

    A number counts once, at its first header.
    """
    found: dict[str, int] = {}
    words: set[int] = set()
    for match in _HEADER.finditer(text):
        words.add(match.start(1))
        found.setdefault(_article_number(match.group(2)), match.start(1))
    return [(start, number) for number, start in found.items()], words


def _acts(text: str) -> list[_Act]:
    """Mentions and publications in text order, a pair as one act."""
    acts = [
        _Act(m.start(), m.end(), surface=m.group(1).lower(), date=m.group(2).lower())
        for m in _MENTION.finditer(text)
        if not _EU_ACT.search(m.group(1)) and not _is_own_title(text, m)
    ]
    starts = [act.start for act in acts]
    alone: list[_Act] = []
    for match in _PUBLICATION.finditer(text):
        if _CHANGES_LIST.search(text, max(0, match.start() - 30), match.start()):
            continue
        index = bisect_right(starts, match.start()) - 1
        act = acts[index] if index >= 0 else None
        paired = act is not None and act.key is None and _is_next_to(text, act, match.start())
        if act is None or not paired:
            act = _Act(match.start(), match.end())
            alone.append(act)
        else:
            act.title = text[act.end : match.start()]
        act.key = _eli(match, act.date)
        act.end = _closing(text, match.end())
    for act in acts:
        if act.key is None:
            act.title = text[act.end : act.end + _MAX_TITLE]
    return sorted([*acts, *alone], key=lambda a: a.start)


def _is_own_title(text: str, match: re.Match[str]) -> bool:
    """The heading of the document itself: ``USTAWA z dnia ...`` before any article."""
    before = text[max(0, match.start() - _MAX_HEADING) : match.start()]
    if match.start() > _MAX_HEADING or _HEADER.search(before):
        return False
    return _OWN_TITLE.match(match.group(1)) is not None and before[-1:] in ("", "\n")


def _is_next_to(text: str, act: _Act, position: int) -> bool:
    gap = text[act.end : position]
    return position >= act.end and len(gap) <= _MAX_TITLE and ";" not in gap and ")" not in gap


def _eli(match: re.Match[str], date: str | None) -> str | None:
    """ELI id of a publication. With no year, the act was published in its own year."""
    year = match.group(2) or (date[-4:] if date else None)
    if year is None:
        return None
    journal = "DU" if match.group(1).startswith("Dz") else "MP"
    return f"{journal}/{year}/{int(match.group(3))}"


def _closing(text: str, position: int) -> int:
    """End of the parenthesis around a publication: later items are changes of the act."""
    end = text.find(")", position, position + MAX_QUOTE)
    opened = text.find("(", position, position + MAX_QUOTE)
    return end + 1 if end >= 0 and not 0 <= opened < end else position


def _title_words(title: str) -> tuple[str, ...]:
    """The first three words: enough to tell acts of one day apart."""
    return tuple(_WORDS.findall(title.lower())[:3])


class _Names:
    """What the text itself says about the id of an act."""

    def __init__(self, acts: list[_Act]) -> None:
        self._by_title: dict[tuple[str, tuple[str, ...]], set[str]] = {}
        self._codes: dict[str, str] = {}
        for act in acts:
            if act.key is None or act.date is None:
                continue
            words = _title_words(act.title)
            if words:
                self._by_title.setdefault((act.date, words), set()).add(act.key)
            title = " ".join(_WORDS.findall(act.title.lower()))
            for _, name, _ in _CODE_AT:
                if title == name:
                    self._codes.setdefault(name, act.key)

    def of_mention(self, act: _Act) -> str | None:
        keys = self._by_title.get((act.date or "", _title_words(act.title)), set())
        return next(iter(keys)) if len(keys) == 1 else None

    def of_code(self, name: str, default: str) -> str:
        return self._codes.get(name, default)


def _article_refs(text: str) -> Iterator[_ArticleRef]:
    """Each ``art. 5 ust. 2 i art. 7`` as one reference with its article numbers."""
    position = 0
    while (match := _ARTICLE_WORD.search(text, position)) is not None:
        numbers: list[str] = []
        label, end = "art.", match.end()
        first = True
        while (item := _DETAIL.match(text, end)) is not None:
            if not first and item.group(1) is None and not _SEPARATED.match(text, end):
                break
            label = (item.group(1) or label).lower()
            value = item.group(2)
            if label == "art.":
                if not value[0].isdigit():
                    break
                number = _article_number(value.lower())
                between = text[end : item.start(2)]
                numbers += _range(numbers, number) if _is_dash(between) else [number]
            end = item.end()
            first = False
        if numbers:
            yield _ArticleRef(match.start(), end, tuple(dict.fromkeys(numbers)))
        position = max(end, match.end())


def _is_dash(between: str) -> bool:
    return between.strip() in ("-", "\u2013")


def _range(numbers: list[str], last: str) -> list[str]:
    """Articles of ``5-9`` after the first one; only the last one when it is no plain range."""
    first = numbers[-1] if numbers else ""
    if first.isdigit() and last.isdigit() and 0 < int(last) - int(first) <= _MAX_RANGE:
        return [str(n) for n in range(int(first) + 1, int(last) + 1)]
    return [last]


def _classify(text: str, acts: list[_Act]) -> None:
    """Set AMENDS and REPEALS; an act with no such phrase stays CITES."""
    repeals = [m.end() for m in _REPEAL.finditer(text)]
    previous: _Act | None = None
    for index, act in enumerate(acts):
        limit = acts[index + 1].start if index + 1 < len(acts) else len(text)
        if _is_repealed(text, act, previous, repeals):
            act.relationship = Relationship.REPEALS
        elif _is_amended(text, act, limit):
            act.relationship = Relationship.AMENDS
        previous = act


def _is_repealed(text: str, act: _Act, previous: _Act | None, repeals: list[int]) -> bool:
    """A repeal phrase, or a repealed act, stands before the act with only list signs between."""
    index = bisect_right(repeals, act.start) - 1
    start = repeals[index] if index >= 0 else -1
    if previous is not None and previous.end > start:
        if previous.relationship is not Relationship.REPEALS:
            return False
        start = previous.end
    if start < 0 or act.start - start > _MAX_TITLE:
        return False
    return not _LIST_FILLER.sub("", text[start : act.start])


def _is_amended(text: str, act: _Act, limit: int) -> bool:
    """``W ustawie ... wprowadza się``, or ``w art. 5 otrzymuje`` right after the act."""
    before = text[max(0, act.start - 3) : act.start].split()
    if not act.surface.startswith(("ustawie", "rozporządzeniu", "dekrecie", "uchwale")):
        return False
    if not before or before[-1].lower() != "w":
        return False
    return _AMENDING.search(text, act.end, min(act.end + _MAX_AMENDING, limit)) is not None


def _last_amended(acts: list[_Act]) -> list[_Act | None]:
    """For each act, the last amended act up to it."""
    found: list[_Act | None] = []
    last: _Act | None = None
    for act in acts:
        last = act if act.relationship is Relationship.AMENDS else last
        found.append(last)
    return found


class _Extractor:
    def __init__(self, law: str, text: str) -> None:
        self.law = law
        self.raw = text
        self.text = _mask_quotes(text)
        self.headers, self._header_words = _headers(self.text)
        self._starts = [start for start, _ in self.headers]
        self.articles = {number for _, number in self.headers}
        self.acts = _acts(self.text)
        self._act_starts = [act.start for act in self.acts]
        self.names = _Names(self.acts)
        self.out = _Collector(law)
        _classify(self.text, self.acts)
        self._used_codes: set[int] = set()
        self._amended = _last_amended(self.acts)

    def source(self, position: int) -> str:
        """Key of the article that holds *position*, else the law (title, preamble)."""
        index = bisect_right(self._starts, position) - 1
        return article_key(self.law, self.headers[index][1]) if index >= 0 else self.law

    def quote(self, start: int, end: int) -> str:
        """Text of the reference with some words before it, on one line."""
        begin = max(0, start - 60)
        return " ".join(self.raw[begin:end].split())[:MAX_QUOTE]

    def run(self) -> Extraction:
        for act in self.acts:
            if act.key is None:
                act.key = self.names.of_mention(act)
        taken = self._articles()
        for word in _CODE_WORD.finditer(self.text):
            if word.start() not in self._used_codes:
                self._code(word.start(), None)
        for act in self.acts:
            self._act(act, taken.get(act.start))
        return Extraction(
            law_key=self.law,
            articles=tuple(number for _, number in self.headers),
            links=tuple(FoundLink(edge, quote) for edge, quote in self.out.links.items()),
            unresolved=tuple(Unresolved(*key) for key in self.out.unresolved),
            truncated=self.out.truncated,
        )

    def _act(self, act: _Act, ref: _ArticleRef | None) -> None:
        """Links of one act: law to law, and the source article to the act or its articles."""
        start = ref.start if ref else act.start
        source, quote = self.source(act.start), self.quote(start, act.end)
        kind = act.relationship
        if ref is not None and self._is_repealed_article(ref):
            kind = Relationship.AMENDS
        if act.key is None:
            reason = Reason.NO_PUBLICATION if act.date else Reason.NO_YEAR
            self.out.miss(source, kind, reason, quote)
            return
        self._link(source, kind, act.key, ref, quote)

    def _link(
        self, source: str, kind: Relationship, law: str, ref: _ArticleRef | None, quote: str
    ) -> None:
        if law == self.law:
            return
        self.out.link(self.law, kind, law, quote)
        for target in [article_key(law, n) for n in ref.numbers] if ref else [law]:
            self.out.link(source, kind, target, quote)

    def _is_repealed_article(self, ref: _ArticleRef) -> bool:
        """``uchyla się art. 5 ustawy ...`` changes the act, it does not repeal it."""
        before = self.text[max(0, ref.start - 40) : ref.start].rstrip()
        return any(match.end() == len(before) for match in _REPEAL.finditer(before))

    def _articles(self) -> dict[int, _ArticleRef]:
        """Link article references; return those that belong to an act, by the act start."""
        taken: dict[int, _ArticleRef] = {}
        for ref in _article_refs(self.text):
            if ref.start in self._header_words:
                continue
            act = self._act_at(ref.end)
            if act is not None:
                taken[act.start] = ref
            elif not self._code(ref.end, ref):
                self._plain(ref)
        return taken

    def _act_at(self, position: int) -> _Act | None:
        """The act that starts right after *position*."""
        index = bisect_right(self._act_starts, position - 1)
        if index == len(self.acts) or self.acts[index].date is None:
            return None
        act = self.acts[index]
        near = act.start - position <= 3
        return act if near and not self.text[position : act.start].strip() else None

    def _code(self, position: int, ref: _ArticleRef | None) -> bool:
        """Link the code that is named at *position*, if there is one."""
        for pattern, name, default in _CODE_AT:
            if (match := pattern.match(self.text, position)) is not None:
                self._used_codes.add(match.start(1))
                start = ref.start if ref else position
                changed = ref is not None and self._is_repealed_article(ref)
                kind = Relationship.AMENDS if changed else Relationship.CITES
                law = self.names.of_code(name, default)
                self._link(self.source(start), kind, law, ref, self.quote(start, match.end()))
                return True
        return False

    def _plain(self, ref: _ArticleRef) -> None:
        """An article with no act after it: of the amended act, of an unclear act, or own."""
        source, quote = self.source(ref.start), self.quote(ref.start, ref.end)
        own = _OWN_LAW.match(self.text, ref.end) is not None
        if not own and _OTHER_ACT.match(self.text, ref.end) is not None:
            quote = self.quote(ref.start, ref.end + 40)
            self.out.miss(source, Relationship.CITES, Reason.UNCLEAR_ACT, quote)
            return
        amended = None if own else self._amended_act(ref.start)
        if amended is not None:
            if amended.key and not _AFTER_ONLY.search(self.text, max(0, ref.start - 8), ref.start):
                self._link(source, Relationship.AMENDS, amended.key, ref, quote)
            return
        for number in ref.numbers:
            if number in self.articles:
                self.out.link(source, Relationship.CITES, article_key(self.law, number), quote)
            else:
                self.out.miss(source, Relationship.CITES, Reason.UNKNOWN_ARTICLE, quote)

    def _amended_act(self, position: int) -> _Act | None:
        """The last act that the same article amends before *position*."""
        header = bisect_right(self._starts, position) - 1
        begin = self._starts[header] if header >= 0 else 0
        index = bisect_right(self._act_starts, position) - 1
        act = self._amended[index] if index >= 0 else None
        return act if act is not None and act.start >= begin else None


def extract_links(law_key: str, text: str) -> Extraction:
    """Return the articles, the links and the unresolved references of one law text."""
    return _Extractor(check_law_key(law_key), text).run()


# Rules for one article read alone. They prefer to leave a reference out: a missing article
# is a smaller harm than an article of another law.
_STRAIGHT_QUOTED: Final = re.compile(r'"[^"]*"')
# An act after any adjectives but "niniejszej", or a code by its letters.
_FOREIGN_ACT: Final = re.compile(
    r"\s*(?:(?!niniejsz)\w+(?:ej|ego|ych)\s+){0,3}(?:przepisów\s+wprowadzających"
    r"|(?:ustaw|rozporządze|kodeks|dyrektyw|konwencj|protoko|umow|traktat|konstytucj|regulamin"
    r"|statut|ordynacj|dekret|uchwał|decyzj|kart[yaę])\w*"
    r"|k\.\s?(?:c|k|p|r\.\s?o|s\.\s?h|p\.\s?c|p\.\s?k|p\.\s?a)\b)",
    _I,
)
_STATUTE: Final = re.compile(
    rf"\s*ustawy\s+z\s+dnia\s+\d{{1,2}}\s+(?:{_MONTHS})\s+(\d{{4}})\s*r\.\s*[-\u2013\u2014]", _I
)
# What may stand between two references that share the act named after the second one.
_SHARED: Final = re.compile(
    r"\s*(?:(?:,\s*)?(?:i|oraz|lub|albo|a\s+także|jak\s+(?:i|również))\s+(?:we?\s+)?|,\s*we?\s+)",
    _I,
)
# A year given after a code name, which must be the year of the code that the name means.
_CODE_YEAR: Final = re.compile(rf"\s*z\s+(?:dnia\s+\d{{1,2}}\s+(?:{_MONTHS})\s+)?(\d{{4}})\s*r", _I)
# A publication in brackets, after "r." of a date or right after a code name.
_BRACKETED: Final = re.compile(r"[\s.]*\(?\s*" + _PUBLICATION.pattern)
_UNIT: Final = r"(?:dni\b|dnia\b|tygod|miesi|lat\b|roku\b|godzin|zł|%|procent)"
_COUNTED: Final = re.compile(rf"\s*{_UNIT}", _I)
_UP_TO: Final = re.compile(
    rf"(\bart\.\s*\d+[a-z]*)\s+do\s+(?:art\.\s*)?(?=\d+[a-z]?\b(?!\s*{_UNIT}))", _I
)
_POWER_RANGE: Final = re.compile(r"(\d+)([⁰¹²³⁴⁵⁶⁷⁸⁹]+)\s*[-\u2013]\s*\1([⁰¹²³⁴⁵⁶⁷⁸⁹]+)")


_CODE_BEFORE: Final = tuple(
    (re.compile(rf"{p}\s+we?\s+$", _I), name, key) for p, name, key in _CODES
)


def _powers(match: re.Match[str]) -> str:
    """``22¹-22³`` to each article of the range."""
    base, first, last = match.groups()
    low, high = (int(n.translate(_SUPERSCRIPTS)) for n in (first, last))
    if not 0 < high - low <= _MAX_RANGE:
        return match.group(0)
    return ", ".join(base + str(n).translate(_TO_SUPERSCRIPTS) for n in range(low, high + 1))


def _conflicts(text: str, position: int, key: str) -> bool:
    """Whether the publication after a code name is older than the code or another act.

    A later year is a consolidated text of the same code, so it is no conflict.
    """
    match = _BRACKETED.match(text, position)
    _, year, number = key.split("/")
    if match is None:
        return False
    published = int(match.group(2) or year)
    return published < int(year) or (published == int(year) and int(match.group(3)) != int(number))


def _code_at(text: str, position: int) -> tuple[bool, str | None]:
    """Whether a code is named at *position*, and its key when the name means that code.

    The key is ``None`` when a year or a publication beside the name points to another act.
    """
    statute = _STATUTE.match(text, position)
    start = statute.end() if statute else position
    for code, _, key in _CODE_AT:
        if match := code.match(text, start):
            dated = statute or _CODE_YEAR.match(text, match.end())
            older = dated is not None and dated.group(1) != key.split("/")[1]
            end = dated.end() if dated and not statute else match.end()
            return True, None if older or _conflicts(text, end, key) else key
    return False, None


def _named_before(text: str, position: int) -> str | None:
    """The key of a code named just before ``w art.`` at *position*, as in an amending text."""
    for code, _, key in _CODE_BEFORE:
        if code.search(text, max(0, position - 80), position):
            return key
    return None


def article_references(law_key: str, text: str) -> list[tuple[str, str]]:
    """The ``(law_key, article)`` pairs that one article of *law_key* points to, in text order.

    An article with no act after it is of the same law, and a code named after it is that
    code. A reference to any other act, amended or quoted, is left out. A superscript may be
    written ``^1``.
    """
    check_law_key(law_key)
    plain = re.sub(r"\^(\d{1,3})", lambda m: m.group(1).translate(_TO_SUPERSCRIPTS), text)
    plain = _POWER_RANGE.sub(_powers, _UP_TO.sub(r"\1-", plain))
    masked = _STRAIGHT_QUOTED.sub(lambda m: " " * len(m.group(0)), _mask_quotes(plain))
    acts = _acts(masked)
    _classify(masked, acts)
    amended, starts = _last_amended(acts), [act.start for act in acts]

    targets: list[tuple[_ArticleRef, str | None]] = []
    after: tuple[_ArticleRef, str | None] | None = None
    for ref in reversed(list(_article_refs(masked))):
        named, law = _code_at(masked, ref.end)
        own = _OWN_LAW.match(masked, ref.end) is not None
        if after is not None and _SHARED.fullmatch(masked[ref.end : after[0].start]):
            law = after[1]
        elif not named and (
            own or not (_OTHER_ACT.match(masked, ref.end) or _FOREIGN_ACT.match(masked, ref.end))
        ):
            index = bisect_right(starts, ref.start) - 1
            law = None if not own and index >= 0 and amended[index] else law_key
            if not own and _named_before(masked, ref.start) not in (None, law_key):
                law = None
        after = (ref, law)
        targets.append(after)

    found: dict[tuple[str, str], None] = {}
    for ref, law in reversed(targets):
        numbers = ref.numbers
        if len(numbers) > 1 and _COUNTED.match(masked, ref.end):
            numbers = numbers[:-1]
        if law is not None:
            found.update(dict.fromkeys((law, number) for number in numbers))
    return list(found)
