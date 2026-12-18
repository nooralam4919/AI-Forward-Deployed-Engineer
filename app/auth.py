"""API-key authentication.

Demo credentials are generated on the server (scripts/generate_credentials.py)
and stored in a gitignored JSON file. Each credential maps an API key to an
identity, a company code and a role:

* role "feed"       -> may call POST /events for its company only.
* role "operations" -> may call POST /answers, sees visibility "operations".
* role "finance"    -> may call POST /answers, sees both visibilities.

The request body never carries a company field; scope always comes from here.
"""

import json
from dataclasses import dataclass

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app import config


@dataclass(frozen=True)
class Credential:
    api_key: str
    identity: str
    company: str  # company code: "alder" or "birch"
    role: str  # "feed" | "operations" | "finance"


_bearer = HTTPBearer(auto_error=False)
_credentials: dict[str, Credential] = {}


def load_credentials(path: str | None = None) -> None:
    """(Re)load the credential file. Called at startup and by the tests."""
    # Read config.CREDENTIALS_FILE at call time so tests can point the app at
    # a temporary credential file after the modules were imported.
    with open(path or config.CREDENTIALS_FILE, encoding="utf-8") as handle:
        records = json.load(handle)
    _credentials.clear()
    for record in records:
        credential = Credential(**record)
        _credentials[credential.api_key] = credential


def get_credential(
    authorization: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Credential:
    if authorization is None:
        raise HTTPException(status_code=401, detail="missing bearer token")
    credential = _credentials.get(authorization.credentials)
    if credential is None:
        raise HTTPException(status_code=401, detail="unknown credentials")
    return credential


def require_feed(credential: Credential = Depends(get_credential)) -> Credential:
    if credential.role != "feed":
        raise HTTPException(status_code=403, detail="this identity may not ingest events")
    return credential


def require_reader(credential: Credential = Depends(get_credential)) -> Credential:
    if credential.role not in ("operations", "finance"):
        raise HTTPException(status_code=403, detail="this identity may not request answers")
    return credential
