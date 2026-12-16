"""Container entrypoint: run uvicorn as the only process, so it receives SIGTERM.

Logs go to stdout (for `docker logs`) and to rotating files in the configured
log directory, where the in-app admin log viewer reads them.
"""
import logging

import uvicorn

from app.core.paths import LOG_DIR
from app.core.redaction import redact_credentials


class AccessFilter(logging.Filter):
    """Drop health probes and redact tokens that legacy asset URLs carry.

    Only the log record changes, never the request.
    """

    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5:
            client, method, path, version, status = record.args
            if path == "/api/health" and status == 200:
                return False
            record.args = (client, method, redact_credentials(path), version, status)
        return True


def log_config():
    file_handler = {"class": "logging.handlers.RotatingFileHandler", "formatter": "plain",
                    "filename": str(LOG_DIR / "uvicorn.log"), "maxBytes": 10 * 1024 * 1024,
                    "backupCount": 5, "encoding": "utf-8"}
    console = {"class": "logging.StreamHandler", "formatter": "plain", "stream": "ext://sys.stdout"}
    logger = {"handlers": ["console", "file"], "level": "INFO", "propagate": False}
    return {
        "version": 1, "disable_existing_loggers": False,
        "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(message)s"}},
        "filters": {"access": {"()": AccessFilter}},
        "handlers": {"console": console, "file": file_handler},
        "loggers": {"uvicorn": logger, "uvicorn.access": {**logger, "filters": ["access"]}},
    }


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8080, log_config=log_config(),
                proxy_headers=False,   # only the addresses in TRUSTED_PROXIES are believed, see core/foundation.py
                timeout_graceful_shutdown=8)
