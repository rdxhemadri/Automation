"""Is the published image pullable without credentials?

The documented first command used to be `docker pull ghcr.io/...`, which failed
for anyone without a `read:packages` token because the package inherited the
repository's visibility. This asks the registry, anonymously, the same question
a client's Docker daemon asks.

    python scripts/check_registry.py
    python scripts/check_registry.py --json

Exit 0 = public and pullable, 1 = private or missing. No credentials are read
or printed.
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.parse
import urllib.request

REGISTRY = "ghcr.io"
OWNER = "rdxhemadri"
PACKAGE = "steward-agent"
ACCEPT = "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"


def _get(url: str, token: str | None = None) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers={"Accept": ACCEPT})
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def check(owner: str = OWNER, package: str = PACKAGE, tag: str = "latest") -> dict:
    scope = urllib.parse.urlencode(
        {"scope": f"repository:{owner}/{package}:pull", "service": REGISTRY}
    )
    status, body = _get(f"https://{REGISTRY}/token?{scope}")
    if status != 200:
        return {"public": False, "reason": f"token endpoint returned HTTP {status}",
                "image": f"{REGISTRY}/{owner}/{package}:{tag}"}
    try:
        token = json.loads(body.decode()).get("token") or ""
    except ValueError:
        return {"public": False, "reason": "token endpoint did not return JSON",
                "image": f"{REGISTRY}/{owner}/{package}:{tag}"}
    if not token:
        return {"public": False, "reason": "no anonymous token issued",
                "image": f"{REGISTRY}/{owner}/{package}:{tag}"}

    status, body = _get(
        f"https://{REGISTRY}/v2/{owner}/{package}/manifests/{tag}", token
    )
    if status == 200:
        return {"public": True, "reason": "anonymous manifest fetch succeeded",
                "image": f"{REGISTRY}/{owner}/{package}:{tag}",
                "digest": None}
    if status in (401, 403):
        return {"public": False,
                "reason": "registry refused an anonymous manifest fetch (package is private)",
                "image": f"{REGISTRY}/{owner}/{package}:{tag}",
                "hint": "scripts/publish_public.sh flips the package visibility"}
    if status == 404:
        return {"public": False, "reason": "package or tag does not exist",
                "image": f"{REGISTRY}/{owner}/{package}:{tag}"}
    return {"public": False, "reason": f"unexpected HTTP {status}",
            "image": f"{REGISTRY}/{owner}/{package}:{tag}"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check anonymous GHCR pulls")
    parser.add_argument("--owner", default=OWNER)
    parser.add_argument("--package", default=PACKAGE)
    parser.add_argument("--tag", default="latest")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    result = check(args.owner, args.package, args.tag)
    if args.json:
        print(json.dumps(result, indent=2))
    elif result["public"]:
        print(f"PUBLIC  {result['image']} — pullable without credentials")
    else:
        print(f"PRIVATE {result['image']} — {result['reason']}")
        for key in ("hint",):
            if result.get(key):
                print(f"        {result[key]}")
    return 0 if result["public"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
