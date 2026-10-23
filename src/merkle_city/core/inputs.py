"""Turn user input into ordered merkle leaves (docs/merkle-spec.md, "Leaves").

Only hashes and locators (line numbers, relative paths) leave this module;
input content is never retained.
"""

import os
import stat
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

from merkle_city.core.merkle import LEAF_PREFIX

CHUNK_SIZE = 1 << 20
PATH_LENGTH_BYTES = 4


class TooManyLeavesError(ValueError):
    """The input produced more leaves than the configured cap."""


@dataclass(frozen=True)
class Leaf:
    locator: str
    """Where the leaf came from: `line:<n>` (1-based) or a `/`-separated relative path."""
    hash: bytes


@dataclass(frozen=True)
class DirectoryLeaves:
    leaves: list[Leaf]
    skipped_symlinks: list[str] = field(default_factory=list)
    """Relative paths of symlinks and junctions that were not followed."""


def _check_cap(count: int, max_leaves: int | None) -> None:
    if max_leaves is not None and count > max_leaves:
        raise TooManyLeavesError(f"input has more than {max_leaves} leaves")


def leaves_from_lines(
    data: bytes, *, keep_empty: bool = False, max_leaves: int | None = None
) -> list[Leaf]:
    """One leaf per line. Line terminators (\\n, \\r\\n, \\r) are removed; nothing else is."""
    leaves: list[Leaf] = []
    for number, line in enumerate(data.splitlines(), start=1):
        if not line and not keep_empty:
            continue
        leaves.append(Leaf(f"line:{number}", sha256(LEAF_PREFIX + line).digest()))
        _check_cap(len(leaves), max_leaves)
    return leaves


def file_leaf_hash(relative_path: str, file_path: Path) -> bytes:
    """sha256(0x00 || u32be(len(path)) || path || content), content streamed in chunks."""
    path_bytes = relative_path.encode("utf-8")
    digest = sha256(LEAF_PREFIX)
    digest.update(len(path_bytes).to_bytes(PATH_LENGTH_BYTES, "big"))
    digest.update(path_bytes)
    with file_path.open("rb") as handle:
        while chunk := handle.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.digest()


def leaves_from_directory(
    root: Path, *, max_leaves: int | None = None, exclude: Path | None = None
) -> DirectoryLeaves:
    """One leaf per regular file under `root`, ordered by the UTF-8 bytes of its relative path.

    Symlinks and Windows junctions are never followed and are reported instead. `exclude`
    (typically the output folder, when it lies inside `root`) is skipped with its contents.
    """
    files: list[tuple[bytes, str, Path]] = []
    skipped: list[str] = []
    excluded = exclude.resolve() if exclude else None
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(dirpath)
        if excluded:
            dirnames[:] = [d for d in dirnames if (base / d).resolve() != excluded]
        for name in [*dirnames, *filenames]:
            path = base / name
            relative = path.relative_to(root).as_posix()
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode) or path.is_junction():
                skipped.append(relative)
            elif stat.S_ISREG(mode):
                files.append((relative.encode("utf-8"), relative, path))
                _check_cap(len(files), max_leaves)
    files.sort(key=lambda entry: entry[0])
    leaves = [Leaf(relative, file_leaf_hash(relative, path)) for _, relative, path in files]
    return DirectoryLeaves(leaves, sorted(skipped))
