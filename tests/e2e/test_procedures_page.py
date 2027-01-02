"""Browser check of the Procedures page: upload, approve, view and compare revisions."""

from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import expect

from config.settings import Settings

from .helpers import WAIT_MS, login, wait_idle

pytestmark = pytest.mark.e2e

COOKIE = Settings().auth_cookie_name
YAML = """\
schema_version: 2
slug: {slug}
title: "{title}"
aliases:
  - "{slug}"
steps:
  - key: only-step
    text: "{text}"
    source_url: https://example.gov.pl/e2e
    last_checked: 2026-11-01
    verify_with_office: "Ask the office."
"""


def _open(page: Any, credentials: tuple[str, str]) -> None:
    login(page, *credentials)
    page.wait_for_function("name => document.cookie.includes(name + '=')", arg=COOKIE)
    page.goto("/procedures")
    wait_idle(page, page.get_by_role("heading", name="Procedures", exact=True))


def _upload(page: Any, slug: str, text: str, revision: int) -> None:
    body = YAML.format(slug=slug, title=f"E2E {slug}", text=text)
    name = f"{slug}-{revision}.yaml"
    # A file that is set while a rerun still draws the form is lost.
    wait_idle(page, page.get_by_role("button", name="Import procedure", exact=True))
    page.locator('input[type="file"]').set_input_files(
        {"name": name, "mimeType": "application/x-yaml", "buffer": body.encode()}
    )
    # The widget cuts a long name, so the file is found by its remove button.
    chosen = page.get_by_role("button", name=f"Remove {name}", exact=True)
    expect(chosen).to_be_visible(timeout=WAIT_MS)
    page.get_by_role("button", name="Import procedure", exact=True).click()
    expect(page.get_by_text(f"{slug}: revision {revision}, new draft")).to_be_visible(
        timeout=WAIT_MS
    )
    # The box is empty again after the import.
    expect(chosen).to_have_count(0, timeout=WAIT_MS)


def _choose(page: Any, label: str, option: str) -> None:
    box = page.get_by_test_id("stSelectbox").filter(has_text=label)
    item = page.get_by_role("option", name=option, exact=True)
    wait_idle(page, box)
    # A rerun right before the click can close the list, so open it again if it closed.
    for _ in range(4):
        box.get_by_role("combobox").click()
        try:
            item.wait_for(state="visible", timeout=5000)
            break
        except PlaywrightTimeoutError:
            continue
    item.click()


def _step_text(page: Any, text: str) -> Any:
    """The step as a reader sees it. The YAML view holds the same words."""
    return page.get_by_test_id("stText").get_by_text(text, exact=True)


def _approve(page: Any, slug: str, revision: int, text: str) -> None:
    page.goto("/to-approve")
    wait_idle(page, page.get_by_role("heading", name="To approve", exact=True))
    row = page.get_by_test_id("stHorizontalBlock").filter(has_text=f"E2E {slug}")
    row.get_by_role("button", name="Review", exact=True).click()
    draft = page.get_by_test_id("stCode").filter(has_text=f"slug: {slug}")
    expect(draft).to_contain_text(f"text: {text}", timeout=WAIT_MS)
    page.get_by_role("button", name="Approve draft", exact=True).click()
    expect(page.get_by_text(f"{slug}: revision {revision} approved")).to_be_visible(timeout=WAIT_MS)
    page.goto("/procedures")
    wait_idle(page, page.get_by_role("heading", name="Procedures", exact=True))


def test_admin_views_and_compares_revisions(page: Any, admin_credentials: tuple[str, str]) -> None:
    slug = f"e2e-{uuid4().hex[:8]}"
    _open(page, admin_credentials)
    _upload(page, slug, "First text.", 1)
    _approve(page, slug, 1, "First text.")
    _choose(page, "Procedure", f"E2E {slug} ({slug})")
    expect(_step_text(page, "First text.")).to_be_visible(timeout=WAIT_MS)

    _upload(page, slug, "Second text.", 2)
    expect(_step_text(page, "First text.")).to_be_visible(timeout=WAIT_MS)
    expect(_step_text(page, "Second text.")).to_have_count(0)
    _approve(page, slug, 2, "Second text.")
    _choose(page, "Procedure", f"E2E {slug} ({slug})")
    expect(_step_text(page, "Second text.")).to_be_visible(timeout=WAIT_MS)

    code = page.get_by_test_id("stCode")
    _choose(page, "Show revision", "1")
    expect(code.filter(has_text="text: First text.")).to_have_count(1, timeout=WAIT_MS)

    _choose(page, "Compare revision", "1")
    _choose(page, "With revision", "2")
    marked = page.locator(".lbai-diff")
    expect(marked).to_have_count(1, timeout=WAIT_MS)
    expect(marked.locator("del").filter(has_text="First")).to_have_count(1)
    expect(marked.locator("ins").filter(has_text="Second")).to_have_count(1)


def test_polish_text_is_shown_and_downloaded(page: Any, admin_credentials: tuple[str, str]) -> None:
    slug = f"e2e-pl-{uuid4().hex[:8]}"
    body = YAML.format(slug=slug, title=f"E2E {slug}", text="English step.")
    body += '    text_pl: "Krok testowy."\n'
    _open(page, admin_credentials)
    wait_idle(page, page.get_by_role("button", name="Import procedure", exact=True))
    page.locator('input[type="file"]').set_input_files(
        {"name": f"{slug}.yaml", "mimeType": "application/x-yaml", "buffer": body.encode()}
    )
    expect(page.get_by_text(f"{slug}.yaml", exact=True)).to_be_visible(timeout=WAIT_MS)
    page.get_by_role("button", name="Import procedure", exact=True).click()
    _approve(page, slug, 1, "English step.")
    _choose(page, "Procedure", f"E2E {slug} ({slug})")
    expect(_step_text(page, "Krok testowy.")).to_be_visible(timeout=WAIT_MS)

    with page.expect_download() as download:
        page.get_by_role("button", name="Download as Markdown", exact=True).click()
    assert download.value.suggested_filename == f"procedure-{slug}-r1.md"
    assert "Polish: Krok testowy" in Path(download.value.path()).read_text("utf-8")


def _draft_rows(page: Any, slug: str) -> Any:
    """The rows of *slug* in the To approve list."""
    return page.get_by_test_id("stHorizontalBlock").filter(has_text=f"E2E {slug}")


def _open_to_approve(page: Any) -> None:
    page.goto("/to-approve")
    wait_idle(page, page.get_by_role("heading", name="To approve", exact=True))


def test_an_approved_draft_leaves_the_to_approve_list(
    page: Any, admin_credentials: tuple[str, str]
) -> None:
    slugs = [f"e2e-d{number}-{uuid4().hex[:8]}" for number in range(3)]
    _open(page, admin_credentials)
    for slug in slugs:
        _upload(page, slug, "Text.", 1)
    # The last draft stays, so the list stays on the page.
    for slug in slugs[:-1]:
        _open_to_approve(page)
        expect(_draft_rows(page, slug)).to_have_count(1, timeout=WAIT_MS)
        _approve(page, slug, 1, "Text.")
        _open_to_approve(page)
        expect(_draft_rows(page, slugs[-1])).to_have_count(1, timeout=WAIT_MS)
        expect(_draft_rows(page, slug)).to_have_count(0)
