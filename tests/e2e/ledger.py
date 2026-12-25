"""Buch über Bedienelemente, Server-Aufrufe und JavaScript-Funktionen: was es gibt und was ein Test wirklich benutzt hat.

Schlüssel eines Elements: „#id“, sonst „#id des nächsten Elternteils [data-name]“ (oder „.klasse“, oder der Elementname).
Bei Vorlagen in den Skripten steht der Elternteil erst im Browser fest, sie heißen „* [data-name]“ und gelten als benutzt,
sobald irgendwo ein Element dieser Form bedient wurde."""
from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "airportbuilder" / "web"
VOID = {"input", "img", "br", "hr", "meta", "link", "source", "col", "wbr"}


def _is_control(tag: str, attrs: dict) -> bool:
    return tag in ("button", "select", "textarea", "summary") or tag == "input" and attrs.get("type") != "hidden" or tag == "a" and "href" in attrs


def _short(tag: str, attrs: dict) -> str:
    data = next((n for n in attrs if n.startswith("data-")), None)
    names = (attrs.get("class") or "").split()
    return f"[{data}]" if data else f".{names[0]}" if names else tag


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.open: list[tuple[str, str | None]] = []
        self.found: set[str] = set()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if _is_control(tag, a):
            parent = next((i for _, i in reversed(self.open) if i), None)
            self.found.add(f"#{a['id']}" if a.get("id") else f"{f'#{parent}' if parent else 'body'} {_short(tag, a)}")
        if tag not in VOID:
            self.open.append((tag, a.get("id")))

    def handle_endtag(self, tag):
        for i in range(len(self.open) - 1, -1, -1):
            if self.open[i][0] == tag:
                del self.open[i:]
                break


_TAG = re.compile(r"<(button|input|select|textarea|summary|a)\b((?:\$\{(?:[^{}]|\{[^{}]*\})*\}|[^>$]|\$(?!\{))*)>")
_ATTR = re.compile(r"([\w-]+)(?:\s*=\s*\"([^\"]*)\"?)?")
_CODE = re.compile(r"\$\{(?:[^{}]|\{[^{}]*\})*\}")


def _templates(text: str) -> set[str]:
    out = set()
    for tag, rest in _TAG.findall(text):
        attrs = dict(_ATTR.findall(_CODE.sub("", rest)))
        if not _is_control(tag, attrs):
            continue
        fixed = attrs.get("id") if re.search(r"\bid=\"[\w-]+\"", rest) else ""
        out.add(f"#{fixed}" if fixed else f"* {_short(tag, attrs)}")
    return out


@lru_cache(maxsize=1)
def _inventory() -> frozenset[str]:
    page = _Page()
    page.feed((WEB / "index.html").read_text(encoding="utf-8"))
    found = set(page.found)
    for f in sorted(WEB.glob("*.js")):
        found |= _templates(f.read_text(encoding="utf-8"))
    return frozenset(found)


def inventory() -> set[str]:
    """Jedes Bedienelement aus index.html und den Vorlagen der Skripte, ohne dass die Seite läuft."""
    return set(_inventory())


class Ledger:
    def __init__(self, known: Iterable[str] | None = None) -> None:
        self.known: set[str] = inventory() if known is None else set(known)
        self.used: set[str] = set()
        self.routes: set[str] = set()
        self.functions: dict[str, bool] = {}        # „datei.js:name“ -> gelaufen?

    def missing(self, exempt: dict[str, str]) -> set[str]:
        """Bekannte Elemente, die niemand bedient hat und die keine Ausnahme sind."""
        shapes = {k.split(" ", 1)[1] for k in self.used if " " in k}
        return {k for k in self.known - self.used - set(exempt) if not (k.startswith("* ") and k[2:] in shapes)}

    def add(self, other: "Ledger", passed: bool = True) -> None:
        """Was ein gescheiterter Test bedient hat, zählt nicht."""
        self.known |= other.known
        if passed:
            self.used |= other.used
            self.routes |= other.routes
        for k, ran in other.functions.items():
            self.functions[k] = self.functions.get(k, False) or (ran and passed)

    def to_json(self) -> dict:
        return {"known": sorted(self.known), "used": sorted(self.used), "routes": sorted(self.routes), "functions": self.functions}

    @classmethod
    def from_json(cls, d: dict) -> "Ledger":
        out = cls(d["known"])
        out.used, out.routes, out.functions = set(d["used"]), set(d["routes"]), dict(d["functions"])
        return out


class Report:
    """Ergebnis eines Testprozesses, als JSON in AB_LEDGER_DIR abgelegt."""

    def __init__(self) -> None:
        self.ledger = Ledger()
        self.collected = 0
        self.passed: list[str] = []
        self.failed: list[str] = []
        self.skipped: list[str] = []

    def write(self) -> None:
        folder = os.environ.get("AB_LEDGER_DIR")
        if folder:
            f = Path(folder) / f"lauf_{os.environ.get('AB_SHARD', '1/1')[0]}_{os.getpid()}.json"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"collected": self.collected, "passed": self.passed, "failed": self.failed, "skipped": self.skipped,
                                     "ledger": self.ledger.to_json()}, ensure_ascii=False), encoding="utf-8")


RUN = Report()
