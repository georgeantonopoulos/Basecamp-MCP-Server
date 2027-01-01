"""Caller-supplied file paths and IDs must not reach further than intended."""

import ast
import asyncio
import os
import socket
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import uvicorn
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

import basecamp_client
import basecamp_fastmcp
import local_files
import token_storage
from basecamp_client import BasecampClient
from basecamp_mcp_server import http_server
from basecamp_retrieval_mcp import retrieval_mcp

ROOT = Path(__file__).resolve().parents[1]
SECRET = b"another-users-refresh-token"
KEY = "k" * 40


def make_client():
    return BasecampClient(access_token="token", account_id="1", user_agent="test", auth_mode="oauth")


@pytest.fixture
def sent(monkeypatch):
    """Record every upload that would have left the machine."""
    bodies = []

    def fake(url, **kwargs):
        body = kwargs.get("data")
        if "files" in kwargs:
            body = kwargs["files"]["logo"][1]
        bodies.append(body.read() if hasattr(body, "read") else body)
        return MagicMock(status_code=204 if "logo" in url else 201, json=lambda: {"attachable_sgid": "s"})

    monkeypatch.setattr(basecamp_client.requests, "post", fake)
    monkeypatch.setattr(basecamp_client.requests, "put", fake)
    return bodies


# --------------------------------------------------------------------- HTTP mode

@pytest.fixture
def http_url(monkeypatch):
    monkeypatch.setattr(basecamp_fastmcp, "_get_basecamp_client", make_client)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    app = http_server.build_app(retrieval_mcp, KEY, "127.0.0.1")
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started:
        assert time.time() < deadline, "server did not start"
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    thread.join(10)


def call_over_http(url, name, arguments):
    async def run():
        transport = StreamableHttpTransport(url, headers={"Authorization": f"Bearer {KEY}"})
        async with Client(transport) as client:
            result = await client.call_tool(
                "call_basecamp_write_tool",
                {"name": name, "arguments": arguments},
                raise_on_error=False,
            )
            return result.content[0].text

    return asyncio.run(run())


@pytest.mark.parametrize(
    "name, extra",
    [("create_attachment", {"name": "x.png"}), ("update_account_logo", {})],
)
def test_http_caller_cannot_upload_a_server_file(http_url, sent, tmp_path, name, extra):
    server_file = tmp_path / "server-file.png"
    server_file.write_bytes(SECRET)

    reply = call_over_http(http_url, name, {"file_path": str(server_file), **extra})

    assert sent == []
    assert "not available over HTTP" in reply


def test_serving_over_http_turns_local_files_off(monkeypatch, sent, tmp_path):
    monkeypatch.setattr(local_files, "_serving_http", False)
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: None)
    http_server.run_app(object(), "127.0.0.1", 0)
    path = tmp_path / "a.txt"
    path.write_text("hello")

    with pytest.raises(local_files.UploadRefused, match="over HTTP"):
        make_client().create_attachment(str(path), "a.txt")
    assert sent == []


# --------------------------------------------------------------------- local mode

def test_local_upload_still_works(sent, tmp_path):
    path = tmp_path / "report.txt"
    path.write_bytes(b"hello")

    assert make_client().create_attachment(str(path), "report.txt") == {"attachable_sgid": "s"}
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"png")
    assert make_client().update_account_logo(str(logo)) is True
    assert sent == [b"hello", b"png"]


def test_upload_size_limit(monkeypatch, sent, tmp_path):
    monkeypatch.setenv(local_files.MAX_UPLOAD_ENV, "1")
    path = tmp_path / "big.bin"
    path.write_bytes(b"0" * (1024 * 1024 + 1))

    with pytest.raises(local_files.UploadRefused, match="1 MB upload limit"):
        make_client().create_attachment(str(path), "big.bin")
    assert sent == []


@pytest.fixture
def private_files(monkeypatch, tmp_path):
    home = tmp_path / "settings"
    home.mkdir()
    monkeypatch.setenv("BASECAMP_MCP_HOME", str(home))
    token_file = tmp_path / "elsewhere" / "tokens.json"
    token_file.parent.mkdir()
    monkeypatch.setattr(token_storage, "TOKEN_FILE", str(token_file))
    work = tmp_path / "project" / "sub"
    work.mkdir(parents=True)
    monkeypatch.chdir(work)
    files = [
        home / ".env",
        home / "http_oauth.json",
        home / "anything-else.txt",
        token_file,
        work / ".env",
        work.parent / ".env",
    ]
    for file in files:
        file.write_bytes(SECRET)
    return files


