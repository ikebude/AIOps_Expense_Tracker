"""Start the API server.

    python -m ml.serve

Listens on 0.0.0.0:8000. Set EXPENSE_TRUST_PROXY=1 only when the API sits behind a proxy you run
(Caddy in deploy/docker-compose.prod.yml) and its port is not reachable any other way: then the
client address comes from the proxy's X-Forwarded-For, so rate limits apply per person and not to
the proxy as a whole. Without it, forwarded headers are ignored, so nobody can fake their address.
"""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    trust = os.getenv("EXPENSE_TRUST_PROXY", "0").strip() == "1"
    uvicorn.run(
        "ml.api:app",
        host=os.getenv("HOST", "0.0.0.0"),  # noqa: S104 (a container listens on all its interfaces)
        port=int(os.getenv("PORT", "8000")),
        proxy_headers=trust,
        forwarded_allow_ips="*" if trust else None,
        server_header=False,
        workers=1,  # sign-in throttling is kept in memory: one process (see SECURITY.md)
    )


if __name__ == "__main__":
    main()
