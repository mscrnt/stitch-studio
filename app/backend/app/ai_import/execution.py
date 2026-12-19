"""Provider registration point. Settings and previews never contact a provider.

The transport slice supplies a handler with ready(config) and enqueue(attempt_id).
There is deliberately no fallback to legacy credentials, model or HTTP endpoint.
"""
handler = None


def ready(config):
    return handler is not None and bool(handler.ready(config))


def enqueue(attempt_id):
    if handler is None:
        raise RuntimeError('Import execution is not configured')
    handler.enqueue(attempt_id)
