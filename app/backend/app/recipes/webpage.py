"""The readable text of a web page, for a person to look through before it becomes a pattern.

Scripts are never run and no picture, link or file of the page is followed. The result is
plain text: crochet patterns are full of asterisks that Markdown would take for something else.
Short HTML section labels use heading markers for native reading, without
rendering the rest as Markdown. Instructions inside heading tags remain work.
"""
import re
import unicodedata
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag

from app.core.webdata import load_json, stopped, text
from app.native import as_written
from app.native.wording import work_hint

NEVER = ["script", "style", "noscript", "template", "iframe", "object", "embed", "form", "nav", "footer", "aside", "button", "select",
         "svg", "canvas", "video", "audio", "dialog"]
AROUND = re.compile(r"(^|[\s_-])(comments?|sidebar|share|sharing|social|related|newsletter|cookies?|breadcrumbs?|advert|ads|promo|pagination)([\s_-]|$)", re.I)
APART = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "dl", "table", "blockquote", "figure", "hr"}
LINES = {"div", "section", "article", "main", "header", "li", "tr", "dt", "dd", "figcaption", "address", "caption", "thead", "tbody"}
LEAST = 200          # letters; less is a menu or an error, not a pattern
MOST = 500_000
MOST_NODES = 200_000
# Words of crochet instructions in the languages of this app. Only used to say that a page has none of them.
CROCHET = re.compile(r"\b(sc|dc|hdc|tr|sl ?st|ch|rnds?|rounds?|inc|dec|crochet|amigurumi|hook|fm|lm|stm|hstb|häkel\w*|masche\w*|hekle\w*|runde|"
                     r"maille\w*|crochets?|rang|tour|ganchillo|punto\w*|cadeneta|vuelta|horgol\w*|szem\w*|kör)\b", re.I)


def _short(node,limit):
    inline = ('a','span','strong','em','b','i','u','small','code','br','sup','sub')
    if any(isinstance(child,Tag) and child.name not in inline for child in node.contents):
        return None
    words, length = [], 0
    for part in node.stripped_strings:
        length += len(part) + 1
        if length > limit+1:
            return None
        words.append(part)
    return re.sub(r'\s+', ' ', ' '.join(words))


def _label(node):
    """An HTML label is evidence of a section, unless its words are work or facts.

    The source serializer deliberately pins the existing profile-7 classifier;
    a later parser must not silently change how old web content is prepared.
    """
    value = _short(node,200)
    if not value:
        return False, False
    kind = as_written.classify(value, 'body', None)
    bare_row = kind['type'] == 'row' and kind['rest'] == len(value)
    is_label = (len(value) <= 200 and kind['type'] not in ('row','setup','ref','meta','sizes')
                and not work_hint(value) and not re.search(r'\d',value)
                and not value.endswith(('.', '!')) and not value.startswith('#'))
    return is_label, bare_row


def _inline_label(node):
    """A short, leading bold label ending in ':' can name a section too.

    Known row/setup/fact labels stay on their instructions. A command such as
    'Yarn over:' is not promoted to a heading just because it is bold.
    """
    first = next((child for child in node.contents if isinstance(child,Tag) or str(child).strip()),None)
    if not isinstance(first,Tag) or first.name not in ('strong','b'):
        return None
    value=_short(first,80)
    if (not value or not 1<len(value)<=80 or not value.endswith(':') or work_hint(value)
            or as_written.classify(value,'body',None)['type']!='prose'):
        return None
    return first


def _review_label(node):
    """Keep a short HTML phase label's evidence, even when it names an action.

    The current native reader requires an explicit decision for an ambiguous
    marked command. Numbered work and full instruction sentences stay work.
    """
    value=_short(node,80)
    return bool(value and len(value.split())<=8 and re.fullmatch(r'[A-Za-z][A-Za-z &/-]{1,79}',value)
                and as_written.classify(value,'body',None)['type']=='prose')


def sections(content):
    """Optional source scopes, in Unicode code points, including child sections.

    A person chooses a scope; the default remains the whole page. Long pages
    with more than 200 headings keep their full text without this shortcut.
    """
    headings=list(re.finditer(r'(?m)^(#{1,6}) ([^\n]{1,200})$',content))
    if len(headings)>200:
        return []
    found=[]
    for index,heading in enumerate(headings):
        level=len(heading[1])
        end=next((next_.start() for next_ in headings[index+1:] if len(next_[1])<=level),len(content))
        if heading.start()==0 and end==len(content):
            continue  # identical to the whole-page choice
        found.append({'id':f's{index+1}','title':heading[2],'level':level,'start':heading.start(),'end':end})
    return found


