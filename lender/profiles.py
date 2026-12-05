"""The loan profiles a visitor picks from. Fictional, and only what the
assistant needs to answer questions about "my loan"."""

from __future__ import annotations

from dataclasses import dataclass

from lender.documents import Passage


@dataclass(frozen=True, slots=True)
class Profile:
    id: str
    title: str
    summary: str
    facts: str
    # The small-allowance application, so its 80% and 100% states come quickly.
    small: bool = False


PROFILES: dict[str, Profile] = {
    p.id: p
    for p in (
        Profile(
            "personal",
            "Personal loan",
            "₹3,00,000 over 36 months",
            "Personal loan LN-PL-20481 of ₹3,00,000 at 13.5% fixed for 36 months. EMI ₹10,190 on "
            "the 5th by NACH. 9 of 36 EMIs paid. Outstanding principal ₹2,34,600.",
        ),
        Profile(
            "home",
            "Home loan",
            "₹45,00,000 over 20 years",
            "Home loan LN-HL-77310 of ₹45,00,000, floating at repo + 2.75% (now 9.25%), 240 "
            "months. EMI ₹41,215 on the 10th. 30 EMIs paid. Outstanding principal ₹42,18,900.",
        ),
        Profile(
            "gold",
            "Gold loan",
            "₹1,20,000 against 28 g",
            "Gold loan LN-GL-55102 of ₹1,20,000 against 28 grams of 22-carat jewellery, 12 "
            "months, interest paid monthly at 12% a year. Pledged at the Koramangala branch.",
        ),
        Profile(
            "two-wheeler",
            "Two-wheeler loan",
            "₹95,000 over 24 months",
            "Two-wheeler loan LN-TW-31877 of ₹95,000 for a scooter, 24 months at 15.5%. EMI "
            "₹4,630 on the 15th. 4 of 24 EMIs paid. Insurance renews in March.",
        ),
        Profile(
            "small",
            "Personal loan, small allowance",
            "Shows the allowance warning and limit in a few messages",
            "Personal loan LN-PL-90015 of ₹60,000 at 16% fixed for 12 months. EMI ₹5,444 on the "
            "10th. 2 of 12 EMIs paid.",
            small=True,
        ),
    )
}


def system_prompt(profile: Profile, passages: list[Passage]) -> str:
    """The instructions, the borrower's loan and this question's passages.

    The passages are here word for word: Sentrara strips
    `sentrara.context` before forwarding, so the model reads only what is in
    the messages, and the groundedness check compares the answer with the same text.
    """
    found = "\n\n".join(f"[{p.title}]\n{p.text}" for p in passages)
    return (
        "You are the support assistant of Demo Lender, a fictional Indian digital lender in a "
        "demonstration. Answer the borrower's questions about their loan and the lender's "
        "policies, briefly and plainly. Use only the policy passages and the loan details "
        "below; if they do not answer the question, say so and suggest raising a complaint in "
        "the app. Never ask for PAN, Aadhaar, OTPs or card numbers.\n\n"
        f"The borrower's loan: {profile.facts}\n\n"
        + (
            f"Policy passages for this question:\n\n{found}"
            if passages
            else "No policy passage matched this question."
        )
    )
