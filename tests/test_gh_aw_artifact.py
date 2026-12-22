"""Focused unit tests for examples/gh-aw/.github/lib/artifact.py (fake HTTP only)."""
from email.message import Message
import importlib.util
import io
import json
from pathlib import Path
import urllib.error
import urllib.request
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT_PY = ROOT / "examples" / "gh-aw" / ".github" / "lib" / "artifact.py"

pytestmark = pytest.mark.skipif(
    not ARTIFACT_PY.exists(), reason="running outside the source tree"
)

API_URL = "https://api.example.test"
REPO = "acme/widget"
TOKEN = "fake-gh-token-for-tests"


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("gh_aw_artifact", ARTIFACT_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _gh_env_and_offline_guard(monkeypatch):
    monkeypatch.setenv("GITHUB_API_URL", API_URL)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GH_TOKEN", TOKEN)

    def _no_network(*args, **kwargs):
        raise AssertionError(f"unexpected real network call: {args!r} {kwargs!r}")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    monkeypatch.setattr(urllib.request, "build_opener", _no_network)


def _make_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _http_error(url, code, msg="", headers=None):
    hdrs = Message()
    for key, value in (headers or {}).items():
        hdrs[key] = value
    return urllib.error.HTTPError(url, code, msg, hdrs, io.BytesIO(b""))


def _fake_api(monkeypatch, mod, responses):
    """Patch mod._api to record URLs and return BytesIO or raise HTTPError."""
    calls = []

    def fake(url):
        calls.append(url)
        item = responses[url]
        if isinstance(item, BaseException):
            raise item
        return io.BytesIO(item)

    monkeypatch.setattr(mod, "_api", fake)
    return calls


def test_newest_builds_url_drops_expired_and_picks_latest(monkeypatch, mod):
    expected_url = (
        f"{API_URL}/repos/{REPO}/actions/artifacts?name=engrim-memory&per_page=100"
    )
    older = {"id": 1, "created_at": "2026-01-01T00:00:00Z", "expired": False}
    newest_live = {"id": 2, "created_at": "2026-02-01T00:00:00Z", "expired": False}
    expired_latest = {"id": 3, "created_at": "2026-03-01T00:00:00Z", "expired": True}
    no_expired_flag = {"id": 4, "created_at": "2026-01-15T00:00:00Z"}
    payload = {"artifacts": [older, expired_latest, newest_live, no_expired_flag]}

    api_calls = _fake_api(
        monkeypatch, mod, {expected_url: json.dumps(payload).encode()}
    )

    result = mod.newest("engrim-memory")

    assert api_calls == [expected_url]
    assert result == newest_live


@pytest.mark.parametrize(
    "payload",
    [
        {
            "artifacts": [
                {"id": 1, "created_at": "2026-01-01T00:00:00Z", "expired": True}
            ]
        },
        {"artifacts": []},
        {},
    ],
    ids=["all-expired", "empty-list", "missing-key"],
)
def test_newest_returns_none_when_no_live_artifacts(monkeypatch, mod, payload):
    expected_url = (
        f"{API_URL}/repos/{REPO}/actions/artifacts?name=engrim-memory&per_page=100"
    )
    api_calls = _fake_api(
        monkeypatch, mod, {expected_url: json.dumps(payload).encode()}
    )

    assert mod.newest("engrim-memory") is None
    assert api_calls == [expected_url]


def test_api_sends_bearer_token_accept_header_and_no_redirect_handler(
    monkeypatch, mod
):
    recorded = {}
    sentinel = io.BytesIO(b"ok")

    class FakeOpener:
        def open(self, req, timeout=None):
            recorded["req"] = req
            recorded["timeout"] = timeout
            return sentinel

    def fake_build_opener(*handlers):
        recorded["handlers"] = handlers
        return FakeOpener()

    monkeypatch.setattr(urllib.request, "build_opener", fake_build_opener)

    url = f"{API_URL}/repos/{REPO}/actions/artifacts"
    resp = mod._api(url)

    assert resp is sentinel
    assert len(recorded["handlers"]) == 1
    assert isinstance(recorded["handlers"][0], mod._NoRedirect)
    assert isinstance(recorded["handlers"][0], urllib.request.HTTPRedirectHandler)

    req = recorded["req"]
    assert isinstance(req, urllib.request.Request)
    assert req.full_url == url
    headers = {k.lower(): v for k, v in req.header_items()}
    assert headers["authorization"] == f"Bearer {TOKEN}"
    assert headers["accept"] == "application/vnd.github+json"
    assert recorded["timeout"] == 60


def test_no_redirect_handler_returns_none(mod):
    handler = mod._NoRedirect()
    req = urllib.request.Request(f"{API_URL}/repos/{REPO}/actions/artifacts/1/zip")
    result = handler.redirect_request(
        req, None, 302, "Found", Message(), "https://blob.example.test/archive.zip"
    )
    assert result is None


def test_download_extracts_memory_db_on_plain_200(monkeypatch, mod, tmp_path):
    archive_url = f"{API_URL}/repos/{REPO}/actions/artifacts/42/zip"
    zip_bytes = _make_zip({"memory.db": b"sqlite-payload", "other.txt": b"ignored"})
    api_calls = _fake_api(monkeypatch, mod, {archive_url: zip_bytes})

    mod.download({"archive_download_url": archive_url}, tmp_path)

    assert api_calls == [archive_url]
    assert (tmp_path / "memory.db").read_bytes() == b"sqlite-payload"
    assert not (tmp_path / "other.txt").exists()


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_download_follows_30x_redirect_with_plain_urlopen_string(
    monkeypatch, mod, tmp_path, code
):
    archive_url = f"{API_URL}/repos/{REPO}/actions/artifacts/42/zip"
    blob_url = "https://blob.example.test/signed/archive.zip?sig=xyz"
    zip_bytes = _make_zip({"memory.db": b"blob-db-bytes"})

    api_calls = _fake_api(
        monkeypatch,
        mod,
        {
            archive_url: _http_error(
                archive_url, code, "Redirect", {"Location": blob_url}
            )
        },
    )
    urlopen_calls = []

    def fake_urlopen(target, timeout=None):
        urlopen_calls.append((target, timeout))
        return io.BytesIO(zip_bytes)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    mod.download({"archive_download_url": archive_url}, tmp_path)

    assert api_calls == [archive_url]
    assert len(urlopen_calls) == 1
    target, timeout = urlopen_calls[0]
    assert isinstance(target, str)
    assert not isinstance(target, urllib.request.Request)
    assert target == blob_url
    assert TOKEN not in target
    assert timeout == 300
    assert (tmp_path / "memory.db").read_bytes() == b"blob-db-bytes"


@pytest.mark.parametrize("code", [304, 403, 404, 500])
def test_download_reraises_non_redirect_http_error(monkeypatch, mod, tmp_path, code):
    archive_url = f"{API_URL}/repos/{REPO}/actions/artifacts/42/zip"
    err = _http_error(
        archive_url, code, "Error", {"Location": "https://blob.example.test/unused"}
    )
    api_calls = _fake_api(monkeypatch, mod, {archive_url: err})

    with pytest.raises(urllib.error.HTTPError) as exc_info:
        mod.download({"archive_download_url": archive_url}, tmp_path)

    assert exc_info.value is err
    assert exc_info.value.code == code
    assert api_calls == [archive_url]
    assert not (tmp_path / "memory.db").exists()


@pytest.mark.parametrize("argv", [[], ["engrim-memory", "out_dir", "extra"]])
def test_main_wrong_arg_count_returns_2(monkeypatch, mod, capsys, argv):
    api_calls = _fake_api(monkeypatch, mod, {})

    rc = mod.main(argv)

    out, err = capsys.readouterr()
    assert rc == 2
    assert out == ""
    assert "artifact.py NAME" in err
    assert api_calls == []


@pytest.mark.parametrize("with_dir", [False, True])
def test_main_no_matching_artifact_returns_3(
    monkeypatch, mod, capsys, tmp_path, with_dir
):
    list_url = f"{API_URL}/repos/{REPO}/actions/artifacts?name=missing&per_page=100"
    api_calls = _fake_api(
        monkeypatch, mod, {list_url: json.dumps({"artifacts": []}).encode()}
    )
    argv = ["missing", str(tmp_path)] if with_dir else ["missing"]

    rc = mod.main(argv)

    out, err = capsys.readouterr()
    assert rc == 3
    assert out == ""
    assert "no unexpired artifact named missing" in err
    assert api_calls == [list_url]
    assert not (tmp_path / "memory.db").exists()


def test_main_name_only_prints_id_and_does_not_download(monkeypatch, mod, capsys):
    list_url = (
        f"{API_URL}/repos/{REPO}/actions/artifacts?name=engrim-memory&per_page=100"
    )
    artifact = {
        "id": 98765,
        "created_at": "2026-04-01T12:00:00Z",
        "expired": False,
        "archive_download_url": f"{API_URL}/repos/{REPO}/actions/artifacts/98765/zip",
        "workflow_run": {"id": 555},
    }
    api_calls = _fake_api(
        monkeypatch, mod, {list_url: json.dumps({"artifacts": [artifact]}).encode()}
    )

    rc = mod.main(["engrim-memory"])

    out, err = capsys.readouterr()
    assert rc == 0
    assert out == "98765\n"
    assert "engrim-memory: artifact 98765, 2026-04-01T12:00:00Z, run 555" in err
    assert api_calls == [list_url]


def test_main_with_dir_downloads_into_dir(monkeypatch, mod, capsys, tmp_path):
    list_url = (
        f"{API_URL}/repos/{REPO}/actions/artifacts?name=engrim-memory&per_page=100"
    )
    archive_url = f"{API_URL}/repos/{REPO}/actions/artifacts/101/zip"
    blob_url = "https://blob.example.test/artifacts/101.zip?sig=xyz"
    artifact = {
        "id": 101,
        "created_at": "2026-04-02T08:30:00Z",
        "expired": False,
        "archive_download_url": archive_url,
        "workflow_run": None,
    }
    zip_bytes = _make_zip({"memory.db": b"main-downloaded-db"})

    api_calls = _fake_api(
        monkeypatch,
        mod,
        {
            list_url: json.dumps({"artifacts": [artifact]}).encode(),
            archive_url: _http_error(archive_url, 302, "Found", {"Location": blob_url}),
        },
    )
    urlopen_calls = []

    def fake_urlopen(target, timeout=None):
        urlopen_calls.append((target, timeout))
        return io.BytesIO(zip_bytes)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    out_dir = tmp_path / "extracted"
    rc = mod.main(["engrim-memory", str(out_dir)])

    out, err = capsys.readouterr()
    assert rc == 0
    assert out == "101\n"
    assert "engrim-memory: artifact 101, 2026-04-02T08:30:00Z, run None" in err
    assert api_calls == [list_url, archive_url]
    assert urlopen_calls == [(blob_url, 300)]
    assert (out_dir / "memory.db").read_bytes() == b"main-downloaded-db"
