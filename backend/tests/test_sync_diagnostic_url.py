import pytest
from sqlalchemy.engine import make_url
from sync_diagnostic_url import parse_diagnostic_database_url


def test_accepts_loopback_disposable_postgres_url() -> None:
    url = parse_diagnostic_database_url(
        "postgresql+psycopg://qa_user:synthetic@127.0.0.1:5432/se_sync_qa_local"
    )
    assert url.host == "127.0.0.1"
    assert url.database == "se_sync_qa_local"


@pytest.mark.parametrize(
    "query",
    ["host=db.example.invalid", "hostaddr=192.0.2.1", "dbname=other"],
)
def test_rejects_query_parameters_that_can_override_target(query: str) -> None:
    raw = f"postgresql+psycopg://qa_user:synthetic@127.0.0.1:5432/se_sync_qa_local?{query}"
    assert make_url(raw).query
    with pytest.raises(ValueError, match="query parameters"):
        parse_diagnostic_database_url(raw)


def test_rejects_non_loopback_and_non_disposable_targets() -> None:
    with pytest.raises(ValueError, match="127.0.0.1"):
        parse_diagnostic_database_url(
            "postgresql+psycopg://qa_user:synthetic@db.example.invalid/se_sync_qa_local"
        )
    with pytest.raises(ValueError, match="disposable namespace"):
        parse_diagnostic_database_url(
            "postgresql+psycopg://qa_user:synthetic@127.0.0.1:5432/application"
        )
