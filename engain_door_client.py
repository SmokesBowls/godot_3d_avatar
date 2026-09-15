"""
engain_door_client.py - thin subprocess client for engain_door.py.

Dragon's bridge calls into engain_door.py as a subprocess, never as an
imported module -- the whole point of the door's CLI/JSON contract
(engain-avatar-audit repo, full audit/09-15-2026-engain-door-contract-v1.md)
was to keep Dragon dependent on that boundary, not on Mettaext/door
internals. This module is the one place that boundary is crossed from
the bridge side, so nothing else in this repo should shell out to
engain_door.py directly or import it as a module.

Only the `query` operation is wired here, deliberately. No automatic
ingest, no source discovery: both stay explicit, caller-supplied
decisions, same as the door's own contract requires. This is the first,
intentionally tiny integration -- proving the door can be reached and
its answer read back, not conversational orchestration.

ENGAIN_ROOT resolution is not this module's job either -- it must
already be set in the calling process's environment (inherited by the
subprocess), matching the door's own "door owns ENGAIN_ROOT resolution"
rule and the existing launch convention
(`ENGAIN_ROOT=... ./launch_dragon3d.sh`).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent
ENGAIN_DOOR_PATH = PROJECT_ROOT / "engain_door.py"

DEFAULT_TIMEOUT_S = 30.0


class EngainDoorClientError(Exception):
    """Raised only for a plumbing failure on this side of the CLI/JSON
    boundary -- the subprocess couldn't be started, timed out, or its
    stdout wasn't valid JSON. A well-formed door response, including an
    ok:false one (INGEST_REQUIRED, SOURCE_STEM_COLLISION, etc.), is
    returned as a normal dict, never raised -- the caller reads `ok` and
    `error` from it like any other door response."""


def query_engain_door(source: str, query: str, timeout: float = DEFAULT_TIMEOUT_S) -> dict[str, Any]:
    """Invoke `engain_door.py query --source <source> --query <query>`
    as a subprocess and return the parsed JSON response.

    Returns the door's own JSON dict unmodified (ok:true with hits, or
    ok:false with an error code such as INGEST_REQUIRED) -- this
    function does not interpret, filter, or summarize it. Interpreting
    evidence is Dragon's job, not this client's.
    """
    cmd = [
        sys.executable,
        str(ENGAIN_DOOR_PATH),
        "query",
        "--source", source,
        "--query", query,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise EngainDoorClientError(
            f"engain_door.py query timed out after {timeout}s"
        ) from exc
    except OSError as exc:
        raise EngainDoorClientError(f"could not invoke engain_door.py: {exc}") from exc

    if result.stderr:
        sys.stderr.write(result.stderr)

    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise EngainDoorClientError(
            "engain_door.py query did not return valid JSON on stdout "
            f"(exit {result.returncode}): {result.stdout[:500]!r}"
        ) from exc
