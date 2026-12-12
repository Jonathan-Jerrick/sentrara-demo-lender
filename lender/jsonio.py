"""JSON in and out with the standard library, in the shape orjson had: compact
UTF-8 bytes out, no NaN either way, and every malformed input (invalid UTF-8
and runaway nesting included) raised as JSONDecodeError.

orjson was dropped in December 2026 over unpatched memory-safety and
key-collision flaws (CVE-2026-111182, CVE-2026-111189, CVE-2026-120506)."""

from __future__ import annotations

import json
import math
import re
from typing import Any

JSONDecodeError = json.JSONDecodeError


def dumps(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _no_constant(name: str) -> Any:
    raise JSONDecodeError(f"{name} is not JSON", name, 0)


def _finite(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise JSONDecodeError("number out of range", text, 0)
    return value


# A \uD800-\uDFFF escape: the only way a lone surrogate gets into decoded text.
_SURROGATE_ESCAPE = re.compile(r"\\u[dD][89a-fA-F]")


def _check_text(value: Any) -> None:
    if isinstance(value, str):
        value.encode()
    elif isinstance(value, dict):
        for key, item in value.items():
            key.encode()
            _check_text(item)
    elif isinstance(value, list):
        for item in value:
            _check_text(item)


def loads(data: bytes | bytearray | str) -> Any:
    try:
        # UTF-8 only, as orjson was: json alone would also take UTF-16 and -32.
        text = data if isinstance(data, str) else bytes(data).decode()
        value = json.loads(text, parse_constant=_no_constant, parse_float=_finite)
        if _SURROGATE_ESCAPE.search(text):
            _check_text(value)
        return value
    except UnicodeError as exc:
        raise JSONDecodeError("invalid UTF-8 or a lone surrogate", "", 0) from exc
    except RecursionError as exc:
        raise JSONDecodeError("nested too deeply", "", 0) from exc
