import ipaddress
import logging


class InternalHealthCheckFilter(logging.Filter):
    """Drops uvicorn access-log lines for GET /health from private addresses.

    Render's own health checker calls /health every 5 seconds from an internal 10.x address, about 17,000 lines a
    day that bury everything else in the logs. Calls from outside (the web app's keep-warm cron, the crawl's
    wake-up) arrive with their public address, because uvicorn runs with --proxy-headers, so they are still logged.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) < 3 or args[2] != "/health":
            return True
        host = str(args[0]).rsplit(":", 1)[0].strip("[]")  # uvicorn formats the client as "host:port"
        try:
            return not ipaddress.ip_address(host).is_private
        except ValueError:
            return True


def quiet_internal_health_checks() -> None:
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, InternalHealthCheckFilter) for f in logger.filters):
        logger.addFilter(InternalHealthCheckFilter())
