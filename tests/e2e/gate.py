"""Wertet nach dem Lauf der Oberflächentests alles aus: `python -m tests.e2e.gate <Ordner>` endet mit Code 1, wenn etwas fehlt."""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .ledger import Ledger
from .wishes import WISHES

# Element, Aufruf oder Funktion -> Begründung. Nur, was außerhalb des Programms endet.
EXEMPT: dict[str, str] = {
    "/api/bridge/model": "Fragt nur die Erweiterung in Claude Desktop an, nie die Oberfläche; test_claude_ways.py und test_claude.py prüfen es",
    "/api/bridge/propose": "Fragt nur die Erweiterung in Claude Desktop an, nie die Oberfläche; test_claude_ways.py und test_claude.py prüfen es",
    "/api/bridge/view": "Fragt nur die Erweiterung in Claude Desktop an, nie die Oberfläche; test_claude_context.py und test_claude.py prüfen es",
    **dict.fromkeys(("/api/bridge/task", "/api/bridge/object", "/api/bridge/search", "/api/bridge/shot", "/api/bridge/done"),
                    "Fragt nur die Erweiterung in Claude Desktop an, nie die Oberfläche; test_claude_tasks.py prüft es"),
}
# Tests, die nur auf einem System laufen -> Begründung
PLATFORM_ONLY: dict[str, str] = {}
GET_ROUTES = {"/api/state", "/api/log", "/api/route/tile", "/api/route/texture", "/api/mesh", "/api/tex", "/api/photo", "/api/tex_full", "/api/preview"}
TOTAL = 80.0                                    # Mindestabdeckung in Prozent (Zeilen und Zweige)
TARGETS = {**dict.fromkeys(("ortho_api", "landmark_sites", "landmarks_api", "route_api", "update"), 75.0), "changes": 90.0,
           **dict.fromkeys(("instance", "claude_prompt", "claude_desktop"), 90.0),
           **dict.fromkeys(("ortho_fetch", "ortho_encode", "ortho_ahead", "ortho_rate", "fsx", "claude_landmarks", "landmark_group_api", "landmark_import", "packtools_api"), 75.0),
           **dict.fromkeys(("workstate", "claude_tasks", "claude_airport", "claude_routes", "landmark_groups", "pack_edit", "pack_items", "airfield", "forests", "trees"), 90.0)}


def all_routes() -> set[str]:
    from airportbuilder.server import POST_ROUTES
    return set(POST_ROUTES) | GET_ROUTES


@dataclass
class Run:
    expected: int = 0
    passed: set[str] = field(default_factory=set)
    failed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    ledger: Ledger = field(default_factory=Ledger)
    coverage: dict[str, float] = field(default_factory=dict)        # „gesamt“ und je Modul

    @property
    def tests(self) -> int:
        return len(self.passed) + len(self.failed) + len(self.skipped)

    def proves(self, test: str) -> bool:
        """`datei::test` zählt nur, wenn jede Fassung (Parameter) bestanden hat."""
        same = lambda t: t == test or t.startswith(test + "[")                                                   # noqa: E731
        return any(map(same, self.passed)) and not any(map(same, (*self.failed, *self.skipped)))

    def below_target(self) -> list[tuple[str, float, float]]:
        if not self.coverage:                   # ohne Messung keine Aussage: das ist selbst ein Fund
            return [("gesamt", 0.0, TOTAL)]
        out = [("gesamt", self.coverage.get("gesamt", 0.0), TOTAL)] if self.coverage.get("gesamt", 0.0) < TOTAL else []
        here = Path(__file__).resolve().parents[2] / "airportbuilder"
        return out + [(m, self.coverage.get(m, 0.0), need) for m, need in TARGETS.items()
                      if (here / f"{m}.py").is_file() and self.coverage.get(m, 0.0) < need]


def load(folder: Path) -> Run:
    """lauf_*.json der Testprozesse und coverage.json (`coverage json`) aus dem Ordner."""
    run = Run()
    for f in sorted(Path(folder).glob("lauf_*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        run.expected = max(run.expected, d["collected"])
        run.passed |= set(d["passed"])
        run.failed += d["failed"]
        run.skipped += d["skipped"]
        run.ledger.add(Ledger.from_json(d["ledger"]))
    c = Path(folder) / "coverage.json"
    if c.is_file():
        d = json.loads(c.read_text(encoding="utf-8"))
        run.coverage = {Path(k.replace("\\", "/")).stem: round(v["summary"]["percent_covered"], 1) for k, v in d["files"].items()}
        run.coverage["gesamt"] = round(d["totals"]["percent_covered"], 1)
    return run


def problems(run: Run) -> list[str]:
    out = []
    if not run.tests or run.tests < run.expected:
        out.append(f"keine Tests oder zu wenige: {run.tests} statt {run.expected}")
    out += [f"fehlgeschlagen: {t}" for t in run.failed] + [f"übersprungen: {t}" for t in run.skipped if t not in PLATFORM_ONLY]
    out += [f"nie bedient: {c}" for c in sorted(run.ledger.missing(EXEMPT))]
    out += [f"nie aufgerufen: {r}" for r in sorted(all_routes() - run.ledger.routes - set(EXEMPT))]
    out += [f"nie gelaufen: {f}" for f, ran in sorted(run.ledger.functions.items()) if not ran and f not in EXEMPT]
    if not run.ledger.functions:
        out.append("nie gelaufen: keine einzige JavaScript-Funktion gemessen")
    out += [f"Wunsch ohne bestandenen Test: {w} ({t})" for w, t in WISHES if not run.proves(t)]
    out += [f"Ausnahme ohne Begründung: {k}" for k, why in {**EXEMPT, **PLATFORM_ONLY}.items() if len(why) <= 20]
    ran = {f for f, ok in run.ledger.functions.items() if ok}
    out += [f"überflüssige Ausnahme: {k}" for k in EXEMPT if k in run.ledger.used | run.ledger.routes | ran]
    out += [f"Abdeckung {m}: {have} % statt {need} %" for m, have, need in run.below_target()]
    return out


def main(folder: str) -> int:
    found = problems(load(Path(folder)))
    print("\n".join(found) if found else "Alles bedient, alles bestanden.")
    if found:
        print(f"\n{len(found)} Funde: keine Veröffentlichung.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]) if len(sys.argv) == 2 else "Aufruf: python -m tests.e2e.gate <Ordner>")
