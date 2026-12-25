"""File sandbox: tools may only touch paths inside folders the user has allowed.

Every path is fully resolved (``..`` segments, symlinks and junctions included) before the
check, and some files are never readable even inside an allowed folder.
"""

from __future__ import annotations

import os
from pathlib import Path

# Never readable, even inside an allowed folder: secrets, version control, environments, databases.
PROTECTED_NAMES = {".git", ".svn", ".hg", "node_modules", ".venv", "venv", "__pycache__", ".ssh", ".gnupg"}
PROTECTED_SUFFIXES = {".pem", ".key", ".pfx", ".p12", ".kdbx", ".db", ".sqlite", ".sqlite3", ".db-wal", ".db-shm"}
PROTECTED_PREFIXES = (".env", "id_rsa", "id_ed25519", "id_ecdsa")


def is_protected(name: str) -> bool:
    lower = name.lower()
    return (
        lower in PROTECTED_NAMES
        or lower.startswith(PROTECTED_PREFIXES)
        or any(lower.endswith(suffix) for suffix in PROTECTED_SUFFIXES)
    )


def _key(path: Path) -> str:
    return os.path.normcase(str(path))


class FileSandbox:
    def __init__(self, roots: list[str], read_only: list[str] | None = None) -> None:
        self.roots = [Path(root).expanduser().resolve() for root in roots]
        # Readable but never writable (the Library of Alexandria).
        self.read_only = [Path(root).expanduser().resolve() for root in read_only or []]

    def _root_of(self, path: Path, *, include_read_only: bool = False) -> Path | None:
        target = _key(path)
        for root in self.roots + (self.read_only if include_read_only else []):
            base = _key(root)
            if target == base or target.startswith(base.rstrip("\\/") + os.sep):
                return root
        return None

    def resolve(self, raw: str) -> Path:
        # Imported here to avoid a cycle: tools.py imports this module.
        from backend.praxis.tools import ToolError

        candidate = Path(raw).expanduser()
        if not self.roots and not (candidate.is_absolute() and self.read_only):
            raise ToolError(
                "No folders are allowed yet. The user can allow one in Settings → Tool permissions."
            )
        if not candidate.is_absolute():
            if len(self.roots) != 1:
                allowed = ", ".join(str(r) for r in self.roots)
                raise ToolError(f"Use a full path inside one of the allowed folders: {allowed}")
            candidate = self.roots[0] / candidate
        try:
            resolved = candidate.resolve(strict=True)
        except FileNotFoundError:
            resolved = candidate.resolve(strict=False)
            if self._root_of(resolved, include_read_only=True) is None:
                raise ToolError(f"'{raw}' is outside the allowed folders") from None
            allowed = "; ".join(str(r) for r in self.roots)
            raise ToolError(f"'{raw}' was not found. Allowed folders: {allowed}") from None
        except OSError as exc:
            raise ToolError(f"'{raw}' cannot be opened: {exc.strerror or exc}") from None

        root = self._root_of(resolved, include_read_only=True)
        if root is None:
            raise ToolError(f"'{raw}' is outside the allowed folders")
        if any(is_protected(part) for part in resolved.relative_to(root).parts):
            raise ToolError(f"'{raw}' is a protected file (secrets, version control or databases)")
        return resolved

    def resolve_for_write(self, raw: str) -> Path:
        """Like ``resolve``, for a path that may not exist yet.

        The nearest existing ancestor is fully resolved (so junctions and symlinks are
        followed), then the remaining, not-yet-existing parts are appended.
        """
        from backend.praxis.tools import ToolError

        if not self.roots:
            raise ToolError("No folders are allowed yet. The user can allow one in Settings → Tool permissions.")
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            if len(self.roots) != 1:
                allowed = ", ".join(str(r) for r in self.roots)
                raise ToolError(f"Use a full path inside one of the allowed folders: {allowed}")
            candidate = self.roots[0] / candidate
        if ".." in candidate.parts:
            candidate = Path(os.path.normpath(candidate))  # collapse before resolving the ancestor

        existing, missing = candidate, []
        while not existing.exists() and existing.parent != existing:
            missing.insert(0, existing.name)
            existing = existing.parent
        try:
            resolved = existing.resolve(strict=True).joinpath(*missing)
        except OSError as exc:
            raise ToolError(f"'{raw}' cannot be opened: {exc.strerror or exc}") from None

        root = self._root_of(resolved)
        if root is None or resolved == root:
            raise ToolError(f"'{raw}' is outside the allowed folders")
        if any(is_protected(part) for part in resolved.relative_to(root).parts):
            raise ToolError(f"'{raw}' is a protected file (secrets, version control or databases)")
        return resolved
