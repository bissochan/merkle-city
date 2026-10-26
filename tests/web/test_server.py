"""The web builder's API, without Blender: builds are only queued."""

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from merkle_city.core.inputs import leaves_from_lines  # noqa: E402
from merkle_city.core.merkle import merkle_root  # noqa: E402
from merkle_city.web import server  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "CACHE_DIR", tmp_path)
    queued = []
    monkeypatch.setattr(server.BUILDS, "submit", queued.append)
    test = TestClient(server.app)
    test.queued = queued
    return test


def test_text_gives_the_cli_root_and_queues_one_build(client):
    text = "alpha\nbeta\r\ngamma\n"
    reply = client.post("/api/cities", data={"text": text})
    assert reply.status_code == 200, reply.text
    body = reply.json()
    hashes = [leaf.hash for leaf in leaves_from_lines(text.encode())]
    assert body["merkle_root"] == merkle_root(hashes).hex()
    assert body["city"]["leaves"] == 3 and body["city"]["style"]
    assert client.queued == [body["id"]]
    # The same input is the same city: no second build is queued while it waits.
    again = client.post("/api/cities", data={"text": text}).json()
    assert again["id"] == body["id"]
    status = client.get(f"/api/cities/{body['id']}").json()
    assert status["city"]["root"] == body["city"]["root"]


def test_files_are_leaves_named_by_their_relative_path(client, tmp_path):
    files = [("files", ("b.txt", b"B")), ("files", ("sub/a.txt", b"A"))]
    body = client.post("/api/cities", files=files).json()
    folder = tmp_path / "input"
    (folder / "sub").mkdir(parents=True)
    (folder / "b.txt").write_bytes(b"B")
    (folder / "sub" / "a.txt").write_bytes(b"A")
    from merkle_city.core.inputs import leaves_from_directory

    expected = merkle_root([leaf.hash for leaf in leaves_from_directory(folder).leaves])
    assert body["merkle_root"] == expected.hex()


def test_a_bare_root_builds_its_blocks(client):
    root = "07d3cb061c955881b32915295272de60da323b95a216c48adb36558267513679"
    body = client.post("/api/cities", data={"root": root, "blocks": "4"}).json()
    assert body["merkle_root"] == root and body["city"]["blocks"] == 4


@pytest.mark.parametrize(
    "data",
    [{}, {"text": "a", "root": "00" * 32}, {"root": "zz"}, {"root": "00" * 31}],
)
def test_bad_requests_are_refused(client, data):
    assert client.post("/api/cities", data=data).status_code == 400


def test_unsafe_file_names_are_refused(client):
    reply = client.post("/api/cities", files=[("files", ("../evil.txt", b"x"))])
    assert reply.status_code == 400


def test_unknown_cities_and_files_are_not_found(client):
    assert client.get("/api/cities/" + "0" * 64).status_code == 404
    assert client.get("/api/cities/" + "0" * 64 + "/secret.txt").status_code == 404
    assert client.get("/api/health").json()["ok"] is True
