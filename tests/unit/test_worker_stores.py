"""Names and URLs that give each xdist worker its own PostgreSQL and Redis database."""

import pytest
from factories.scratch_db import worker_database_name, worker_redis_url


def test_worker_database_name_appends_run_id_and_worker() -> None:
    assert worker_database_name("lawbyai", "ab12cd34", "gw3") == "lawbyai_ab12cd34_gw3"


def test_long_main_name_is_cut_inside_the_main_part() -> None:
    main = "m" * 63
    name = worker_database_name(main, "ab12cd34", "gw0")
    assert len(name.encode()) == 63
    assert name.endswith("_ab12cd34_gw0")
    assert name != main


def test_cut_does_not_split_a_multibyte_character() -> None:
    name = worker_database_name("ł" * 40, "ab12cd34", "gw0")
    assert len(name.encode()) <= 63
    assert name.endswith("_ab12cd34_gw0")


def test_too_long_suffix_is_refused() -> None:
    with pytest.raises(ValueError, match="too long"):
        worker_database_name("lawbyai", "r" * 70, "gw0")


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("redis://h:6379/0", "redis://h:6379/5"),
        ("redis://:pw@h:6379", "redis://:pw@h:6379/5"),
        ("redis://h:6379/0?db=0", "redis://h:6379/5"),
        ("redis://h:6379/0?db=0&socket_timeout=2", "redis://h:6379/5?socket_timeout=2"),
        ("rediss://u:pw@h:6380/1", "rediss://u:pw@h:6380/5"),
        ("unix:///run/redis.sock", "unix:///run/redis.sock?db=5"),
        ("unix:///run/redis.sock?db=0&x=1", "unix:///run/redis.sock?x=1&db=5"),
    ],
)
def test_worker_redis_url_sets_the_database_number(url: str, expected: str) -> None:
    assert worker_redis_url(url, 5) == expected