def test_own_settings_and_sign_in_files_are_refused(private_files, sent, tmp_path):
    disguised = []
    for number, target in enumerate(private_files):
        symlink = tmp_path / f"symlink-{number}.txt"
        symlink.symlink_to(target)
        hardlink = tmp_path / f"hardlink-{number}.txt"
        os.link(target, hardlink)
        disguised += [symlink, hardlink]
    dotted = private_files[0].parent / ".." / "settings" / ".env"

    for path in [*private_files, *disguised, dotted]:
        with pytest.raises(local_files.UploadRefused, match="never uploaded"):
            make_client().create_attachment(str(path), "x")
    assert sent == []


def test_only_regular_files_can_be_uploaded(sent, tmp_path):
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    for path in (pipe, Path("/dev/zero")):
        with pytest.raises(local_files.UploadRefused, match="regular files"):
            make_client().create_attachment(str(path), "x")
    assert sent == []


# --------------------------------------------------------------------- IDs

BAD_IDS = ["../2", "1/..", "1?x=1", "1#a", "1%2F2", " 1", "1\n", "-1", "abc", "１２", "", True]


@pytest.fixture
def no_requests(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError(f"a request was made: {args} {kwargs}")

    for method in ("get", "post", "put", "patch", "delete"):
        monkeypatch.setattr(basecamp_client.requests, method, refuse)


@pytest.mark.parametrize("bad", BAD_IDS)
def test_ids_that_are_not_numbers_never_reach_an_address(no_requests, bad):
    client = make_client()
    for call in (
        lambda: client.get_project(bad),
        lambda: client.get_events("1", bad),
        lambda: client.get_events(recording_id="1", project_id=bad),
        lambda: client.get_gauges(bucket_ids=["1", bad]),
    ):
        with pytest.raises(ValueError, match="numeric Basecamp ID"):
            call()


def test_numbers_are_accepted_as_text_or_integers(monkeypatch):
    seen = []
    monkeypatch.setattr(
        basecamp_client.requests,
        "get",
        lambda url, **kwargs: seen.append(url) or MagicMock(status_code=200, json=lambda: []),
    )
    make_client().get_events(12, "34")
    assert seen == ["https://3.basecampapi.com/1/buckets/12/recordings/34/events.json"]


def test_occurrence_date_must_be_a_date(no_requests):
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        make_client().get_schedule_entry_occurrence("1", "2", "../../3")


@pytest.mark.parametrize("endpoint", ["buckets/../x.json", "a.json?x=1", "a.json#b", "a/%2e%2e/b"])
def test_request_helpers_refuse_unsafe_addresses(no_requests, endpoint):
    client = make_client()
    for method in (client.get, client.post, client.put, client.patch, client.delete):
        with pytest.raises(ValueError, match="unsafe"):
            method(endpoint)


def test_search_reports_a_bad_project_id(monkeypatch, no_requests):
    monkeypatch.setattr(basecamp_fastmcp, "_get_basecamp_client", make_client)
    result = asyncio.run(
        basecamp_fastmcp.call_tool_unwrapped("search_basecamp", {"query": "a", "project_id": "../1"})
    )
    assert "numeric Basecamp ID" in result["message"]


# --------------------------------------------------------------------- guards

def test_everything_placed_in_an_address_is_checked():
    """A method parameter used in a path must be covered by one of the checks."""
    checked_otherwise = {"endpoint", "date", "status"}  # date and status are validated in place
    tree = ast.parse((ROOT / "basecamp_client.py").read_text())
    unchecked = []
    for method in ast.walk(tree):
        if not isinstance(method, ast.FunctionDef):
            continue
        params = {a.arg for a in method.args.args + method.args.kwonlyargs} - {"self"}
        for string in ast.walk(method):
            if not isinstance(string, ast.JoinedStr):
                continue
            text = "".join(p.value for p in string.values if isinstance(p, ast.Constant))
            if "/" not in text and ".json" not in text:
                continue
            for part in string.values:
                if isinstance(part, ast.FormattedValue):
                    names = {n.id for n in ast.walk(part.value) if isinstance(n, ast.Name)}
                    unchecked += [
                        f"{method.name}: {name}"
                        for name in names & params
                        if not name.endswith("_id") and name not in checked_otherwise
                    ]
    assert unchecked == []


def test_only_the_upload_gatekeeper_reads_caller_paths():
    """Tool code must not open files itself; use local_files.read_for_upload."""
    for name in ("basecamp_client.py", "basecamp_fastmcp.py", "basecamp_retrieval_mcp.py", "search_utils.py"):
        tree = ast.parse((ROOT / name).read_text())
        opened = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and getattr(node.func, "id", getattr(node.func, "attr", None)) in {"open", "read_bytes", "read_text"}
        ]
        assert opened == [], f"{name} opens a file at lines {opened}"
