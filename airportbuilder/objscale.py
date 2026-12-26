"""OBJ8-Modelle vergrößern oder verkleinern. Eine DSF kennt keinen Maßstab, deshalb werden die Maße in der Datei umgerechnet."""

from __future__ import annotations

from pathlib import Path

# Schlüsselwort -> Stellen der Werte in Metern (gezählt nach dem Schlüsselwort)
_AT = {
    "VT": (0, 1, 2), "VLINE": (0, 1, 2), "VLIGHT": (0, 1, 2), "ATTR_LOD": (0, 1), "LIGHT_CUSTOM": (0, 1, 2), "LIGHT_SPILL_CUSTOM": (0, 1, 2),
    "LIGHT_NAMED": (1, 2, 3), "LIGHT_PARAM": (1, 2, 3), "ANIM_trans": (0, 1, 2, 3, 4, 5), "ANIM_trans_key": (1, 2, 3), "EMITTER": (1, 2, 3),
    "smoke_black": (0, 1, 2), "smoke_white": (0, 1, 2), "MAGNET": (2, 3, 4),
}


def scaled(text: str, factor: float) -> str:
    out = []
    for line in text.split("\n"):
        words = line.split()
        at = _AT.get(words[0]) if words else None
        if at:
            try:
                for i in at:
                    if i + 1 < len(words):
                        words[i + 1] = f"{float(words[i + 1]) * factor:.5f}".rstrip("0").rstrip(".")
            except ValueError:                  # kein Zahlenwert an der Stelle: Zeile bleibt, wie sie ist
                out.append(line)
                continue
            line = " ".join(words)
        out.append(line)
    return "\n".join(out)


def folder(path: Path, factor: float | None) -> None:
    """Alle OBJ in einem (eigenen, frisch kopierten) Ordner umrechnen."""
    if not factor or abs(factor - 1) < 1e-6:
        return
    for f in Path(path).glob("*.obj"):
        text = f.read_text(encoding="utf-8", errors="surrogateescape")
        f.write_text(scaled(text, float(factor)), encoding="utf-8", errors="surrogateescape", newline="\n")