def plain(root: Tag) -> str:
    parts, todo, seen = [], [root], 0
    join_next = None
    split_after = None
    while todo and seen < MOST_NODES:
        node, seen = todo.pop(), seen + 1
        if type(node) is str:
            parts.append(node)
        elif type(node) is NavigableString:   # comments and the like are other types
            parts.append(re.sub(r"\s+", " ", node))
        elif isinstance(node, Tag):
            name = node.name.lower()
            if name == "br":
                parts.append("\n")
            elif name == "pre":
                parts.append("\n\n" + node.get_text() + "\n\n")
            else:
                around = "\n\n" if name in APART else "\n" if name in LINES else ""
                before = around
                if node is split_after:
                    around, split_after = '\n\n', None
                if node is join_next:
                    before, join_next = '', None
                if name in ('h1','h2','h3','h4','h5','h6','p'):
                    is_label, bare_row = _label(node)
                    if name != 'p' and (is_label or _review_label(node)):
                        before += '#' * int(name[1]) + ' '
                    if name == 'p' and (label := _inline_label(node)) is not None:
                        before += '### '
                        split_after = label
                    if bare_row:
                        following = node.next_sibling
                        while isinstance(following,NavigableString) and (type(following) is not NavigableString or not str(following).strip()):
                            following = following.next_sibling
                        if isinstance(following,Tag) and following.name == 'p':
                            around, join_next = ' ', following
                if name == "li":
                    parent = node.parent
                    number = sum(1 for item in node.find_previous_siblings("li", limit=300)) + 1 if parent and parent.name == "ol" else 0
                    before = f"\n{number}. " if number else "\n• "
                elif name in ("td", "th") and node.find_previous_sibling(["td", "th"]):
                    before = " | "
                todo += [around, *reversed(node.contents), before]
    joined = "".join(char for char in "".join(parts) if char == "\n" or unicodedata.category(char) not in ("Cc", "Cs", "Co", "Cn"))
    lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in joined.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join("" if line in ("•", "|") else line for line in lines)).strip()[:MOST]


def _statements(soup) -> list[dict]:
    """Everything the page says about itself for other programs, the outermost first."""
    found, todo = [], []
    for script in soup.find_all("script", type=re.compile(r"^\s*application/ld\+json", re.I)):
        try:
            todo.append(load_json(script.get_text().strip()))
        except ValueError:
            continue
    while todo and len(found) < 1000:
        node = todo.pop(0)
        if isinstance(node, list):
            todo.extend(node[:1000])
        elif isinstance(node, dict):
            found.append(node)
            todo.extend(value for key, value in node.items() if key in ("@graph", "mainEntity", "mainEntityOfPage"))
    return found


def _main(soup) -> Tag:
    for tag in soup.find_all(NEVER):
        tag.decompose()
    for tag in soup.find_all(lambda tag: tag.has_attr("hidden") or tag.get("aria-hidden") == "true"
                             or re.search(r"display\s*:\s*none", tag.get("style") or "")
                             or (tag.name not in ("html", "body", "article", "main") and
                                 AROUND.search(" ".join([*(tag.get("class") or []), tag.get("id") or ""])))):
        if not tag.decomposed:
            tag.decompose()
    size = lambda tag: len(tag.get_text(" ", strip=True))
    body = soup.body or soup
    outer = max(soup.select("main, [role=main]"), key=size, default=body)
    inner = max(soup.select("[itemprop=articleBody], article, .entry-content"), key=size, default=outer)
    # A page can list many short articles; then the one around them is the content.
    best = inner if size(inner) * 2 >= size(outer) else outer
    return best if size(best) * 5 >= size(body) else body


def read(body: bytes, url: str, charset: str | None = None) -> dict:
    """outcome "text" with the title, text and what the page states about itself; or "blocked", "login" or "no_text"."""
    soup = BeautifulSoup(body, "html.parser", from_encoding=charset)
    tags = {}
    for tag in soup.find_all("meta"):
        key, value = tag.get("property") or tag.get("name"), tag.get("content")
        if isinstance(key, str) and isinstance(value, str):
            tags.setdefault(key.lower(), value)
    statements = _statements(soup)
    title = text(tags.get("og:title")) or next((text(item.get("headline")) for item in statements if text(item.get("headline"))), "") \
        or text(soup.title.get_text() if soup.title else "")
    locked = any(str(item.get("isAccessibleForFree", "")).lower() == "false" for item in statements)
    asks_password = soup.find("input", type="password") is not None
    author = next((name for item in statements if (name := text(item.get("author")))), "") or text(tags.get("author"))
    site = text(tags.get("og:site_name")) or (urlsplit(url).hostname or "").removeprefix("www.")
    main = _main(soup)
    pictures = len(main.find_all("img"))
    content = plain(main)
    letters = sum(char.isalpha() for char in content)
    if letters < 5 * LEAST and stopped(title, body):
        return {"outcome": "blocked"}
    if locked or (asks_password and letters < 5 * LEAST):
        return {"outcome": "login"}
    if letters < LEAST:
        return {"outcome": "no_text"}
    return {"outcome": "text", "title": title, "content": content + "\n", "sections":sections(content+'\n'), "pictures": pictures, "crochet": len(CROCHET.findall(content)) >= 3,
            "details": {"source_name": site, "designer": "" if author.startswith(("http:", "https:")) else author}}
