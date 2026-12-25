"""
Shared helpers for the NetPlay Python scripts (standard library only).

* Loads passwords from .env (or .env.example if .env does not exist).
* Knows where each mail server is:
    - from the HOST (default): localhost + published ports (2525/1110/1143 ...)
    - from INSIDE Docker (MAIL_INTERNAL=1, set for the dashboard):
      container name + standard ports (25/110/143)
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"


def load_env() -> None:
    """Read KEY=VALUE lines into os.environ (existing variables win)."""
    for name in (".env", ".env.example"):
        path = ROOT / name
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
        # Only fall back to .env.example when there is no .env.
        return


load_env()

# Which .env variable holds which user's password.
PASSWORD_VARS = {
    "alice@netplay.test": "NETPLAY_ALICE_PASSWORD",
    "bob@netplay.test": "NETPLAY_BOB_PASSWORD",
    "carol@partner.test": "PARTNER_CAROL_PASSWORD",
    "dave@partner.test": "PARTNER_DAVE_PASSWORD",
}


def password_for(user: str) -> str:
    var = PASSWORD_VARS.get(user.lower())
    if not var:
        raise SystemExit(f"Unknown user {user}. Known: {', '.join(PASSWORD_VARS)}")
    return os.environ.get(var, "")


def mail_server(domain: str) -> dict:
    """Host + ports of the mail server for a domain."""
    internal = os.environ.get("MAIL_INTERNAL") == "1"
    if domain == "netplay.test":
        if internal:
            return {"host": "mail-netplay", "smtp": 25, "pop3": 110, "imap": 143}
        return {"host": os.environ.get("MAIL_HOST", "localhost"), "smtp": 2525, "pop3": 1110, "imap": 1143}
    if domain == "partner.test":
        if internal:
            return {"host": "mail-partner", "smtp": 25, "pop3": 110, "imap": 143}
        return {"host": os.environ.get("MAIL_HOST", "localhost"), "smtp": 2526, "pop3": 1111, "imap": 1144}
    raise SystemExit(f"Unknown mail domain {domain}")


def domain_of(address: str) -> str:
    return address.split("@", 1)[1].lower()
