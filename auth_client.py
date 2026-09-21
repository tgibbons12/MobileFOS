"""Session initialization shared by command-line upload tools."""
import re


def prepare_session(session, base_url):
    response = session.get(f"{base_url}/login", timeout=30)
    response.raise_for_status()
    match = re.search(r'<meta name="csrf-token" content="([a-f0-9]+)">', response.text)
    if not match:
        raise RuntimeError("No session token received. Check the server URL and version.")
    session.headers["X-CSRF-Token"] = match.group(1)
