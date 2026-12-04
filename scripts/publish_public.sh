#!/usr/bin/env bash
# Make the container package pullable by a stranger.
#
# GitHub creates a GHCR package private when the repository is private, and the
# documented `docker pull` then fails with `denied` for everyone without a
# `read:packages` token. This is the one action software cannot take for you: it
# needs an authenticated `gh` session with `write:packages`.
#
#   ./scripts/publish_public.sh            # rdxhemadri/steward
#   ./scripts/publish_public.sh owner name
#
# Verify afterwards: python scripts/check_registry.py
set -euo pipefail

owner="${1:-rdxhemadri}"
package="${2:-steward-agent}"

if ! command -v gh >/dev/null 2>&1; then
  echo "gh is not installed: https://cli.github.com" >&2
  echo "Or open https://github.com/users/${owner}/packages/container/${package}/settings" >&2
  echo "and change Visibility to Public." >&2
  exit 2
fi

if ! gh auth status >/dev/null 2>&1; then
  echo "gh is not authenticated. Run: gh auth login" >&2
  exit 2
fi

echo "Setting ${owner}/${package} to public…"
# /user/... works for a personal package; fall back to the org endpoint.
if ! gh api --method PATCH "/user/packages/container/${package}" \
     -f visibility=public >/dev/null 2>&1; then
  gh api --method PATCH "/orgs/${owner}/packages/container/${package}" \
    -f visibility=public >/dev/null
fi

echo "Verifying an anonymous pull…"
python3 "$(dirname "$0")/check_registry.py" --owner "${owner}" --package "${package}"
