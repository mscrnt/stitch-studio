"""Only new requests can have source image views; none are inferred at upgrade."""


def apply(conn, snapshots):
    return {'consents_kept': conn.execute('SELECT COUNT(*) FROM ai_import_consents').fetchone()[0], 'source_image_requests': 0}
