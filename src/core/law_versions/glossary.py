"""Polish words for the legal phrases of an English or Ukrainian question.

The word ranking of the law search reads Polish only. A fixed list, no model: a phrase that
is not here gets no help. Each entry gives at least 2 different concepts, because an article
needs 2 words of a question. No English pattern may also be a Polish word.
"""

# ruff: noqa: RUF001  # Cyrillic letters are meant

from __future__ import annotations

import re
import unicodedata
from typing import Final

__all__ = ["TERMS", "polish_terms"]

# (pattern of whole words, Polish words of the statute text). Ukrainian endings are free.
TERMS: Final[tuple[tuple[str, str], ...]] = (
    # Civil law
    (
        r"time.?barred|statute of limitations?|limitation period|позовн\w+ давн\w+",
        "termin przedawnienia roszczenia",
    ),
    (
        r"late payment|pays? late|default interest|interest on arrears"
        r"|відсотк\w+ за простроч\w+|простроч\w+ (?:платежу|оплати)|пеня|пеню",
        "odsetki opóźnienie",
    ),
    (
        r"defective|defects?|faulty goods|warranty|дефект\w*"
        r"|(?:має|з) вад(?:а|и|у|ою|ами|ах)|неякісн\w+ товар\w*",
        "wada rzeczy sprzedawca",
    ),
    (
        r"own fault|through (?:his|her|their) fault|tort law|tort liability|torts"
        r"|зі своєї вини|з вини"
        r"|відшкодуван\w+ (?:шкоди|збитк\w+)",
        "szkoda wina naprawienia",
    ),
    (
        r"breach of (?:the )?contract|non.?performance|(?:did|does) not perform"
        r"|не викона\w+ договір|невиконанн\w+ (?:договору|зобов'язанн\w+)",
        "niewykonanie zobowiązania szkoda",
    ),
    (
        r"(?:invalid|void) (?:contract|agreement)|(?:contract|agreement) [^.?!]{0,40}?"
        r"(?:invalid|void)|недійсн\w+ (?:договір|договору|правочин\w*)"
        r"|(?:договір|правочин) [^.?!]{0,40}?недійсн\w+"
        r"|(?:недійсн\w+ [^.?!]{0,20}?)(?:договір|правочин\w*)",
        "czynność prawna nieważna",
    ),
    (r"by mistake|помилково|помилк\w+ при укладенні", "błąd oświadczenie woli"),
    (
        r"abuse of (?:a )?rights?|misuse (?:of )?(?:a )?rights?|зловжива\w+ (?:своїм )?правом",
        "nadużycie prawa zasady współżycia",
    ),
    (
        r"contract of sale|sales? contract|seller|buyer|продавець|продавц\w+|покупц\w+"
        r"|купівл\w+.продаж\w*",
        "sprzedaż kupujący rzecz",
    ),
    (r"lease|tenancy|tenant|landlord|найм(?:у|ом|і|ач\w*)?|оренд\w+", "najem najemca czynsz"),
    (r"loan agreement|lent money|договір позики|позик\w+", "pożyczka zwrot pieniędzy"),
    (
        r"gift|donation|дарунок|дарунк\w+|даруванн\w+",
        "darowizna bezpłatne świadczenie",
    ),
    (r"ungrateful\w*|ingratitude|невдячн\w+", "darowizna niewdzięczność"),
    # Succession
    (
        r"(?:a|my|the|last|no) will|testamentary|заповіт\w*",
        "testament spadkodawca",
    ),
    (
        r"(?:reject|refuse|disclaim|renounce)\w* [^.?!]{0,20}?inheritance"
        r"|відмов\w+ від спадщини",
        "odrzucenie spadku termin",
    ),
    (r"inherits?|inheritance|спадщин\w+|успадков\w+", "spadek dziedziczenie spadkobierca"),
    (r"reserved share|forced share|обов'язков\w+ частк\w+", "zachowek uprawniony spadek"),
    (r"disinherit\w*|позбави\w+ [^.?!]{0,20}?спадщини", "wydziedziczyć zachowek testament"),
    # Family
    (r"marriages?|married|шлюб\w*", "małżeństwo małżonkowie zawarcie"),
    (r"divorce\w*|розлученн\w+|розірва\w+ шлюб\w*", "rozwód małżonek pożycie"),
    (
        r"joint property|marital property|спільн\w+ (?:майн\w+|власн\w+) подружжя"
        r"|спільн\w+ сумісн\w+ майн\w+",
        "majątek wspólny małżonków",
    ),
    (
        r"husband and wife|spouses?|подружжя|чоловік і дружина",
        "małżonkowie obowiązek",
    ),
    (r"paternity(?! leave)|father of the child|батьківств\w+", "ojcostwo dziecko domniemanie"),
    (
        r"adoption of (?:a |the |my )?(?:child|children)|child adoption"
        r"|adopt(?:ed|ing)? (?:a |the |my )?(?:child|son|daughter)"
        r"|(?:child|son|daughter) [^.?!]{0,20}?adopt(?:ed|ion)"
        r"|усиновлен\w+|удочерен\w+",
        "przysposobienie dziecko",
    ),
    (
        r"child support|alimony|maintenance (?:payments?|obligation"
        r"|for (?:a |the |my |our )?(?:[a-z]+ )?"
        r"(?:child|children|son|daughter|spouse|wife|husband))"
        r"|аліменти|аліментів",
        "świadczenia alimentacyjne dziecko",
    ),
    (r"parental (?:authority|responsibility)|батьківськ\w+ прав\w+", "władza rodzicielska dziecko"),
    # Work
    (
        r"employment contract|contracts? of employment|трудов\w+ догов\w+",
        "umowa o pracę pracownik",
    ),
    (r"employment relationship|трудов\w+ відносин\w+", "stosunek pracy pracownik pracodawca"),
    (
        r"notice period|period of notice|строк\w* попередженн\w+",
        "okres wypowiedzenia umowy",
    ),
    (
        r"without notice|summary dismissal|без попередженн\w+",
        "rozwiązać umowę bez wypowiedzenia",
    ),
    (r"overtime|надурочн\w+|понаднормов\w+", "praca godziny nadliczbowe"),
    (r"working (?:time|hours)|робоч\w+ час\w*", "czas pracy godzin"),
    (r"annual leave|holiday entitlement|щорічн\w+ відпустк\w+", "urlop wypoczynkowy pracownik"),
    (r"maternity leave|декретн\w+|у зв'язку з пологами", "urlop macierzyński"),
    (r"parental leave|по догляду за [^.?!]{0,20}?дитин\w+", "urlop rodzicielski wychowawczy"),
    (
        r"bullying|workplace harassment|harass\w+ [^.?!]{0,30}?at work|цькуванн\w+|цькує|мобінг\w*",
        "mobbing pracownik",
    ),
    # Tax
    (r"income tax|податок на доход\w+|податк\w+ на доход\w+", "podatek dochodowy"),
    (r"tax (?:brackets?|rates?|scale)|ставк\w+ податк\w+", "podatek skala stawka"),
    (r"flat.?(?:rate )?tax|лінійн\w+ ставк\w+|єдин\w+ ставк\w+", "podatek liniowy"),
    (r"tax return|податков\w+ деклараці\w+", "zeznanie podatek termin"),
    (r"tax (?:relief|credit|deduction)|податков\w+ пільг\w+", "ulga podatek odliczyć"),
    (
        r"tax residen\w+|tax in Poland on all|податков\w+ резидент\w*",
        "miejsce zamieszkania obowiązek podatkowy",
    ),
    # Foreigners. No entry for permits, visas or return decisions, nor for equal treatment:
    # their words are in so many articles of their act that they crowd out the right one.
    (r"family reunification|возз'єднанн\w+ сім'ї", "połączenie z rodziną cudzoziemiec"),
)
_PATTERNS: Final = tuple(
    (re.compile(rf"(?<!\w)(?:{pattern})(?!\w)", re.IGNORECASE), words) for pattern, words in TERMS
)
_APOSTROPHES: Final = str.maketrans("’ʼ", "''")


def polish_terms(question: str) -> str:
    """The Polish words of the phrases in *question*, in the order of the list; "" if none."""
    text = unicodedata.normalize("NFC", question.replace("\u00ad", "")).translate(_APOSTROPHES)
    found = (words.split() for pattern, words in _PATTERNS if pattern.search(text))
    return " ".join(dict.fromkeys(word for words in found for word in words))
