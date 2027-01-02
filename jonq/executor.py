from __future__ import annotations

import asyncio
from contextlib import closing
import os
import subprocess

from jonq.jq_worker_cli import InvalidJSONError, get_worker, get_worker_async
from jonq.json_utils import dumps, loads
from jonq.stream_utils import (
    _extend_results,
    iter_json_array_chunks,
    iter_json_array_chunks_async,
)


def _filter_emits_multiple_values(jq_filter: str) -> bool:
    return jq_filter.lstrip().startswith(".[]")


def _ensure_readable_file(json_path: str | os.PathLike) -> str:
    path = os.fspath(json_path)
    if not os.path.exists(path):
        raise FileNotFoundError(f"Cannot read JSON file: No such file or directory: '{path}'")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Cannot read JSON file: '{path}' is not a file")
    if not os.access(path, os.R_OK):
        raise FileNotFoundError(f"Cannot read JSON file: Permission denied: '{path}'")
    return path


def run_jq_text(jq_filter: str, json_text: str) -> tuple[str, str]:
    try:
        return get_worker(jq_filter).query_text(json_text), ""
    except (InvalidJSONError, UnicodeError) as exc:
        return "", f"Invalid JSON: {exc}"
    except FileNotFoundError:
        return "", "jq is required. Install jq and make sure it is on PATH."
    except (OSError, RuntimeError) as exc:
        return "", f"Error in jq filter: {exc}"


def run_jq_file(json_path: str | os.PathLike, jq_filter: str) -> tuple[str, str]:
    path = _ensure_readable_file(json_path)
    try:
        return get_worker(jq_filter).query_file(path), ""
    except (InvalidJSONError, UnicodeError) as exc:
        return "", f"Invalid JSON: {exc}"
    except FileNotFoundError:
        return "", "jq is required. Install jq and make sure it is on PATH."
    except (OSError, RuntimeError) as exc:
        return "", f"Error in jq filter: {exc}"


def _is_file_argument(value: str | os.PathLike) -> bool:
    # Preserve both historical positional forms. A PathLike is unambiguous.
    return isinstance(value, os.PathLike) or os.path.isfile(value)


def run_jq(arg1, arg2):
    if _is_file_argument(arg1):
        out, error = run_jq_file(arg1, arg2)
        if error:
            raise ValueError(error)
        return out, error
    return run_jq_text(arg1, arg2)


def _stream_wrapper_filter(jq_filter: str) -> str:
    # Wrap in [...] so every input chunk emits exactly one compact JSON array line,
    # even if jq_filter emits zero or multiple values.
    inner = f"[{jq_filter}]" if _filter_emits_multiple_values(jq_filter) else jq_filter
    return f"[ {inner} ]"


def _unwrap_stream_line(raw_line: str) -> str:
    outer = loads(raw_line)
    if not isinstance(outer, list):
        return dumps([outer])
    if not outer:
        return "[]"
    if len(outer) == 1:
        item = outer[0]
        return dumps(item) if isinstance(item, list) else dumps([item])
    merged = []
    for item in outer:
        if isinstance(item, list):
            merged.extend(item)
        else:
            merged.append(item)
    return dumps(merged)


