"""Container entrypoint: run uvicorn as the only process, so it receives SIGTERM.

Logs go to stdout (for `docker logs`) and to rotating files in the configured
log directory, where the in-app admin log viewer reads them.
"""
import logging
import os
import sys
import threading

import uvicorn

from app.core.paths import DATA_ROOT, LOG_DIR
from app.core.redaction import redact_credentials


RAVELRY_CALLBACK = "/api/integrations/ravelry/callback"   # app/ravelry/oauth.py CALLBACK_PATH


class AccessFilter(logging.Filter):
    """Drop health probes and redact tokens that legacy asset URLs carry.

    Only the log record changes, never the request.
    """

    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5:
            client, method, path, version, status = record.args
            if path == "/api/health" and status == 200:
                return False
            if path.startswith(RAVELRY_CALLBACK + "?"):   # its authorization code and state, never written down
                path = RAVELRY_CALLBACK + "?[REDACTED]"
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


ANSWER_WITHIN = 7   # seconds that requests get to finish after SIGTERM
STOP_WITHIN = 8     # then the process ends whatever it is doing: Unraid waits 10 seconds before it kills


def _give_up():
    print(f"Stopped after {STOP_WITHIN} seconds with work unfinished. The next start cleans it up.", file=sys.stderr, flush=True)
    os._exit(1)


class Server(uvicorn.Server):
    def handle_exit(self, sig, frame):
        # A conversion or a check runs in a thread that cannot be interrupted, and Python would wait for it.
        # Nothing is lost by leaving: every change is one transaction, and half-made files are removed at the next start.
        if not self.should_exit:
            timer = threading.Timer(STOP_WITHIN, _give_up)
            timer.daemon = True
            timer.start()
        super().handle_exit(sig, frame)


def claim_data():
    """Hold /data for this server as long as it runs. The locks around files and backups, and the pause after wrong
    passwords, live in this process: a second server on the same folder would know nothing of them."""
    import fcntl
    folder = None
    try:
        folder = os.open(DATA_ROOT, os.O_RDONLY)
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return folder
    except BlockingIOError:
        problem = f"Another Stitch Studio is using {DATA_ROOT}. Stop it first: two must never share one folder."
    except OSError as exc:   # some network file systems have no locks
        problem = (f"{DATA_ROOT} cannot be locked ({exc.strerror or exc}), so a second Stitch Studio could use it unnoticed. "
                   "Keep it on a disk of this computer, not on a network share.")
    if folder is not None:
        os.close(folder)
    sys.exit(f"{problem} Nothing was changed.")


def main():
    if os.environ.get("WEB_CONCURRENCY", "").strip() not in ("", "1"):
        print("WEB_CONCURRENCY is ignored: Stitch Studio always runs as one process.", file=sys.stderr, flush=True)
    claim_data()
    # Run directly, not through uvicorn.run(): that one starts several processes when WEB_CONCURRENCY says so.
    server = Server(uvicorn.Config("main:app", host="0.0.0.0", port=8080, workers=1, log_config=log_config(),
                                   proxy_headers=False,   # only the addresses in TRUSTED_PROXIES are believed, see core/foundation.py
                                   timeout_graceful_shutdown=ANSWER_WITHIN))
    server.run()
    if not server.started:
        sys.exit(3)
    # A backup can still be running in its thread. Python's own way out would first delete its temporary folder, and
    # the backup would note a storage problem that does not exist. Like this the next start sees that it was interrupted.
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
