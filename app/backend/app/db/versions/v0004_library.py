"""Make room for originals, details and text. No pattern file is read or copied here.

A pattern that was in the library before gets its originals recorded the first time
something is about to change or pin it, with the honest label 'found'.
"""


def apply(conn, snapshots) -> dict:
    count = lambda table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    return {"patterns": count("recipes"), "revision_files_kept": count("pattern_revision_assets"),
            "reading_positions_kept": count("project_positions"),
            "note": "Files of earlier patterns are kept as found; whether they were edited before is not known."}
