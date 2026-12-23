"""The login page's demo buttons fill exactly the accounts the seed script creates."""

import re
from pathlib import Path

from scripts import seed_demo_accounts as seed

DEMO_ACCOUNTS_TS = (
    Path(__file__).resolve().parents[1] / "frontend/src/components/auth/login/demo-accounts.ts"
)


def _frontend_accounts() -> dict[str, tuple[str, str]]:
    source = DEMO_ACCOUNTS_TS.read_text(encoding="utf-8")
    entries = re.findall(
        r'id: "(\w+)",.*?email: "([^"]+)",\s*password: "([^"]+)"',
        source,
        flags=re.DOTALL,
    )
    return {account_id: (email, password) for account_id, email, password in entries}


def test_demo_login_buttons_match_the_seeded_accounts() -> None:
    assert _frontend_accounts() == {
        "patient": (seed.PATIENT_EMAIL, seed.PATIENT_PASSWORD),
        "nurse": (seed.NURSE_EMAIL, seed.NURSE_PASSWORD),
    }
