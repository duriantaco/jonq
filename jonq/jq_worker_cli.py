from __future__ import annotations

import asyncio
from functools import lru_cache
import json
import os
import subprocess

from jonq.constants import WORKER_CACHE_SIZE


class InvalidJSONError(ValueError):
    """Raised when jq reports malformed or empty JSON input."""


def _command(filter_src: str, json_path: str | os.PathLike | None = None) -> list[str]:
    # A filter such as -1 must be passed as jq source, rather than an option.
    cmd = ["jq", "-c", f" {filter_src}"]
    if json_path is not None:
        cmd.extend(["--", os.fspath(json_path)])
    return cmd


def _result(stdout: bytes, stderr: bytes, returncode: int) -> str:
    err = stderr.decode("utf-8", errors="replace").strip() if stderr else ""
    # jq 1.6 can report JSON parse errors on stderr while still exiting 0.
    if err and "parse error:" in err:
        raise InvalidJSONError(err)
    if returncode:
        raise RuntimeError(err or f"jq exited with status {returncode}")
    return stdout.decode("utf-8").replace("\r\n", "\n").rstrip("\n")


def _file_is_empty_or_whitespace(json_path: str | os.PathLike) -> bool:
    try:
        if os.path.getsize(json_path) == 0:
            return True
        with open(json_path, "r", encoding="utf-8") as fp:
            while chunk := fp.read(4096):
                if chunk.strip():
                    return False
        return True
    except UnicodeError as exc:
        raise InvalidJSONError(str(exc)) from exc


class JQWorker:
    """Run a filter against one complete input document or file at a time."""

    def __init__(self, filter_src: str):
        self.filter = filter_src

    def query(self, obj) -> str:
        return self.query_text(json.dumps(obj, separators=(",", ":")))

    def query_text(self, json_text: str) -> str:
        if not json_text or not json_text.strip():
            raise InvalidJSONError("Expecting value: empty JSON input")
        process = subprocess.run(
            _command(self.filter),
            input=json_text.encode("utf-8"),
            capture_output=True,
        )
        return _result(process.stdout, process.stderr, process.returncode)

    def query_file(self, json_path: str | os.PathLike) -> str:
        process = subprocess.run(
            _command(self.filter, json_path),
            stdin=subprocess.DEVNULL,
            capture_output=True,
        )
        out = _result(process.stdout, process.stderr, process.returncode)
        if not out and _file_is_empty_or_whitespace(json_path):
            raise InvalidJSONError("Expecting value: empty JSON input")
        return out


class AsyncJQWorker:
    """Run one jq process per async query and reap it before returning."""

    def __init__(self, filter_src: str):
        self.filter = filter_src

    async def query(self, obj) -> str:
        return await self.query_text(json.dumps(obj, separators=(",", ":")))

    async def _run_process(self, cmd: list[str], payload: bytes | None) -> str:
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE if payload is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        communication = asyncio.create_task(process.communicate(payload))
        try:
            stdout, stderr = await asyncio.shield(communication)
        except asyncio.CancelledError:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            await communication
            raise
        return _result(stdout, stderr, process.returncode)

    async def query_text(self, json_text: str) -> str:
        if not json_text or not json_text.strip():
            raise InvalidJSONError("Expecting value: empty JSON input")
        return await self._run_process(_command(self.filter), json_text.encode("utf-8"))

    async def query_file(self, json_path: str | os.PathLike) -> str:
        out = await self._run_process(_command(self.filter, json_path), None)
        if not out and await asyncio.to_thread(_file_is_empty_or_whitespace, json_path):
            raise InvalidJSONError("Expecting value: empty JSON input")
        return out


@lru_cache(maxsize=WORKER_CACHE_SIZE)
def get_worker(filter_src: str) -> JQWorker:
    return JQWorker(filter_src)


@lru_cache(maxsize=WORKER_CACHE_SIZE)
def _get_async_worker(filter_src: str) -> AsyncJQWorker:
    return AsyncJQWorker(filter_src)


async def get_worker_async(filter_src: str) -> AsyncJQWorker:
    return _get_async_worker(filter_src)


def _cleanup() -> None:
    get_worker.cache_clear()
    _get_async_worker.cache_clear()


async def _cleanup_async() -> None:
    _get_async_worker.cache_clear()
