"""Documents page list: order, paging, total, search, filters, sources, tenant leak.

Marked ``integration``: needs a live PostgreSQL. Skipped if it is unreachable.
The table is shared with other tests, so every test uses a unique source and
asserts on its own rows and on totals filtered by that source.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from factories.db_probe import can_connect
from sqlalchemy import event, text

from config.settings import PoolConfig, get_settings
from core.documents import DocumentPage, DocumentSummary
from core.security import tenant_context
from plugins.relational_db.postgres import PostgreSQLStore, StoreQueryTimedOutError

pytestmark = pytest.mark.integration

BASE_TIME = datetime(2030, 1, 1, tzinfo=UTC)
AddDoc = Callable[..., str]


@pytest.fixture
def store() -> Iterator[PostgreSQLStore]:
    if not can_connect(get_settings().postgres_url):
        pytest.skip("PostgreSQL unavailable")
    s = PostgreSQLStore()
    s.initialize()
    yield s
    s.close()


@pytest.fixture
def prefix() -> str:
    """Leading digit: sorts early, so the 100-source cap does not cut it off."""
    return f"0{uuid.uuid4().hex}"


@pytest.fixture
def tenant_a() -> str:
    return f"tenant-a-{uuid.uuid4().hex}"


@pytest.fixture
def tenant_b() -> str:
    return f"tenant-b-{uuid.uuid4().hex}"


@pytest.fixture
def add_doc(store: PostgreSQLStore, owner_sql: Any) -> Iterator[AddDoc]:
    """Insert a row; set status and ``last_updated`` as the owner; delete at the end."""
    ids: list[str] = []

    def add(
        source: str,
        *,
        tenant: str | None = None,
        title: str = "Title",
        content: str = "Body",
        status: str = "needs_review",
        minutes: int = 0,
        doc_id: str | None = None,
        area: str | None = None,
    ) -> str:
        new_id = doc_id or uuid.uuid4().hex
        store.save_document(
            {
                "id": new_id,
                "title": title,
                "content": content,
                "source": source,
                "source_url": f"https://example.invalid/{new_id}",
            },
            tenant_id=tenant,
        )
        ids.append(new_id)
        owner_sql(
            "x",
            "UPDATE legal_document SET status = :s, last_updated = :t, area = :a WHERE id = :id",
            s=status,
            t=BASE_TIME + timedelta(minutes=minutes),
            a=area,
            id=new_id,
        )
        return new_id

    yield add
    owner_sql("x", "DELETE FROM legal_document WHERE id = ANY(:ids)", ids=ids)


def _ids(page: DocumentPage) -> list[str]:
    return [r.id for r in page.rows]


def _expected_sources(owner_sql: Any, tenant: str | None) -> list[str]:
    """Sources the caller can read, as the store reads them: sorted, at most 100."""
    rows = owner_sql(
        tenant or "x",
        "SELECT DISTINCT source FROM legal_document"
        " WHERE tenant_id IS NULL OR tenant_id = :t ORDER BY source LIMIT 100",
        t=tenant,
    )
    return [r[0] for r in rows]


def test_newest_first_with_id_tie_break(store: PostgreSQLStore, add_doc: AddDoc, prefix: str):
    old = add_doc(prefix, minutes=1, doc_id=f"{prefix}-old")
    tie_low = add_doc(prefix, minutes=5, doc_id=f"{prefix}-a")
    tie_high = add_doc(prefix, minutes=5, doc_id=f"{prefix}-b")
    new = add_doc(prefix, minutes=9, doc_id=f"{prefix}-new")

    page = store.list_documents(source=prefix)

    assert _ids(page) == [new, tie_high, tie_low, old]
    assert page.total == 4


def test_offset_and_limit(store: PostgreSQLStore, add_doc: AddDoc, prefix: str):
    ids = [add_doc(prefix, minutes=i) for i in range(5)]
    newest_first = list(reversed(ids))

    page = store.list_documents(source=prefix, offset=1, limit=2)

    assert _ids(page) == newest_first[1:3]
    assert page.total == 5


def test_offset_past_the_end_keeps_total(store: PostgreSQLStore, add_doc: AddDoc, prefix: str):
    for i in range(3):
        add_doc(prefix, minutes=i)

    page = store.list_documents(source=prefix, offset=100, limit=20)

    assert page.rows == ()
    assert page.total == 3


def test_limit_caps_rows(store: PostgreSQLStore, add_doc: AddDoc, prefix: str):
    for i in range(4):
        add_doc(prefix, minutes=i)

    page = store.list_documents(source=prefix, limit=3)

    assert len(page.rows) == 3
    assert page.total == 4


def test_search_title_and_content(store: PostgreSQLStore, add_doc: AddDoc, prefix: str):
    word = uuid.uuid4().hex
    in_title = add_doc(prefix, title=f"Ustawa {word.upper()}")
    in_content = add_doc(prefix, content=f"tekst {word} koniec")
    add_doc(prefix, title="Inna", content="Nic")

    page = store.list_documents(query=word, source=prefix)

    assert set(_ids(page)) == {in_title, in_content}
    assert page.total == 2


@pytest.mark.parametrize("char", ["%", "_", "/"])
def test_wildcard_characters_match_literally(
    store: PostgreSQLStore, add_doc: AddDoc, prefix: str, char: str
):
    hit = add_doc(prefix, title=f"a{char}b")
    add_doc(prefix, title="axb")
    add_doc(prefix, title="plain")

    page = store.list_documents(query=char, source=prefix)

    assert _ids(page) == [hit]
    assert page.total == 1


def test_source_and_status_filters(store: PostgreSQLStore, add_doc: AddDoc, prefix: str):
    other = f"{prefix}-other"
    review = add_doc(prefix, status="needs_review", minutes=1)
    approved = add_doc(prefix, status="approved", minutes=2)
    add_doc(other, status="approved", minutes=3)

    approved_page = store.list_documents(source=prefix, status="approved")
    review_page = store.list_documents(source=prefix, status="needs_review")
    other_page = store.list_documents(source=other)

    assert _ids(approved_page) == [approved]
    assert approved_page.total == 1
    assert _ids(review_page) == [review]
    assert other_page.total == 1


def test_sources_sorted_distinct_and_capped(
    store: PostgreSQLStore, add_doc: AddDoc, prefix: str, owner_sql: Any
):
    names = [f"{prefix}-c", f"{prefix}-a", f"{prefix}-b"]
    for name in names:
        add_doc(name)
    add_doc(names[0])

    sources = store.list_document_sources()

    assert sources == _expected_sources(owner_sql, None)
    mine = [s for s in sources if s.startswith(prefix)]
    assert set(mine) <= set(names)
    assert mine == sorted(mine)
    assert sources == sorted(sources)
    assert len(sources) <= 100


@pytest.mark.parametrize("own", [False, True])
def test_sources_for_a_reader_leave_out_documents_that_wait_for_review(
    store: PostgreSQLStore, add_doc: AddDoc, prefix: str, tenant_a: str, own: bool
):
    tenant = tenant_a if own else None
    waiting, approved = f"{prefix}-waiting", f"{prefix}-approved"
    add_doc(waiting, tenant=tenant)
    add_doc(approved, tenant=tenant)
    add_doc(approved, tenant=tenant, status="approved")

    reader = store.list_document_sources(tenant_id=tenant, approved_only=True)
    admin = store.list_document_sources(tenant_id=tenant)

    assert [s for s in reader if s.startswith(prefix)] == [approved]
    assert [s for s in admin if s.startswith(prefix)] == [approved, waiting]


def test_summary_has_no_content_or_tenant_and_marks_shared(
    store: PostgreSQLStore, add_doc: AddDoc, prefix: str, tenant_a: str
):
    shared = add_doc(prefix, minutes=1)
    owned = add_doc(prefix, tenant=tenant_a, minutes=2)

    with tenant_context(tenant_a):
        page = store.list_documents(source=prefix)

    by_id = {r.id: r for r in page.rows}
    assert all(isinstance(r, DocumentSummary) for r in page.rows)
    assert all(not hasattr(r, "content") and not hasattr(r, "tenant_id") for r in page.rows)
    assert by_id[shared].shared is True
    assert by_id[owned].shared is False


def _captured_statements(store: PostgreSQLStore, call: Callable[[], object]) -> list[str]:
    statements: list[str] = []

    def capture(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    event.listen(store._engine, "before_cursor_execute", capture)
    try:
        call()
    finally:
        event.remove(store._engine, "before_cursor_execute", capture)
    return statements


def test_row_statement_selects_no_content(store: PostgreSQLStore, add_doc: AddDoc, prefix: str):
    add_doc(prefix, content="secret body")

    with_query = _captured_statements(
        store, lambda: store.list_documents(query="secret", source=prefix)
    )
    no_query = _captured_statements(store, lambda: store.list_documents(source=prefix))

    # "order by" (not "count(") tells the merged rows-plus-count statement apart
    # from the count-only fallback: every rows statement now carries a
    # ``count(*) OVER()`` column (see _list_rows_stmt), so "count(" is always
    # present; a search query also puts "content" in the WHERE clause (it
    # searches title and content), so filtering on "content" would wrongly
    # drop the very statement under test.
    row_stmts = [s for s in with_query if "legal_document" in s and "order by" in s.lower()]
    assert row_stmts
    for stmt in row_stmts:
        select_list = re.split(r"\sFROM\s", stmt, maxsplit=1)[0]
        assert "content" not in select_list
    plain_rows = [s for s in no_query if "legal_document" in s and "order by" in s.lower()]
    assert plain_rows
    for stmt in plain_rows:
        select_list = re.split(r"\sFROM\s", stmt, maxsplit=1)[0]
        assert "content" not in select_list


def _inject_sleep(conn: Any, cursor: Any, statement: str, parameters: Any, *rest: Any) -> Any:
    """Rewrite the merged rows-plus-count statement to also run ``pg_sleep``.

    Only the statement text changes (a literal, not a bound parameter), so the
    existing parameter list and its positions are unaffected.
    """
    if "FROM legal_document" in statement and "count(" in statement.lower():
        statement = statement.replace(
            "FROM legal_document",
            "FROM legal_document, (SELECT pg_sleep(0.5)) AS _slow",
            1,
        )
    return statement, parameters


def test_statement_timeout_cancels_slow_query_without_leaking(
    monkeypatch: pytest.MonkeyPatch, add_doc: AddDoc, prefix: str
):
    """SET LOCAL statement_timeout cancels a slow list query (SQLSTATE 57014) and
    does not leak to a later query reusing the same pooled connection (#333)."""
    add_doc(prefix)
    monkeypatch.setenv("DOCUMENTS_SEARCH_STATEMENT_TIMEOUT_MS", "50")

    slow_store = PostgreSQLStore(pool=PoolConfig(size=1, max_overflow=0))
    slow_store.initialize()
    try:
        assert slow_store._engine is not None

        def _show_timeout() -> str:
            assert slow_store._engine is not None
            with slow_store._engine.connect() as conn:
                return conn.execute(text("SHOW statement_timeout")).scalar_one()

        # list_documents() always reapplies its own SET LOCAL, so calling it again
        # would mask a leak (both the leaked and the correctly-reset value would
        # read the same, freshly-set 50ms). Check the reused connection directly,
        # with an unrelated statement, against this baseline taken before either
        # call, so neither the cancellation (rollback) nor the success (commit)
        # path can leave a leaked setting unnoticed.
        baseline = _show_timeout()

        event.listen(slow_store._engine, "before_cursor_execute", _inject_sleep, retval=True)
        try:
            with pytest.raises(StoreQueryTimedOutError):
                slow_store.list_documents(source=prefix)
        finally:
            event.remove(slow_store._engine, "before_cursor_execute", _inject_sleep)

        after_cancel = _show_timeout()
        assert after_cancel == baseline, (
            f"statement_timeout leaked past the canceled transaction: {after_cancel!r}"
        )

        page = slow_store.list_documents(source=prefix)
        assert page.total == 1

        after_success = _show_timeout()
        assert after_success == baseline, (
            f"statement_timeout leaked past the successful (committed) transaction: "
            f"{after_success!r}"
        )
    finally:
        slow_store.close()


def test_tenant_a_sees_own_and_shared_not_b(
    store: PostgreSQLStore,
    add_doc: AddDoc,
    prefix: str,
    tenant_a: str,
    tenant_b: str,
    owner_sql: Any,
):
    b_source = f"{prefix}-b-only"
    shared = add_doc(prefix, minutes=1)
    own = add_doc(prefix, tenant=tenant_a, minutes=2)
    add_doc(prefix, tenant=tenant_b, minutes=3)
    add_doc(b_source, tenant=tenant_b, title="Tajny tytul B", minutes=4)

    with tenant_context(tenant_a):
        page = store.list_documents(source=prefix)
        b_source_page = store.list_documents(source=b_source)
        search = store.list_documents(query="Tajny tytul B")
        sources = store.list_document_sources()

    assert _ids(page) == [own, shared]
    assert page.total == 2
    assert b_source_page.rows == ()
    assert b_source_page.total == 0
    assert search.rows == ()
    assert search.total == 0
    assert b_source not in sources
    assert sources == _expected_sources(owner_sql, tenant_a)


def test_caller_without_tenant_sees_shared_only(
    store: PostgreSQLStore, add_doc: AddDoc, prefix: str, tenant_a: str, owner_sql: Any
):
    shared = add_doc(prefix, minutes=1)
    add_doc(prefix, tenant=tenant_a, minutes=2)
    add_doc(f"{prefix}-a-only", tenant=tenant_a, minutes=3)

    with tenant_context(None):
        page = store.list_documents(source=prefix)
        sources = store.list_document_sources()

    assert _ids(page) == [shared]
    assert page.total == 1
    assert f"{prefix}-a-only" not in sources
    assert sources == _expected_sources(owner_sql, None)


def test_area_filter_combines_with_search_source_and_status(
    store: PostgreSQLStore, add_doc: AddDoc, prefix: str
):
    hit = add_doc(prefix, area="taxes", status="approved", title="Ulga", minutes=1)
    other_word = add_doc(prefix, area="taxes", status="approved", title="Inne", minutes=2)
    in_review = add_doc(prefix, area="taxes", title="Ulga", minutes=3)
    add_doc(prefix, area="family", status="approved", title="Ulga", minutes=4)
    add_doc(prefix, status="approved", title="Ulga", minutes=5)
    add_doc(f"{prefix}-other", area="taxes", status="approved", title="Ulga", minutes=6)

    by_area = store.list_documents(source=prefix, area="taxes")
    combined = store.list_documents(query="Ulga", source=prefix, status="approved", area="taxes")
    paged = store.list_documents(source=prefix, area="taxes", offset=1, limit=1)
    past_end = store.list_documents(source=prefix, area="taxes", offset=10)

    assert _ids(by_area) == [in_review, other_word, hit]
    assert (_ids(combined), combined.total) == ([hit], 1)
    assert (_ids(paged), paged.total) == ([other_word], 3)
    assert (_ids(past_end), past_end.total) == ([], 3)


def test_date_bounds_combine_with_area_and_status(
    store: PostgreSQLStore, add_doc: AddDoc, prefix: str
):
    add_doc(prefix, area="taxes", status="approved", minutes=1)
    at_from = add_doc(prefix, area="taxes", status="approved", minutes=2)
    add_doc(prefix, area="family", status="approved", minutes=3)
    add_doc(prefix, area="taxes", status="approved", minutes=4)
    everything = store.list_documents(source=prefix)
    bounds = {r.id: r.last_updated for r in everything.rows}
    first = bounds[at_from]
    before = max(bounds.values())

    page = store.list_documents(
        source=prefix,
        area="taxes",
        status="approved",
        updated_from=first,
        updated_before=before,
    )
    past_end = store.list_documents(source=prefix, updated_from=first, offset=10)

    assert (_ids(page), page.total) == ([at_from], 1)
    assert past_end.total == 3


def test_document_back_in_review_keeps_its_area(
    store: PostgreSQLStore, add_doc: AddDoc, prefix: str
):
    doc_id = add_doc(prefix, area="taxes", status="approved")

    store.save_document(
        {
            "id": doc_id,
            "title": "Title",
            "content": "New text",
            "source": prefix,
            "source_url": f"https://example.invalid/{doc_id}",
        }
    )
    page = store.list_documents(source=prefix, status="needs_review", area="taxes")

    assert _ids(page) == [doc_id]


def test_area_filter_hides_another_tenants_rows(
    store: PostgreSQLStore, add_doc: AddDoc, prefix: str, tenant_a: str, tenant_b: str
):
    shared = add_doc(prefix, area="taxes", minutes=1)
    own = add_doc(prefix, tenant=tenant_a, area="taxes", minutes=2)
    add_doc(prefix, tenant=tenant_b, area="taxes", minutes=3)

    with tenant_context(tenant_a):
        page = store.list_documents(source=prefix, area="taxes")

    assert _ids(page) == [own, shared]
    assert page.total == 2