def _close_stream_process(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    try:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def _iter_jq_streaming_sync(json_file, jq_filter, chunk_size=1000):
    """Yield compact JSON arrays using one persistent jq --unbuffered process."""
    wrapped = _stream_wrapper_filter(jq_filter)
    proc = None
    try:
        with closing(iter_json_array_chunks(json_file, chunk_size=chunk_size)) as chunks:
            for chunk_json in chunks:
                if proc is None:
                    try:
                        proc = subprocess.Popen(
                            ["jq", "--unbuffered", "-c", f" {wrapped}"],
                            stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                        )
                    except FileNotFoundError as exc:
                        raise RuntimeError(
                            "jq is required. Install jq and make sure it is on PATH."
                        ) from exc
                assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
                try:
                    proc.stdin.write((chunk_json + "\n").encode("utf-8"))
                    proc.stdin.flush()
                except BrokenPipeError:
                    pass
                raw_out = proc.stdout.readline()
                if not raw_out:
                    proc.wait(timeout=2)
                    err = proc.stderr.read().decode("utf-8", errors="replace").strip()
                    raise RuntimeError(f"Error in jq filter: {err}" if err else "jq exited unexpectedly")
                yield _unwrap_stream_line(raw_out.decode("utf-8").rstrip("\r\n"))
        if proc is not None:
            assert proc.stdin is not None and proc.stderr is not None
            proc.stdin.close()
            proc.wait(timeout=2)
            err = proc.stderr.read().decode("utf-8", errors="replace").strip()
            if proc.returncode or (err and "parse error:" in err):
                raise RuntimeError(f"Error in jq filter: {err or f'jq exited with status {proc.returncode}'}")
    finally:
        _close_stream_process(proc)


def run_jq_streaming(json_file, jq_filter, chunk_size=1000):
    try:
        results = []
        for chunk in _iter_jq_streaming_sync(json_file, jq_filter, chunk_size=chunk_size):
            _extend_results(results, chunk)
        return dumps(results), ""
    except Exception as exc:
        return "", f"Streaming execution error: {exc}"


async def run_jq_text_async(jq_filter: str, json_text: str) -> tuple[str, str]:
    try:
        worker = await get_worker_async(jq_filter)
        return await worker.query_text(json_text), ""
    except (InvalidJSONError, UnicodeError) as exc:
        return "", f"Invalid JSON: {exc}"
    except FileNotFoundError:
        return "", "jq is required. Install jq and make sure it is on PATH."
    except (OSError, RuntimeError) as exc:
        return "", f"Error in jq filter: {exc}"


async def run_jq_file_async(json_path: str | os.PathLike, jq_filter: str) -> tuple[str, str]:
    path = _ensure_readable_file(json_path)
    try:
        worker = await get_worker_async(jq_filter)
        return await worker.query_file(path), ""
    except (InvalidJSONError, UnicodeError) as exc:
        return "", f"Invalid JSON: {exc}"
    except FileNotFoundError:
        return "", "jq is required. Install jq and make sure it is on PATH."
    except (OSError, RuntimeError) as exc:
        return "", f"Error in jq filter: {exc}"


async def run_jq_async(arg1, arg2):
    if _is_file_argument(arg1):
        out, error = await run_jq_file_async(arg1, arg2)
        if error:
            raise ValueError(error)
        return out, error
    return await run_jq_text_async(arg1, arg2)


async def _close_async_stream_process(proc) -> None:
    if proc is None:
        return
    try:
        if proc.stdin and not proc.stdin.is_closing():
            proc.stdin.close()
    except OSError:
        pass
    try:
        await asyncio.wait_for(proc.wait(), timeout=2)
    except (asyncio.TimeoutError, ProcessLookupError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        try:
            await proc.wait()
        except ProcessLookupError:
            pass


async def _read_line_unbounded(reader: asyncio.StreamReader) -> bytes:
    chunks: list[bytes] = []
    while True:
        try:
            part = await reader.readuntil(b"\n")
            chunks.append(part)
            return b"".join(chunks)
        except asyncio.IncompleteReadError as exc:
            if exc.partial:
                chunks.append(exc.partial)
            return b"".join(chunks)
        except asyncio.LimitOverrunError as exc:
            chunks.append(await reader.readexactly(exc.consumed))


async def iter_jq_streaming_async(json_file, jq_filter, chunk_size=1000):
    """Yield compact JSON arrays of matching results through one persistent jq process."""
    wrapped = _stream_wrapper_filter(jq_filter)
    proc = None
    chunks = iter_json_array_chunks_async(json_file, chunk_size=chunk_size)
    try:
        async for chunk_json in chunks:
            if proc is None:
                try:
                    proc = await asyncio.create_subprocess_exec(
                        "jq", "--unbuffered", "-c", f" {wrapped}",
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                except FileNotFoundError as exc:
                    raise RuntimeError(
                        "jq is required. Install jq and make sure it is on PATH."
                    ) from exc
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
            try:
                proc.stdin.write((chunk_json + "\n").encode("utf-8"))
                await proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
            raw_out = await _read_line_unbounded(proc.stdout)
            if not raw_out:
                await proc.wait()
                err = (await proc.stderr.read()).decode("utf-8", errors="replace").strip()
                raise RuntimeError(
                    f"Error in jq filter: {err}" if err else "jq exited unexpectedly"
                )
            yield _unwrap_stream_line(raw_out.decode("utf-8").rstrip("\r\n"))
        if proc is not None:
            assert proc.stdin is not None and proc.stderr is not None
            proc.stdin.close()
            await proc.wait()
            err = (await proc.stderr.read()).decode("utf-8", errors="replace").strip()
            if proc.returncode or (err and "parse error:" in err):
                raise RuntimeError(
                    f"Error in jq filter: {err or f'jq exited with status {proc.returncode}'}"
                )
    finally:
        await chunks.aclose()
        await _close_async_stream_process(proc)


async def run_jq_streaming_async(json_file, jq_filter, chunk_size=1000):
    chunks = iter_jq_streaming_async(json_file, jq_filter, chunk_size=chunk_size)
    results = []
    try:
        async for chunk in chunks:
            _extend_results(results, chunk)
        return dumps(results), ""
    except Exception as exc:
        return "", f"Streaming execution error: {exc}"
    finally:
        await chunks.aclose()
