"""The one place a caller-supplied file path is opened for upload.

Over stdio the server runs on the user's own computer, so a path names one of
their files. Over HTTP the caller is somewhere else and a path would name a file
on the server, including other people's sign-in tokens, so it is refused.

Even over stdio, the server's own settings and sign-in files are never uploaded.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

MAX_UPLOAD_ENV = "BASECAMP_MCP_MAX_UPLOAD_MB"
DEFAULT_MAX_UPLOAD_MB = 100

_PROJECT_ROOT = Path(__file__).resolve().parent
# Process and device files can expose the server's environment and memory.
_SYSTEM_DIRS = ("/proc", "/sys", "/dev")
_OWN_FILES = (
    "oauth_tokens.json",
    "http_oauth.json",
    "http_oauth.tmp",
    "basecamp_fastmcp.log",
    "mcp_cli_server.log",
    "oauth_app.log",
)

_serving_http = False


class UploadRefused(ValueError):
    """A local file that must not, or cannot, be uploaded."""


def refuse_local_files() -> None:
    """Called once when the server starts serving over HTTP."""
    global _serving_http
    _serving_http = True


def _is_remote_call() -> bool:
    if _serving_http:
        return True
    # Also covers HTTP servers started some other way, e.g. `fastmcp run`.
    from fastmcp.server.dependencies import get_http_request

    try:
        get_http_request()
    except RuntimeError:
        return False
    return True


def max_upload_bytes() -> int:
    raw = os.environ.get(MAX_UPLOAD_ENV, "").strip()
    megabytes = int(raw) if raw.isdigit() and int(raw) > 0 else DEFAULT_MAX_UPLOAD_MB
    return megabytes * 1024 * 1024


def _settings_dirs() -> list[Path]:
    from basecamp_mcp_server.cli import default_home_dir, home_dir

    # Both: an override may leave an earlier sign-in behind in the default folder.
    return [home_dir(), default_home_dir()]


def _own_files() -> list[Path]:
    import token_storage

    files = [Path(token_storage.TOKEN_FILE)]
    files += [_PROJECT_ROOT / name for name in _OWN_FILES]
    # python-dotenv searches parent folders, so any .env above the server or the
    # working directory may be the one holding its secrets.
    for start in (_PROJECT_ROOT, Path.cwd()):
        files += [folder / ".env" for folder in (start, *start.parents)]
    for folder in _settings_dirs():
        try:
            files += [entry for entry in folder.iterdir() if entry.is_file()]
        except OSError:
            pass
    return files


def _stat_or_none(path) -> os.stat_result | None:
    try:
        return os.stat(path)
    except OSError:
        return None


def _is_private(real_path: Path, opened: os.stat_result) -> bool:
    # Compare file identity, not names, so links and letter case don't matter.
    def same(candidate, other: os.stat_result) -> bool:
        found = _stat_or_none(candidate)
        return found is not None and os.path.samestat(found, other)

    if any(same(own, opened) for own in _own_files()):
        return True
    settings = [s for s in map(_stat_or_none, _settings_dirs()) if s is not None]
    # Only the folder's own files: it is flat, and it may be set to a broad folder.
    if any(same(real_path.parent, folder) for folder in settings):
        return True
    return any(real_path.is_relative_to(folder) for folder in _SYSTEM_DIRS)


def read_for_upload(file_path: str, max_bytes: int | None = None) -> bytes:
    """Return the file's contents, or raise :class:`UploadRefused`."""
    if _is_remote_call():
        raise UploadRefused(
            "Uploading from a file path is not available over HTTP: the path "
            "would refer to a file on the server, not on your computer."
        )
    limit = max_upload_bytes() if max_bytes is None else max_bytes
    too_big = f"file is larger than the {limit // (1024 * 1024)} MB upload limit"

    real_path = Path(os.path.realpath(file_path))
    # O_NONBLOCK: opening a named pipe must not hang the server.
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(real_path, flags)
    try:
        opened = os.fstat(descriptor)
        # Checked before fdopen, which raises on a folder and leaks the descriptor.
        if not stat.S_ISREG(opened.st_mode):
            raise UploadRefused("only regular files can be uploaded")
        handle = os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise
    with handle:
        if _is_private(real_path, opened):
            raise UploadRefused(
                "that file belongs to the server's own settings or sign-in data "
                "(or is a system file) and is never uploaded"
            )
        if opened.st_size > limit:
            raise UploadRefused(too_big)
        # Read one byte past the limit in case the file grew or misreports its size.
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise UploadRefused(too_big)
    return data
