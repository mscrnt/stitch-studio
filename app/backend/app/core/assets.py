"""Who may change files under /data, and when.

Whatever writes, replaces or deletes a file that the database refers to holds one of these
locks from before the file changes until the database says the same. A backup takes both for
the moment in which it copies the database, so the two always belong together.

Order, so that nothing waits in a circle: LIBRARY, then PHOTOS, then a write transaction.
Files are deleted only after the transaction that gave them up, still under the lock.
"""
import os
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

LIBRARY = threading.RLock()   # /data/recipes and /data/revisions. Held for as long as it takes to convert a PDF.
PHOTOS = threading.RLock()    # /data/yarns, /data/stock and /data/branding. Never held for long.


@contextmanager
def everything():
    with LIBRARY, PHOTOS:
        yield


def replace(path: Path, data: bytes) -> None:
    """The old file or the new one, never half of it. Hold the lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(f".{uuid.uuid4().hex}.tmp")
    try:
        staged.write_bytes(data)
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)
