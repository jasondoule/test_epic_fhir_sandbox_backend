# backend_launch.py
import os, time, uuid, json
import httpx
import jwt  # PyJWT
from dotenv import load_dotenv
from pathlib import Path

load_dotenv()

CLIENT_ID = os.environ["EPIC_CLIENT_ID"]
TOKEN_URL = os.environ["EPIC_TOKEN_URL"].rstrip("/")
FHIR_BASE = os.environ["EPIC_FHIR_BASE"].rstrip("/")
SCOPE     = os.environ.get("EPIC_SCOPE", "system/Patient.read")
KEY       = os.environ["EPIC_KEY"]
KEY_PATH  = os.environ["PRIVATE_KEY_PATH"]

# Choose algorithm to match your key registration, e.g. "ES256" or "RS256"
ALGO = "ES256" if "EC PRIVATE KEY" in Path(KEY_PATH).read_text() else "RS256"


def build_client_assertion() -> str:
    """
    SMART Backend Services: JWT client assertion
    iss = client_id, sub = client_id, aud = token endpoint, exp <= 5 min, jti unique
    Header must include 'kid' that Epic knows.
    """
    now = int(time.time())
    payload = {
        "iss": CLIENT_ID,
        "sub": CLIENT_ID,
        "aud": TOKEN_URL,  # IMPORTANT: audience is the token URL (not the FHIR base)
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + 300,  # 5 minutes
    }
    headers = {"key": KEY, "type": "JWT", "alg": ALGO}

    private_key = Path(KEY_PATH).read_text()
    assertion = jwt.encode(payload, private_key, algorithm=ALGO, headers=headers)
    return assertion


async def fetch_system_access_token() -> dict:
    assertion = build_client_assertion()
    form = {
        "grant_type": "client_credentials",
        "scope": SCOPE,  # space-separated
        "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
        "client_assertion": assertion,
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(TOKEN_URL, data=form, headers={
            "Content-Type": "application/x-www-form-urlencoded"
        })
    r.raise_for_status()
    return r.json()


async def fhir_search_patients_example(access_token: str) -> dict:
    """
    Simple example call to FHIR with system token.
    Adjust query to your sandbox’s rules; system tokens typically allow searches if your app is granted those scopes.
    """
    url = f"{FHIR_BASE}/Patient"
    params = {"_count": "1"}  # minimal page
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/fhir+json",
        # Epic often expects this header:
        "Epic-Client-ID": CLIENT_ID,
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(url, params=params, headers=headers)
    r.raise_for_status()
    return r.json()


async def start_bulk_export(access_token: str, resource_types="Patient,Observation") -> str:
    """
    Optional: Kick off a Bulk $export job (system-level).
    Returns the Content-Location to poll.
    """
    url = f"{FHIR_BASE}/$export"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/fhir+json",
        "Prefer": "respond-async",
        "Epic-Client-ID": CLIENT_ID,
    }
    params = {"_type": resource_types}  # comma-separated list
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
        r = await client.get(url, params=params, headers=headers)
    if r.status_code not in (202, 200):
        raise RuntimeError(f"Export start failed: {r.status_code} {r.text}")
    return r.headers.get("Content-Location")


async def main():
    # 1) Get system token
    token_resp = await fetch_system_access_token()
    access_token = token_resp["access_token"]
    print("Got system access token, scope:", token_resp.get("scope"))

    # 2) Example: FHIR search (tiny)
    try:
        bundle = await fhir_search_patients_example(access_token)
        print("FHIR search result keys:", list(bundle.keys()))
    except httpx.HTTPStatusError as e:
        print("FHIR call failed:", e.response.status_code, e.response.text)

    # 3) (Optional) Start a Bulk $export
    # content_location = await start_bulk_export(access_token)
    # print("Export started. Poll:", content_location)

if __name__ == "__main__":
    import anyio
    anyio.run(main)

