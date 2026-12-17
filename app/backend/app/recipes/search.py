"""Finding patterns by their name, details, labels and text.

One row per pattern in plain searchable form: lower case, without accents. It is built
from the pattern alone, so private projects, notes and counters cannot turn up, and it
can be built again at any time.
"""
import threading
import unicodedata

from app.core.paths import DATA_DIR
from app.projects import revisions
from app.recipes import details, texts
from app.recipes import files as library

# Letters that have no accent to take off, but that people type without.
_PLAIN = str.maketrans({"ø": "o", "æ": "ae", "œ": "oe", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "ı": "i"})


def fold(text: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char)).translate(_PLAIN)


def terms(search: str) -> list[str]:
    return fold(search[:200]).split()[:10]


def condition(search: str) -> tuple[str, list[str]]:
    """Every word has to be somewhere in the pattern, also inside a longer word. For a query that joins pattern_search s."""
    words = terms(search)
    return "".join(" AND (instr(s.title, ?) OR instr(s.facts, ?) OR instr(s.body, ?))" for _ in words), [word for word in words for _ in range(3)]


def update(conn, recipe_id: str) -> None:
    """Call after every change to a pattern, inside the same transaction."""
    recipe = conn.execute("SELECT title, description FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    if not recipe:
        return
    labels = [row[0] for row in conn.execute(
        "SELECT name FROM tags JOIN recipe_tags ON tag_id=id WHERE recipe_id=? "
        "UNION ALL SELECT name FROM categories JOIN recipe_categories ON category_id=id WHERE recipe_id=?", (recipe_id, recipe_id))]
    stated = details.stated(conn, recipe_id)
    names = [row[0] for row in conn.execute("SELECT filename FROM pattern_originals WHERE recipe_id=? AND origin<>'paste' ORDER BY position LIMIT 100", (recipe_id,))]
    folder = DATA_DIR / recipe_id
    known = conn.execute("SELECT pdf_sha256 FROM pattern_search WHERE recipe_id=?", (recipe_id,)).fetchone()
    recorded = conn.execute("SELECT sha256 FROM pattern_originals WHERE recipe_id=? AND kind='pdf'", (recipe_id,)).fetchone()
    has_pdf = (folder / "recipe.pdf").is_file() and not library._pdf_is_app_generated(folder)
    sha256 = (recorded or known or [""])[0] if has_pdf else ""
    pending = has_pdf and not (sha256 and conn.execute("SELECT 1 FROM pdf_facts WHERE sha256=?", (sha256,)).fetchone())
    text = texts.saved(conn, recipe_id) or texts.extracted(conn, sha256) or {"content": ""}
    conn.execute("INSERT OR REPLACE INTO pattern_search VALUES (?,?,?,?,?,?)", (
        recipe_id, fold(recipe["title"]), fold("\n".join([recipe["description"], *labels, *stated.values(), *names])),
        fold(text["content"]), sha256, int(pending)))


def fill() -> None:
    """At startup: build the rows that are missing, without opening any PDF."""
    from app.projects.service import database

    with database(write=True) as conn:
        for [recipe_id] in conn.execute("SELECT id FROM recipes WHERE deleted_at IS NULL AND id NOT IN (SELECT recipe_id FROM pattern_search)").fetchall():
            update(conn, recipe_id)


def read_pending() -> None:
    """Read the text of PDFs from before this index existed, one at a time, and redraw pages that lost their symbols."""
    from app.projects.service import database

    with database() as conn:
        waiting = [row[0] for row in conn.execute("SELECT recipe_id FROM pattern_search WHERE pending=1 ORDER BY rowid DESC")]
    for recipe_id in waiting:
        path = DATA_DIR / recipe_id / "recipe.pdf"
        try:
            sha256 = library._file_sha256(path)
        except OSError:
            continue   # deleted in the meantime
        facts = texts.read_pdf(path)
        with database(write=True) as conn:
            if not conn.execute("SELECT 1 FROM pattern_search WHERE recipe_id=?", (recipe_id,)).fetchone():
                continue
            texts.remember_pdf(conn, sha256, facts)
            conn.execute("UPDATE pattern_search SET pdf_sha256=? WHERE recipe_id=?", (sha256, recipe_id))
            update(conn, recipe_id)
            redraw = texts.uses_dingbats(conn, sha256) and library.pages_drawn_without_symbols(path.parent)
        if redraw:
            library._convert_pdf_to_pages(path.parent)


def start_reading() -> None:
    threading.Thread(target=read_pending, name="pattern-text", daemon=True).start()


def excerpt(conn, recipe_id: str, search: str) -> str:
    """The first line of the text that has one of the words, for a pattern whose name does not explain why it was found."""
    words = terms(search)
    row = conn.execute("SELECT title FROM pattern_search WHERE recipe_id=?", (recipe_id,)).fetchone()
    if not words or not row or all(word in row["title"] for word in words) or not (text := texts.current(conn, recipe_id)):
        return ""
    for line in text["content"].splitlines():
        place = min((found for word in words if (found := fold(line).find(word)) >= 0), default=None)
        if place is not None:
            start = max(0, place - 60)
            return ("…" if start else "") + line[start:start + 160].strip() + ("…" if len(line) > start + 160 else "")
    return ""
