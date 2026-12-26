"""What can the Google refresh token actually do? Read-only.

Prints the granted scopes, whether gmail.send is among them, and the From
address the app is configured with. Never prints a token or secret. Makes two
calls to Google (token refresh, tokeninfo) and sends no email.

    python -m scripts.check_google_oauth

Run it where the GOOGLE_OAUTH_* variables live (railway ssh). Exit status:
0 gmail.send granted, 1 not granted, 2 could not check.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests

from linklib import email_utils

_TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"
# gmail.send itself, or a broader scope that also allows sending.
_SEND_SCOPES = {
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://mail.google.com/",
}


def _scopes(refresh: dict, access_token: str) -> tuple[list[str], str]:
    """Scopes from tokeninfo (token in the request body, never the URL), else
    from the refresh response, with which source was used."""
    try:
        r = requests.post(_TOKENINFO_URL, data={"access_token": access_token}, timeout=30)
        if r.ok and r.json().get("scope"):
            return r.json()["scope"].split(), "tokeninfo"
    except (requests.RequestException, ValueError):
        pass
    return (refresh.get("scope") or "").split(), "token refresh response"


def main(argv: list[str] | None = None) -> int:
    print(f"From address (LINKLIB_FROM_EMAIL): {os.environ.get('LINKLIB_FROM_EMAIL') or 'not set'}")
    if not email_utils.is_configured():
        print("GOOGLE_OAUTH_CLIENT_ID, _CLIENT_SECRET and _REFRESH_TOKEN are not all set.", file=sys.stderr)
        return 2
    try:
        r = requests.post(email_utils._TOKEN_URL, data={
            "grant_type": "refresh_token",
            "refresh_token": os.environ["GOOGLE_OAUTH_REFRESH_TOKEN"],
            "client_id": os.environ["GOOGLE_OAUTH_CLIENT_ID"],
            "client_secret": os.environ["GOOGLE_OAUTH_CLIENT_SECRET"],
        }, timeout=30)
        if not r.ok:
            secrets = tuple(os.environ.get(k, "") for k in (
                "GOOGLE_OAUTH_REFRESH_TOKEN", "GOOGLE_OAUTH_CLIENT_SECRET", "GOOGLE_OAUTH_CLIENT_ID"))
            print(email_utils._describe_google_error(r, "Google token refresh", secrets), file=sys.stderr)
            return 2
        refresh = r.json()
        access_token = refresh["access_token"]
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"Could not refresh the token: {type(e).__name__}", file=sys.stderr)
        return 2

    scopes, source = _scopes(refresh, access_token)
    if not scopes:
        print("Google returned no scope list.", file=sys.stderr)
        return 2
    print(f"Granted scopes (from {source}):")
    for scope in sorted(scopes):
        print(f"  {scope}")
    can_send = bool(_SEND_SCOPES & set(scopes))
    print(f"gmail.send granted: {'yes' if can_send else 'NO'}")
    return 0 if can_send else 1


if __name__ == "__main__":
    sys.exit(main())
