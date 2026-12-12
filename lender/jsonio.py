"""JSON in and out with the standard library, in the shape orjson had: compact
UTF-8 bytes out, no NaN either way, and every malformed input (invalid UTF-8
and runaway nesting included) raised as JSONDecodeError.

orjson was dropped in December 2026 over unpatched memory-safety and
key-collision flaws (CVE-2026-111182, CVE-2026-111189, CVE-2026-120506)."""

from __future__ import annotations

import json
from typing import Any

JSONDecodeError = json.JSONDecodeError


def dumps(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _no_constant(name: str) -> Any:
    raise JSONDecodeError(f"{name} is not JSON", name, 0)


def loads(data: bytes | bytearray | str) -> Any:
    try:
        return json.loads(data, parse_constant=_no_constant)
    except UnicodeDecodeError as exc:
        raise JSONDecodeError("invalid UTF-8", "", 0) from exc
    except RecursionError as exc:
        raise JSONDecodeError("nested too deeply", "", 0) from exc
