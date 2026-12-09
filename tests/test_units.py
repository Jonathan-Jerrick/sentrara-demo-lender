"""Sealing, the borrower cookie, document ranking, production settings and the site."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.exceptions import InvalidTag
from pydantic import ValidationError

from lender import contract, documents, sealing
from lender.config import Settings, get_settings
from lender.main import create_app
from lender.security import PREFIX, borrower_from_cookie, cookie_value, new_borrower_id


def test_text_opens_only_for_its_own_borrower_and_row() -> None:
    sealed, nonce = sealing.seal("my EMI question", "cust-demo-a", "row-1")
    assert "EMI" not in sealed
    assert sealing.open_sealed(sealed, nonce, "cust-demo-a", "row-1") == "my EMI question"
    for borrower, row in (("cust-demo-b", "row-1"), ("cust-demo-a", "row-2")):
        with pytest.raises(InvalidTag):
            sealing.open_sealed(sealed, nonce, borrower, row)


def test_a_borrower_id_is_random_and_the_cookie_cannot_be_forged() -> None:
    first, second = new_borrower_id(), new_borrower_id()
    assert first != second and first.startswith(PREFIX) and len(first) == len(PREFIX) + 22
    assert borrower_from_cookie(cookie_value(first)) == first
    forged = cookie_value(first).replace(first, second)
    assert borrower_from_cookie(forged) is None
    assert borrower_from_cookie(second) is None
    assert borrower_from_cookie("cust-demo-x.") is None
    assert borrower_from_cookie(None) is None


@pytest.mark.parametrize(
    ("question", "document"),
    [
        ("What is the late payment fee?", "fees"),
        ("How do I close my loan early and get the NOC?", "foreclosure"),
        ("Can I change my EMI date?", "emi-dates"),
        ("How do I change the bank account for my NACH mandate?", "nach"),
        ("What happens to my gold if the price falls?", "gold-loans"),
        ("Who do I complain to if my grievance is not resolved?", "grievances"),
    ],
)
def test_the_right_policy_ranks_first(question: str, document: str) -> None:
    found = documents.search(question)
    assert found and found[0].id.startswith(document + "#")
    assert len(found) <= 3


def test_about_ten_documents_are_loaded() -> None:
    assert len({p.id.split("#")[0] for p in documents.passages()}) == 10


def test_production_refuses_unsafe_settings() -> None:
    good: dict[str, Any] = {
        "env": "production",
        "database_url": "postgresql+asyncpg://lender_app:" + "p" * 24 + "@postgres/lender",
        "data_key": "ab" * 32,
        "sentrara_key": "sentrara_live_x",
    }
    Settings(**good)
    for change in (
        {
            "database_url": "postgresql+asyncpg://lender_app:dev-lender-app-db-password@postgres/lender"
        },
        {"data_key": ""},
        {"sentrara_key": ""},
    ):
        with pytest.raises(ValidationError):
            Settings(**{**good, **change})
    assert Settings(**good).cookie_name("lender_borrower") == "__Host-lender_borrower"
    assert Settings(env="development").cookie_name("lender_borrower") == "lender_borrower"


async def test_strict_transport_security_is_left_to_caddy() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="https://test"
    ) as http:
        answer = await http.get("/api/nothing-here")
    assert "strict-transport-security" not in answer.headers
    assert answer.headers["x-content-type-options"] == "nosniff"


async def test_the_site_is_served_and_nothing_outside_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = tmp_path / "site"
    (site / "assets").mkdir(parents=True)
    (site / "index.html").write_text("<p>shell</p>")
    (site / "assets" / "app-1a2b.js").write_text("run()")
    (tmp_path / "secret.txt").write_text("not served")
    monkeypatch.setenv("LENDER_WEB_ROOT", str(site))
    get_settings.cache_clear()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app()), base_url="http://test"
        ) as http:
            asset = await http.get("/assets/app-1a2b.js")
            inner = await http.get("/my-data")
            escaped = await http.get("/..%2Fsecret.txt")
            api = await http.get("/api/nothing-here")
            posted = await http.post("/nothing-here")
    finally:
        get_settings.cache_clear()
    assert asset.text == "run()"
    assert "immutable" in asset.headers["cache-control"]
    assert asset.headers["content-security-policy"].startswith("default-src 'self'")
    assert inner.text == "<p>shell</p>"
    assert inner.headers["cache-control"] == "no-cache"
    assert escaped.text == "<p>shell</p>"
    assert api.status_code == 404
    assert api.json()["error"]["code"] == "not_found"
    assert posted.status_code == 404


async def test_the_contract_checks_pass_against_an_api_that_answers_like_sentrara(
    sentrara: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    sentrara.refuse = None
    assert await contract.run() == 0
    out = capsys.readouterr().out
    assert "5/5 passed" in out
    # The stand-in streams every answer, so the refusal check says it was not exercised.
    assert "skip: this deployment's policy did not refuse the probe" in out


async def test_a_contract_check_that_finds_a_difference_fails_the_run(
    sentrara: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    sentrara.usage.pop("top_up")
    assert await contract.run() == 1
    assert "FAIL usage_fields: numbers ['top_up']" in capsys.readouterr().out
