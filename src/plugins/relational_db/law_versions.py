"""PostgreSQL store of the article versions of shared law (ADR-0020).

The table has no tenant: it holds public law only, and only the indexing job writes it.
Nothing is updated or deleted. Each save of a law is a new build with its own
``recorded_at``, and readers see the newest build.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from sqlalchemy import Engine, func, insert, literal_column, or_, select, text, tuple_
from sqlalchemy.orm import Session, aliased

from core.law_keys import check_law_key
from core.law_versions.build import ArticleVersion, StartBasis, Status, next_start
from core.law_versions.replay import article_order
from core.law_versions.search import InForce, WordMatches
from data.models import LawVersionRow
from plugins.relational_db.search import any_word_query, search_vector, terms_of

__all__ = ["PostgresLawVersionStore"]

# Rows of one INSERT: each carries its text twice, and the parameter limit is 65,535.
_INSERT_ROWS = 200
# Above the OR of any_word_query, so that SQLAlchemy puts parentheses around it.
_MATCH = 7
# One save of a law at a time, so that the comparison with the newest build holds.
_LOCK = text("SELECT pg_advisory_xact_lock(hashtextextended('law_version:' || :law, 0))")


def _newest(law_key: str):
    return (
        select(func.max(LawVersionRow.recorded_at))
        .where(LawVersionRow.law_key == law_key)
        .scalar_subquery()
    )


def _version(row: LawVersionRow) -> ArticleVersion:
    return ArticleVersion(
        row.article,
        row.position,
        row.valid_from,
        row.valid_to,
        row.content,
        Status(row.status),
        row.source,
        StartBasis(row.start_basis),
        row.law_title,
        row.location,
        row.printed_in,
        row.doubt,
    )


def _following():
    """The start of the wording of the same build that begins where the row's one ends.

    The rows that count are those of core.law_versions.build.next_start.
    """
    after = aliased(LawVersionRow)
    return (
        select(after.start_basis)
        .where(
            after.law_key == LawVersionRow.law_key,
            after.recorded_at == LawVersionRow.recorded_at,
            after.article == LawVersionRow.article,
            after.valid_from == LawVersionRow.valid_to,
            or_(after.content.is_not(None), after.start_basis != StartBasis.UNKNOWN.value),
        )
        .limit(1)
        .scalar_subquery()
    )


def _with_following(row: LawVersionRow, basis: str | None) -> InForce:
    return InForce(
        row.law_key, _version(row), row.known_until, StartBasis(basis) if basis else None
    )


class PostgresLawVersionStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(
        self,
        law_key: str,
        versions: list[ArticleVersion],
        known_until: date,
        *,
        may_retract: bool = False,
    ) -> bool:
        """Add a build of the law; ``False`` when it equals the newest one.

        ``known_until`` is the last day whose amendments the build includes. It may move
        back only with ``may_retract``, for a build that read the whole list of amendments.
        """
        check_law_key(law_key)
        if not versions:
            raise ValueError("a build needs at least one version")
        # Outside the lock: the word analysis of a whole law takes seconds.
        vectors = [
            None if v.text is None else search_vector(*terms_of(v.location, v.text))
            for v in versions
        ]
        with Session(self._engine) as session, session.begin():
            session.execute(_LOCK, {"law": law_key})
            stored = session.scalars(
                select(LawVersionRow).where(
                    LawVersionRow.law_key == law_key,
                    LawVersionRow.recorded_at == _newest(law_key),
                )
            ).all()
            same = {(_version(r), r.known_until) for r in stored}
            if same == {(v, known_until) for v in versions}:
                return False
            if stored and min(v.valid_from for v in versions) > min(r.valid_from for r in stored):
                raise ValueError("the build starts later than the stored one")
            if stored and known_until < stored[0].known_until and not may_retract:
                raise ValueError("the build ends earlier than the stored one")
            # now() is the start of the transaction, taken before the lock.
            recorded_at = session.scalar(select(func.clock_timestamp()))
            rows = [
                {
                    "law_key": law_key,
                    "recorded_at": recorded_at,
                    "article": v.article,
                    "position": v.position,
                    "valid_from": v.valid_from,
                    "valid_to": v.valid_to,
                    "known_until": known_until,
                    "content": v.text,
                    "status": v.status.value,
                    "source": v.source,
                    "start_basis": v.start_basis.value,
                    "law_title": v.law_title,
                    "location": v.location,
                    "printed_in": v.printed_in,
                    "doubt": v.doubt,
                    "search_vector": vector,
                }
                for v, vector in zip(versions, vectors, strict=True)
            ]
            for start in range(0, len(rows), _INSERT_ROWS):
                session.execute(insert(LawVersionRow).values(rows[start : start + _INSERT_ROWS]))
        return True

    def at(self, law_key: str, article: str, on: date) -> ArticleVersion | None:
        """The wording of an article on a day, or ``None`` when the day is not covered."""
        check_law_key(law_key)
        statement = select(LawVersionRow).where(
            LawVersionRow.law_key == law_key,
            LawVersionRow.recorded_at == _newest(law_key),
            LawVersionRow.article == article,
            LawVersionRow.valid_from <= on,
            LawVersionRow.known_until >= on,
            (LawVersionRow.valid_to.is_(None)) | (LawVersionRow.valid_to > on),
        )
        with Session(self._engine) as session:
            row = session.scalars(statement).one_or_none()
            return _version(row) if row else None

    def newest(self, law_key: str) -> list[ArticleVersion]:
        """Every version of the newest build of the law; empty when it has none."""
        check_law_key(law_key)
        statement = select(LawVersionRow).where(
            LawVersionRow.law_key == law_key, LawVersionRow.recorded_at == _newest(law_key)
        )
        with Session(self._engine) as session:
            return [_version(row) for row in session.scalars(statement)]

    def build(self, law_key: str) -> tuple[list[ArticleVersion], date] | None:
        """The versions of the newest build of the law and its last covered day, if any."""
        check_law_key(law_key)
        statement = select(LawVersionRow).where(
            LawVersionRow.law_key == law_key, LawVersionRow.recorded_at == _newest(law_key)
        )
        with Session(self._engine) as session:
            rows = list(session.scalars(statement))
        return ([_version(row) for row in rows], rows[0].known_until) if rows else None

    def history(self, law_key: str, article: str) -> list[InForce]:
        """Every wording of an article in the newest build of its law, oldest first."""
        check_law_key(law_key)
        statement = (
            select(LawVersionRow)
            .where(
                LawVersionRow.law_key == law_key,
                LawVersionRow.recorded_at == _newest(law_key),
                LawVersionRow.article == article,
            )
            .order_by(LawVersionRow.valid_from, LawVersionRow.position)
        )
        with Session(self._engine) as session:
            rows = list(session.scalars(statement))
        versions = [_version(row) for row in rows]
        return [
            InForce(row.law_key, version, row.known_until, next_start(version, following))
            for row, version, following in zip(rows, versions, [*versions[1:], None], strict=False)
        ]

    def contents(self, law_key: str, on: date) -> list[tuple[str, str]]:
        """``(article, location)`` of each article of the newest build in force on *on*.

        An article with no text is listed only when it needs review: then it is not known
        whether the law had it. Ordered by article number.
        """
        check_law_key(law_key)
        statement = select(LawVersionRow.article, LawVersionRow.location).where(
            LawVersionRow.law_key == law_key,
            LawVersionRow.recorded_at == _newest(law_key),
            LawVersionRow.valid_from <= on,
            LawVersionRow.known_until >= on,
            (LawVersionRow.valid_to.is_(None)) | (LawVersionRow.valid_to > on),
            or_(LawVersionRow.content.is_not(None), LawVersionRow.status == Status.REVIEW.value),
        )
        with Session(self._engine) as session:
            found = [(article, place) for article, place in session.execute(statement)]
        return sorted(found, key=lambda row: article_order(row[0]))

    def known_until(self) -> date | None:
        """The last day that any law's newest build covers, or ``None`` with no build."""
        build = aliased(LawVersionRow)
        newest = (
            select(func.max(build.recorded_at))
            .where(build.law_key == LawVersionRow.law_key)
            .scalar_subquery()
        )
        statement = select(func.max(LawVersionRow.known_until)).where(
            LawVersionRow.recorded_at == newest
        )
        with Session(self._engine) as session:
            return session.scalar(statement)

    def loaded(self) -> list[tuple[str, str, date]]:
        """``(law_key, title, known_until)`` of the newest build of each law."""
        build = aliased(LawVersionRow)
        newest = (
            select(func.max(build.recorded_at))
            .where(build.law_key == LawVersionRow.law_key)
            .scalar_subquery()
        )
        statement = (
            select(
                LawVersionRow.law_key,
                func.max(LawVersionRow.law_title),
                func.max(LawVersionRow.known_until),
            )
            .where(LawVersionRow.recorded_at == newest)
            .group_by(LawVersionRow.law_key)
            .order_by(LawVersionRow.law_key)
        )
        with Session(self._engine) as session:
            return [(key, title, until) for key, title, until in session.execute(statement)]

    def laws(self, on: date) -> list[tuple[str, str]]:
        """``(law_key, title)`` of each law whose newest build has a wording for *on*."""
        build = aliased(LawVersionRow)
        newest = (
            select(func.max(build.recorded_at))
            .where(build.law_key == LawVersionRow.law_key)
            .scalar_subquery()
        )
        statement = (
            select(LawVersionRow.law_key, func.max(LawVersionRow.law_title))
            .where(
                LawVersionRow.recorded_at == newest,
                # NULL content means the article did not exist then; search skips it.
                LawVersionRow.content.is_not(None),
                LawVersionRow.valid_from <= on,
                LawVersionRow.known_until >= on,
                (LawVersionRow.valid_to.is_(None)) | (LawVersionRow.valid_to > on),
            )
            .group_by(LawVersionRow.law_key)
            .order_by(LawVersionRow.law_key)
        )
        with Session(self._engine) as session:
            return [(key, title) for key, title in session.execute(statement)]

    def word_matches(self, words: Sequence[tuple[str, ...]], on: date) -> WordMatches:
        """The articles in force on *on* that hold a form of any of *words*.

        The rows are ordered by ``ts_rank`` over the length of the article.
        """
        build = aliased(LawVersionRow)
        newest = (
            select(func.max(build.recorded_at))
            .where(build.law_key == LawVersionRow.law_key)
            .scalar_subquery()
        )
        in_force = (
            LawVersionRow.recorded_at == newest,
            LawVersionRow.content.is_not(None),
            LawVersionRow.valid_from <= on,
            LawVersionRow.known_until >= on,
            (LawVersionRow.valid_to.is_(None)) | (LawVersionRow.valid_to > on),
        )
        query = any_word_query(list(words))
        held = [
            LawVersionRow.search_vector.bool_op("@@", precedence=_MATCH)(any_word_query([w]))
            for w in words
        ]
        statement = (
            select(LawVersionRow.law_key, LawVersionRow.article, *held)
            .where(*in_force, LawVersionRow.search_vector.bool_op("@@", precedence=_MATCH)(query))
            .order_by(
                func.ts_rank(LawVersionRow.search_vector, query, literal_column("1")).desc(),
                LawVersionRow.law_key,
                LawVersionRow.position,
            )
        )
        count = select(func.count()).select_from(LawVersionRow).where(*in_force)
        with Session(self._engine) as session:
            return WordMatches(
                session.scalar(count) or 0,
                [
                    ((row[0], row[1]), frozenset(n for n, hit in enumerate(row[2:]) if hit))
                    for row in session.execute(statement)
                ],
            )

    def in_force(self, articles: Sequence[tuple[str, str]], on: date) -> list[InForce]:
        """The wording on *on* of each ``(law_key, article)`` that its newest build covers."""
        if not articles:
            return []
        for law_key, _ in articles:
            check_law_key(law_key)
        build = aliased(LawVersionRow)
        newest = (
            select(func.max(build.recorded_at))
            .where(build.law_key == LawVersionRow.law_key)
            .scalar_subquery()
        )
        statement = select(LawVersionRow, _following()).where(
            tuple_(LawVersionRow.law_key, LawVersionRow.article).in_(list(articles)),
            LawVersionRow.recorded_at == newest,
            LawVersionRow.valid_from <= on,
            LawVersionRow.known_until >= on,
            (LawVersionRow.valid_to.is_(None)) | (LawVersionRow.valid_to > on),
        )
        with Session(self._engine) as session:
            return [_with_following(row, basis) for row, basis in session.execute(statement)]

    def under_review(self) -> list[InForce]:
        """Every wording that needs review in the newest build of each law.

        Ordered by law, article number and start.
        """
        build = aliased(LawVersionRow)
        newest = (
            select(func.max(build.recorded_at))
            .where(build.law_key == LawVersionRow.law_key)
            .scalar_subquery()
        )
        statement = select(LawVersionRow, _following()).where(
            LawVersionRow.recorded_at == newest, LawVersionRow.status == Status.REVIEW.value
        )
        with Session(self._engine) as session:
            found = [_with_following(row, basis) for row, basis in session.execute(statement)]
        return sorted(
            found,
            key=lambda i: (i.law_key, article_order(i.version.article), i.version.valid_from),
        )
