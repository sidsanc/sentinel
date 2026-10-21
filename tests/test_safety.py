"""INVARIANT: the test suite refuses to run against anything that is not a test database.

Why it matters: the `pool` fixture empties the alerts table before every test
(`truncate alerts cascade`). `make test-docker` used to point it at the same database the
running app uses, so running the tests silently wiped development data -- and, less
dramatically but just as wrongly, filled it with fake-model rows (25 of them were found
sitting in the figure `make fallback-rate` reports).

The guard is a name check, because a name is the one thing every code path can see before
doing damage. It is deliberately a refusal rather than a convention.

To verify these tests really test something, make `require_test_database` accept anything
and watch them fail.
"""

import pytest

from tests.safety import database_name, require_test_database


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://sentinel:sentinel@postgres:5432/sentinel_test",
        "postgresql://u:p@localhost/test",  # what testcontainers creates
        "postgresql://u:p@localhost:5432/sentinel_migration_test",
    ],
)
def test_test_databases_are_accepted(url: str) -> None:
    require_test_database(url)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://sentinel:sentinel@postgres:5432/sentinel",  # the dev database
        "postgresql://u:p@localhost/postgres",
        "postgresql://u:p@localhost/production",
        "postgresql://u:p@localhost/latest",  # ends in "test" but is not a test database
        "postgresql://u:p@localhost/sentinel_test_backup",
        "postgresql://u:p@localhost",  # no database named at all
    ],
)
def test_anything_else_is_refused(url: str) -> None:
    with pytest.raises(RuntimeError, match="refusing"):
        require_test_database(url)


def test_the_database_name_is_read_from_the_url_path() -> None:
    assert database_name("postgresql://u:p@h:5432/sentinel_test?sslmode=disable") == "sentinel_test"
