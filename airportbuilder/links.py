"""Ordner-Verknüpfungen: Eine Szenerie bleibt im Backup liegen, X-Plane sieht sie trotzdem in Custom Scenery.

Unter Windows sind es Verbindungen („Junctions“), die ohne Administratorrechte auch auf andere Laufwerke zeigen."""

from __future__ import annotations

import os
import stat
from pathlib import Path


def is_link(p: Path) -> bool:
    try:
        st = os.lstat(p)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0) == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1)


def target(p: Path) -> Path:
    t = os.readlink(p)
    return Path(p).parent / (t[4:] if t.startswith("\\\\?\\") else t)


def make(folder: Path, link: Path) -> None:
    folder, link = Path(os.path.abspath(folder)), Path(link)
    if not folder.is_dir():
        raise ValueError(f"„{folder}“ ist nicht da. Ist das Laufwerk angeschlossen?")
    if os.path.lexists(link):
        raise ValueError(f"„{link}“ gibt es schon.")
    try:
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(folder), str(link))
        else:
            os.symlink(folder, link, target_is_directory=True)
    except OSError as ex:
        raise ValueError("Die Verknüpfung ließ sich nicht anlegen (Netzlaufwerke und FAT-Datenträger können das nicht). "
                         f"Bitte die Orthos stattdessen verschieben. ({ex.strerror or ex})") from ex


def drop(link: Path) -> None:
    """Nur die Verknüpfung entfernen, nie den Inhalt des Ordners dahinter."""
    if not is_link(link):
        raise ValueError(f"„{link}“ ist keine Verknüpfung und bleibt unverändert.")
    if os.name == "nt":
        os.rmdir(link)
    else:
        os.unlink(link)


def same(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def to(root: Path, folder: Path) -> list[Path]:
    """Verknüpfungen in Custom Scenery, die auf diesen Ordner zeigen."""
    try:
        return [d for d in sorted((Path(root) / "Custom Scenery").iterdir()) if is_link(d) and same(d, folder)]
    except OSError:
        return []
