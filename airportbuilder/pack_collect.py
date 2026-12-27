"""Deepdive: Objekte aus mehreren Paketen zu einer Gruppe mit eigenem Namen zusammenfassen und in ein Zielpaket übernehmen."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from . import changes, changes_api, landmark_groups, landmark_import, landmark_pack, landmarks, landmarks_api, links, pack_edit, pack_groups, pack_items, work
from .pack_items import PackInfo

if TYPE_CHECKING:
    from .server import AppState


def _parts(st: "AppState", body: dict) -> list[tuple[PackInfo, list[str]]]:
    from .packtools_api import _open, _touched
    out = []
    for p in body.get("parts") or []:
        info = _open(st, str(p.get("source") or ""), only=_touched(p))
        want, have = list(dict.fromkeys(str(k) for k in p.get("keys") or [])), {i.key for i in info.items}
        if any(k not in have for k in want):
            raise ValueError(f"Diese Auswahl gibt es in „{info.title}“ nicht mehr. Bitte das Paket neu öffnen.")
        if want:
            out.append((info, want))
    if not out:
        raise ValueError("Es ist kein Objekt ausgewählt.")
    return out


def _switch_off(st: "AppState", c: changes.Change, parts: list[tuple[PackInfo, list[str]]], notes: list[str]) -> list[tuple[Path, Path]]:
    """Die übernommenen Objekte gehen in ihren Quellen aus, sonst stünden sie doppelt."""
    from .packtools_api import _out_of_source, _tool, _why_locked
    merges: list[tuple[Path, Path]] = []
    for info, want in parts:
        if info.own:
            continue
        if not links.same(info.folder.parent, st.root / "Custom Scenery"):
            notes.append(f"„{info.title}“ liegt nicht in „Custom Scenery“ und bleibt unverändert.")
        elif why := _why_locked(info.folder):
            notes.append(f"In „{info.title}“ bleiben die Objekte eingeschaltet und stehen damit doppelt. {why}")
        else:
            merges += _out_of_source(c, info, want, _tool(st))
    return merges


def _into_set(st: "AppState", parts: list[tuple[PackInfo, list[str]]], name: str) -> dict:
    """Ins eigene Landmarken-Set. Was dort schon steht, kommt mit in die Gruppe."""
    from .packtools_api import _tool
    _tool(st)
    before, notes, entries, fresh = landmarks.load_state(), [], [], []
    current = landmark_pack.current(st.root)
    try:
        for info, want in parts:
            work.step(info.title)
            if info.own:
                entries += [current[k] for k in want]
                continue
            taken = landmark_import.take(st, info, want, name)
            fresh += [e for e in taken if e["id"] not in {x["id"] for x in fresh}]
            if len(taken) < len(want):
                notes.append(f"{info.title}: {len(want) - len(taken)} Objekte sind doppelt oder ohne Modelldatei und wurden ausgelassen.")
        if not entries and not fresh:
            raise ValueError("Davon lässt sich nichts übernehmen.")
        entries += fresh
        if len({e["id"] for e in entries}) > 1:
            state = landmarks.load_state()
            landmark_groups.store(state, landmark_groups.make(name, entries))
            landmarks.save_state(state)
        ids = list(dict.fromkeys(e["id"] for e in entries))
        built = landmarks_api.api_build(st, {"ids": ids, "title": f"Gruppe {name}"})
        notes += built["skipped"]
        c = changes.load(built["change"])
        try:
            if merges := _switch_off(st, c, parts, notes):
                changes.set_packs(c, [], [], merges, count="Quellen ausgeschaltet")
            work.step()
        except BaseException:
            changes.discard(c)
            raise
        state = landmarks.load_state()                          # steht jetzt in der Änderung
        state["made"] = {k: v for k, v in state["made"].items() if k not in ids}
        landmark_groups.release(state, ids)
        landmarks.save_state(state)
    except BaseException:
        landmarks.save_state(before)
        raise
    return {"change": changes_api.view(c), "notes": notes}


def _into_pack(st: "AppState", parts: list[tuple[PackInfo, list[str]]], name: str, folder: str) -> dict:
    """Als neues Paket, dessen Objekte im Deepdive unter dem Gruppennamen stehen."""
    from .packtools_api import _prepared, _tool
    if any(info.own for info, _ in parts):
        raise ValueError("Objekte aus deinem Landmarken-Set bitte im Set lassen und als Ziel das Landmarken-Set wählen.")
    count = f"{sum(len(w) for _, w in parts)} Objekte aus {len(parts)} Paketen" if len(parts) > 1 else f"{len(parts[0][1])} Objekte aus {parts[0][0].title}"

    def fill(c: changes.Change) -> list[str]:
        notes, made, out = [], [], c.folder / "pakete" / folder
        out.parent.mkdir(parents=True, exist_ok=True)
        for n, (info, want) in enumerate(parts):
            by = {i.key: i for i in info.items}
            to = out if len(parts) == 1 else c.folder / "teile" / str(n)
            to.parent.mkdir(parents=True, exist_ok=True)
            pack_edit.extract(info.folder, [pack_edit.shifted(pack_items.placement(info, k), (by[k].lon, by[k].lat, by[k].heading)) for k in want], to, _tool(st))
            made.append(to)
        if len(made) > 1:
            report = pack_edit.merge(made, out, _tool(st), st.log, {p: info.title for p, (info, _) in zip(made, parts)})
            notes += report.notes
            changes.remove(c.folder / "teile", quiet=True)
        (out / pack_groups.MARK).write_text(json.dumps({"all": name}, ensure_ascii=False), encoding="utf-8")
        changes.set_packs(c, [], [], _switch_off(st, c, parts, notes), [out], count=count)
        return notes
    return _prepared(st, f"Gruppe {name}", fill)


def api_collect(st: "AppState", body: dict) -> dict:
    """{parts: [{source, keys}], name, target: "gruppe" | "set" | "neu"}. „gruppe“ ordnet nur den Deepdive und ändert X-Plane nicht."""
    from .packtools_api import _busy, _new_name
    name = " ".join(str(body.get("name") or "").split())[:60]
    if not name:
        raise ValueError("Bitte einen Namen für die Gruppe eingeben.")
    target = body.get("target")
    if target != "gruppe":
        _busy(st)
        st.log_lines.clear()
    parts = _parts(st, body)
    if target == "gruppe":
        if any(info.own for info, _ in parts):
            raise ValueError("Für Landmarken aus deinem Set bitte als Ziel das Landmarken-Set wählen.")
        return {"group": pack_groups.store(name, [pack_groups.member(info, k) for info, want in parts for k in want]), "name": name}
    if target == "set":
        return _into_set(st, parts, name)
    return _into_pack(st, parts, name, _new_name(st, {"name": name}))


def api_ungroup(st: "AppState", body: dict) -> dict:
    """{parts}: Objekte aus ihren im Deepdive gebildeten Gruppen nehmen."""
    pack_groups.release([pack_groups.member(info, k) for info, want in _parts(st, body) for k in want])
    return {}


ROUTES = {"/api/packs_collect": api_collect, "/api/packs_ungroup": api_ungroup}
