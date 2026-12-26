"""Statische Prüfungen für das Menü aus 0.12: index.html, nav.js und die übrigen Skripte passen zusammen."""
import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "airportbuilder" / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
JS = {p.name: p.read_text(encoding="utf-8") for p in sorted(WEB.glob("*.js"))}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.errors, self.elements = [], [], []

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))
        if tag not in VOID:
            self.stack.append((tag, self.getpos()[0]))

    def handle_startendtag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))

    def handle_endtag(self, tag):
        if self.stack and self.stack[-1][0] == tag:
            self.stack.pop()
        else:
            self.errors.append(f"Zeile {self.getpos()[0]}: </{tag}> passt nicht zu {self.stack[-1:]}")


PAGE = Page()
PAGE.feed(HTML)
PAGE.close()
IDS = [a["id"] for _, a in PAGE.elements if "id" in a]


def names(const):
    """Zeichenketten der Konstante aus nav.js, z. B. NAV_VIEWS."""
    body = re.search(rf"const {const} = [\[{{](.*?)[\]}}];", JS["nav.js"], re.S).group(1)
    return re.findall(r'"([\w-]+)"', body)


AREAS, VIEWS, STEPS = names("NAV_AREAS"), names("NAV_VIEWS"), names("NAV_STEPS")


def test_ids_unique():
    assert [i for i, n in Counter(IDS).items() if n > 1] == []


def test_tags_balanced():
    assert PAGE.errors == []
    assert PAGE.stack == []


def test_navigation_targets_exist():
    assert AREAS and VIEWS and STEPS
    missing = [f"step-{s}" for s in STEPS if f"step-{s}" not in IDS]
    missing += [f"tab-{v}" for v in VIEWS if f"tab-{v}" not in IDS]
    missing += [f"area-{a}" for a in AREAS if f"area-{a}" not in IDS]
    assert missing == []
    for _, a in PAGE.elements:
        if "data-go" in a:
            assert a["data-go"] in STEPS + VIEWS, a
        if "data-view" in a:
            assert a["data-view"] in VIEWS, a
        if "data-area" in a:
            assert a["data-area"] in AREAS, a


def test_ids_used_in_js_exist():
    known = set(IDS)
    for src in JS.values():
        known |= set(re.findall(r'\bid=\\?"([\w-]+)"', src))       # in Vorlagen erzeugt
        known |= set(re.findall(r'\.id = "([\w-]+)"', src))
    missing = {(name, i) for name, src in JS.items()       # ein Bindestrich am Ende: Der Rest der Kennung kommt erst zur Laufzeit dazu
               for i in re.findall(r"""\$\$?\(\s*["'`]#([\w-]+)(?=["'`\s.:\[>])""", src)
               if i not in known and not (i.endswith("-") and any(k.startswith(i) for k in known))}
    assert missing == set()


def test_no_old_tabs():
    old = re.compile(r"""\.tabs\b(?!\w)|data-tab|dataset\.tab\b""")
    assert [n for n, src in {**JS, "index.html": HTML}.items() if old.search(src)] == []


def test_navigation_literals_known():
    allowed = {"go": STEPS + VIEWS, "at": STEPS + VIEWS, "goArea": AREAS, "stepInfo": STEPS}
    bad, found = [], 0
    for name, src in JS.items():
        for call in re.finditer(r"(?<![\w.$])(go|goArea|at|stepInfo)\(([^()]*)", src):
            func, args = call.groups()
            # erstes Argument, auch bei go(x ? "a" : "b")
            for lit in re.findall(r"""(?:^\s*|[?:]\s*)["'`]([\w-]+)["'`]""", args.split(",")[0]):
                found += 1
                if lit not in allowed[func]:
                    bad.append(f"{name}: {func}({lit!r})")
    assert bad == []
    assert found


def test_nav_loaded_before_app():
    scripts = [a["src"] for t, a in PAGE.elements if t == "script" and "src" in a]
    assert scripts.index("/static/nav.js") < scripts.index("/static/app.js")
