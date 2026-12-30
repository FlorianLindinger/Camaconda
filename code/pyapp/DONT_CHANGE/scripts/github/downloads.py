"""Open a file or an answer from GitHub, with one clear error for everything that can go wrong on the way.

For the developer tools. The bootstrap (resolve_runtime.py) and compiled apps run without these modules and
have their own.
"""

from __future__ import annotations

import contextlib
import urllib.request
from http.client import HTTPException
from typing import BinaryIO, Generator

from pyapp.DONT_CHANGE.scripts.errors import SetupError

TIMEOUT_SECONDS = 60


@contextlib.contextmanager
def open_download(address: str, failure: str) -> Generator[BinaryIO, None, None]:
    """The open answer of ``address``.

    Parameters
    ----------
    address
        A fixed GitHub address, or one that GitHub's API returned.
    failure
        Starts the message of the SetupError, also if the connection ends or the file cannot be saved.
    """
    request = urllib.request.Request(address, headers={"User-Agent": "PyApp-Template-update"})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            yield response
    except (OSError, HTTPException) as error:  # HTTPException: the connection ended early
        raise SetupError(f"{failure}: {error}") from error
