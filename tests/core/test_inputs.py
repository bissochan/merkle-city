import os
from hashlib import sha256

import pytest

from merkle_city.core.inputs import (
    TooManyLeavesError,
    leaves_from_directory,
    leaves_from_lines,
)
from merkle_city.core.merkle import leaf_hash


def test_line_terminators_are_removed_and_nothing_else():
    lf = leaves_from_lines(b"alpha\nbeta \n")
    crlf = leaves_from_lines(b"alpha\r\nbeta \r\n")
    assert [leaf.hash for leaf in lf] == [leaf_hash(b"alpha"), leaf_hash(b"beta ")]
    assert lf == crlf


def test_unicode_is_hashed_as_given():
    nfc = "café".encode()
    nfd = "café".encode()
    assert leaves_from_lines(nfc)[0].hash != leaves_from_lines(nfd)[0].hash


def test_empty_lines_are_skipped_unless_kept():
    data = b"a\n\nb\n"
    assert [leaf.locator for leaf in leaves_from_lines(data)] == ["line:1", "line:3"]
    kept = leaves_from_lines(data, keep_empty=True)
    assert [leaf.locator for leaf in kept] == ["line:1", "line:2", "line:3"]
    assert kept[1].hash == leaf_hash(b"")


def test_line_cap():
    with pytest.raises(TooManyLeavesError):
        leaves_from_lines(b"a\nb\nc\n", max_leaves=2)


def test_file_leaf_binds_path_and_content(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "x.txt").write_bytes(b"data")
    [leaf] = leaves_from_directory(tmp_path).leaves
    assert leaf.locator == "sub/x.txt"
    path = b"sub/x.txt"
    assert leaf.hash == sha256(b"\x00" + len(path).to_bytes(4, "big") + path + b"data").digest()


def test_directory_order_is_utf8_bytes_of_relative_path(tmp_path):
    for name in ["b", "B", "a/z", "é", "a-"]:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(name.encode())
    # Windows is case-insensitive: "b" and "B" are one file there.
    names = sorted({p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()})
    expected = sorted(names, key=lambda name: name.encode())
    assert [leaf.locator for leaf in leaves_from_directory(tmp_path).leaves] == expected


def test_same_content_at_different_paths_gives_different_leaves(tmp_path):
    (tmp_path / "one").write_bytes(b"same")
    (tmp_path / "two").write_bytes(b"same")
    first, second = leaves_from_directory(tmp_path).leaves
    assert first.hash != second.hash


def test_symlinks_are_reported_not_followed(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_bytes(b"x")
    root = tmp_path / "root"
    root.mkdir()
    (root / "real").write_bytes(b"y")
    try:
        os.symlink(outside, root / "link", target_is_directory=True)
    except OSError:
        pytest.skip("creating symlinks needs Developer Mode or admin rights on Windows")
    result = leaves_from_directory(root)
    assert [leaf.locator for leaf in result.leaves] == ["real"]
    assert result.skipped_symlinks == ["link"]


def test_directory_cap(tmp_path):
    for i in range(3):
        (tmp_path / str(i)).write_bytes(b"")
    with pytest.raises(TooManyLeavesError):
        leaves_from_directory(tmp_path, max_leaves=2)
