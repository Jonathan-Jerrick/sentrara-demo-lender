"""The JSON helper writes what orjson wrote and refuses what it refused."""

from __future__ import annotations

import pytest

from lender import jsonio


def test_compact_utf8_output_matches_orjson() -> None:
    assert jsonio.dumps({"a": [1, None], "t": "₹ कब"}) == '{"a":[1,null],"t":"₹ कब"}'.encode()


@pytest.mark.parametrize(
    "raw",
    [
        b'{"a":NaN}',
        b"1e999",
        b'["\\ud800"]',
        b'{"\\udfff":1}',
        '{"a":1}'.encode("utf-16"),
        b"Infinity",
        b"\xff",
        b"[" * 100_000,
        b"",
    ],
)
def test_malformed_input_is_a_decode_error(raw: bytes) -> None:
    with pytest.raises(jsonio.JSONDecodeError):
        jsonio.loads(raw)


def test_a_surrogate_pair_and_large_finite_numbers_still_decode() -> None:
    assert jsonio.loads(b'["\\ud83d\\ude00", 1e308]') == ["\U0001f600", 1e308]
