import logging

import pytest

from app.logging_filters import InternalHealthCheckFilter, quiet_internal_health_checks
from app.main import create_app


def _access(client: str, path: str, status: int = 200) -> logging.LogRecord:
    """A record shaped like uvicorn's access log: (client_addr, method, path, http_version, status_code)."""
    return logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 0, '%s - "%s %s HTTP/%s" %d', (client, "GET", path, "1.1", status), None
    )


@pytest.mark.parametrize(
    ("client", "path", "kept"),
    [
        ("10.209.25.178:46220", "/health", False),  # Render's own checker, every 5 seconds
        ("172.16.4.2:5000", "/health", False),
        ("192.168.1.9:5000", "/health", False),
        ("::1:5000", "/health", False),
        ("104.28.212.10:0", "/health", True),  # from outside: the web app's keep-warm cron, the crawl's wake-up
        ("223.235.86.118:0", "/health", True),
        ("10.209.25.178:46220", "/tenders", True),  # only /health is quietened
        ("10.209.25.178:46220", "/health?x=1", True),
        ("not-an-address", "/health", True),
    ],
)
def test_only_internal_health_checks_are_dropped(client, path, kept):
    assert InternalHealthCheckFilter().filter(_access(client, path)) is kept


def test_records_of_another_shape_pass():
    record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 0, "plain message", None, None)
    assert InternalHealthCheckFilter().filter(record) is True


def test_the_app_installs_the_filter_once():
    logger = logging.getLogger("uvicorn.access")
    create_app(start_jobs=False)
    create_app(start_jobs=False)
    quiet_internal_health_checks()
    assert sum(isinstance(f, InternalHealthCheckFilter) for f in logger.filters) == 1
