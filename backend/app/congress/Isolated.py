"""Parse downloaded files in a separate, short-lived process.

PDFs and XML from the House Clerk and SEC EDGAR are untrusted input. Parsing them in a child
process means a parser bug, a decompression bomb or a pathological file can at
worst crash or hang that child: it is killed after a timeout, and on Linux it
also runs under memory and CPU limits. The child only runs the named functions
in _FUNCTIONS, gets bytes in and plain data out, and opens no database or network
connections.
"""
import multiprocessing as mp
import os
from typing import Any

from app.congress.Common import SourceError

PARSE_TIMEOUT_SECONDS = 45
MEMORY_LIMIT_BYTES = 768 * 1024 * 1024

# Name -> (module, function). Checked in the parent, imported in the child.
_FUNCTIONS = {
    "pdf_text": ("app.congress.HouseSource", "_pdf_text"),
    "parse_index": ("app.congress.HouseSource", "_parse_index"),
    "sec13f_info_table": ("app.sec13f.Parse", "_parse_info_table"),
    "sec13f_primary_doc": ("app.sec13f.Parse", "_parse_primary_doc"),
}


def _enabled() -> bool:
    # Tests can turn isolation off to run the parsers in-process.
    return os.environ.get("CONGRESS_ISOLATE_PARSERS", "1") != "0"


def _limit_resources() -> None:
    try:
        import resource  # POSIX only
    except ImportError:
        return
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (PARSE_TIMEOUT_SECONDS + 5, PARSE_TIMEOUT_SECONDS + 5))


def _resolve(target: tuple[str, str]):
    import importlib
    module_name, attr = target
    return getattr(importlib.import_module(module_name), attr)


def _child(conn, target: tuple[str, str], args: tuple) -> None:
    try:
        _limit_resources()
        conn.send(("ok", _resolve(target)(*args)))
    except SourceError as e:
        conn.send(("source_error", str(e)))
    except MemoryError:
        conn.send(("error", "the file needed too much memory"))
    except Exception as e:  # noqa: BLE001 - reported to the parent by type only
        conn.send(("error", f"the parser failed ({type(e).__name__})"))
    finally:
        conn.close()


def run(name: str, *args: Any, timeout: float = PARSE_TIMEOUT_SECONDS) -> Any:
    """Run a whitelisted parser on `args` in a child process. Raises SourceError
    when it fails, runs too long, or the child dies."""
    if name not in _FUNCTIONS:
        raise ValueError(f"unknown parser {name!r}")
    target = _FUNCTIONS[name]
    if not _enabled():
        return _resolve(target)(*args)

    ctx = mp.get_context("spawn")   # no inherited threads, sockets or DB connections
    parent, child = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_child, args=(child, target, args), daemon=True)
    process.start()
    child.close()
    try:
        if not parent.poll(timeout):
            raise SourceError("Reading the file took too long")
        try:
            status, value = parent.recv()
        except EOFError:
            raise SourceError("The file could not be read (the parser stopped)")
    finally:
        process.join(timeout=1)
        if process.is_alive():
            process.kill()
            process.join()
        parent.close()
    if status == "ok":
        return value
    raise SourceError(value if status == "source_error" else f"The file could not be read: {value}")
