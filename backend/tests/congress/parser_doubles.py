"""Stand-in parsers for testing app/congress/Isolated.py. Run only in its child process."""
import os
import time

from app.congress.Common import SourceError


def hang(_data: bytes) -> str:
    time.sleep(600)
    return "never"


def crash(_data: bytes) -> str:
    os._exit(3)   # the child dies without answering


def explode(_data: bytes) -> str:
    raise ZeroDivisionError("secret detail from the file")


def refuse(_data: bytes) -> str:
    raise SourceError("The filing has 999 pages; reading at most 50")


def echo_pid(_data: bytes) -> int:
    return os.getpid()
