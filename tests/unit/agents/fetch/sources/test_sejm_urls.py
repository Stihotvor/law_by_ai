"""Known public URL forms of an act map to one id; every other URL is refused."""

from __future__ import annotations

import pytest

from agents.fetch.errors import InvalidReferenceError
from agents.fetch.sources import SOURCES
from agents.fetch.sources._sejm_urls import act_id_from_url
from agents.fetch.sources.base import LegalSource
from agents.fetch.sources.sejm_eli import SejmEliSource

ACT = "DU/2024/1"
API = "https://api.sejm.gov.pl/eli/acts/DU/2024/1"
ELI = "https://eli.gov.pl/eli/DU/2024/1"
ISAP = "https://isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id="

KNOWN_FORMS = (
    API,
    f"{API}/",
    f"{API}/text.html",
    f"{API}/text.pdf",
    f"{API}?utm_source=x#top",
    "http://api.sejm.gov.pl/eli/acts/DU/2024/1",
    "https://API.sejm.gov.pl:443/eli/acts/DU/2024/1",
    "https://api.sejm.gov.pl/eli/acts/DU/2024/0001",
    "https://eli.gov.pl/api/acts/DU/2024/1",
    "https://eli.gov.pl/api/acts/DU/2024/1/text.html",
    "https://eli.gov.pl/api/acts/DU/2024/1/text.pdf",
    ELI,
    f"{ELI}/",
    f"{ELI}/ogl",
    f"{ELI}/ogl/pol",
    f"{ELI}/ogl/pol/html",
    f"{ELI}/ogl/pol/pdf",
    f"{ISAP}WDU20240000001",
    f"{ISAP}WDU20240000001&lang=pl",
)


@pytest.mark.parametrize("url", KNOWN_FORMS)
def test_known_forms_give_one_id(url: str) -> None:
    assert act_id_from_url(url) == ACT


@pytest.mark.parametrize(
    ("url", "act"),
    [
        (f"{ISAP}WDU19970880553", "DU/1997/553"),  # issue number 88 is not part of the ELI id
        (f"{ISAP}WMP20240000012", "MP/2024/12"),
        ("https://eli.gov.pl/eli/MP/2024/12/ogl", "MP/2024/12"),
        ("https://eli.gov.pl/api/acts/MP/2024/12", "MP/2024/12"),
    ],
)
def test_other_acts(url: str, act: str) -> None:
    assert act_id_from_url(url) == act


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/eli/acts/DU/2024/1",
        "https://api.sejm.gov.pl.evil.example/eli/acts/DU/2024/1",
        "https://evil.example/https://api.sejm.gov.pl/eli/acts/DU/2024/1",
        "https://api.sejm.gov.pl@evil.example/eli/acts/DU/2024/1",
        "https://user@api.sejm.gov.pl/eli/acts/DU/2024/1",
        "https://api.sejm.gov.pl:8443/eli/acts/DU/2024/1",
        "http://api.sejm.gov.pl:443/eli/acts/DU/2024/1",
        "https://api.sejm.gov.pl:x/eli/acts/DU/2024/1",
        "https://[api.sejm.gov.pl/eli/acts/DU/2024/1",
        "ftp://api.sejm.gov.pl/eli/acts/DU/2024/1",
        "https:///eli/acts/DU/2024/1",
        "https://api.sejm.gov.pl/eli/acts/DU/2024",
        "https://api.sejm.gov.pl/eli/acts/DU/2024/0",
        "https://api.sejm.gov.pl/eli/acts/DU/2024/1234567",
        "https://api.sejm.gov.pl/eli/acts/DU/2024/1/../2",
        "https://api.sejm.gov.pl/eli/acts/DU%2F2024%2F1",
        "https://api.sejm.gov.pl/eli/acts/DU/2024/1/text.exe",
        "https://api.sejm.gov.pl/eli/DU/2024/1",
        "https://eli.gov.pl/eli/acts/DU/2024/1",
        f"{ELI}/tj",
        f"{ELI}/uj/pol",
        "https://isap.sejm.gov.pl/isap.nsf/DocDetails.xsp",
        f"{ISAP}WDU2024000001",
        f"{ISAP}WDU20240000000",
        f"{ISAP}WDU20240000001&id=WDU20240000002",
        "https://isap.sejm.gov.pl/other?id=WDU20240000001",
        "https://api.sejm.gov.pl\\eli/acts/DU/2024/1",
        "https://api.sejm.gov.pl/eli/acts/DU/2024/1\n",
        "https://api.sejm.gov.pl/eli/acts/DU/2024/\u0661",
        f"{API}?q={'x' * 500}",
    ],
)
def test_other_urls_are_refused(url: str) -> None:
    with pytest.raises(InvalidReferenceError):
        act_id_from_url(url)


def test_url_length_limit_is_inclusive() -> None:
    url = f"{API}?q="
    assert act_id_from_url(url + "x" * (500 - len(url))) == ACT
    with pytest.raises(InvalidReferenceError):
        act_id_from_url(url + "x" * (501 - len(url)))


def test_source_accepts_an_id_or_a_url() -> None:
    assert SejmEliSource.to_external_id(ACT) == ACT
    assert SejmEliSource.to_external_id(f"{API}/text.pdf") == ACT


def test_error_does_not_repeat_the_input() -> None:
    with pytest.raises(InvalidReferenceError) as info:
        act_id_from_url("https://secret.example/x")
    assert "secret" not in str(info.value)


def test_every_registered_source_answers_for_a_foreign_url() -> None:
    for name in SOURCES.names():
        with pytest.raises(InvalidReferenceError):
            SOURCES.get(name).to_external_id("https://evil.example/eli/acts/DU/2024/1")


def test_source_without_url_forms_refuses_every_url() -> None:
    with pytest.raises(InvalidReferenceError) as info:
        LegalSource.to_external_id(API)
    assert str(info.value) == "source accepts no document URL"


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        (f"{API}?q={'x' * 500}", "unsafe URL"),
        (f"{API}?q=\\", "unsafe URL"),
        ("https://[bad/eli/acts/DU/2024/1", "unsafe URL"),
        ("ftp://api.sejm.gov.pl/eli/acts/DU/2024/1", "unsafe URL"),
        ("https://api.sejm.gov.pl:8443/eli/acts/DU/2024/1", "unsafe URL"),
        ("https://evil.example/eli/acts/DU/2024/1", "URL is not a known act address"),
    ],
)
def test_refusal_reason(url: str, reason: str) -> None:
    with pytest.raises(InvalidReferenceError) as info:
        act_id_from_url(url)
    assert str(info.value) == reason
