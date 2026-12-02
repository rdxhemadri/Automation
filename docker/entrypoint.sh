#!/bin/sh
# Steward container entrypoint.
#
# Two jobs, both learned from how Hermes Agent and the other self-hosted agents
# ship: keep the mounted volume owned by the person who will read the files on
# the host, and let the image behave like the CLI (`docker run ... doctor`).
set -eu

uid="${STEWARD_UID:-10001}"
gid="${STEWARD_GID:-10001}"
config="${STEWARD_CONFIG:-/data/steward.yaml}"
database="${STEWARD_DB:-/data/var/steward.db}"
hermes="${HERMES_HOME:-/data/hermes}"

if [ "$(id -u)" = "0" ]; then
    if [ "$(id -g steward)" != "$gid" ]; then
        groupmod -o -g "$gid" steward
    fi
    if [ "$(id -u steward)" != "$uid" ]; then
        usermod -o -u "$uid" steward
    fi

    # A bind mount arrives owned by the host user, which is usually not 10001.
    # Fix it once per start so `steward init` can write and the host can read
    # the SQLite database and profiles back without sudo.
    mkdir -p "$(dirname "$database")" "$hermes"
    chown -R "$uid:$gid" /data 2>/dev/null || true

    exec gosu "$uid:$gid" "$0" "$@"
fi

# `steward init` writes the token and hub credentials to <config dir>/.env, which
# is the file the host CLI reads too. Load it here so compose needs no env_file:
# the volume is the installation, exactly like the non-container path.
env_file="$(dirname "${config:-/data/steward.yaml}")/.env"
if [ -f "$env_file" ]; then
    set -a
    # shellcheck disable=SC1090
    . "$env_file"
    set +a
fi

# `docker run ghcr.io/.../steward --help` is friendlier than an exec error.
case "${1:-}" in
    -*) set -- steward "$@" ;;
esac

# First run with no config: create the example and say what to do next, instead
# of failing with "no steward.yaml found" from inside a container the user cannot
# see the filesystem of.
if [ "${1:-}" = "steward" ] && [ "${2:-}" = "run" ] && [ ! -f "$config" ]; then
    if [ -f /app/steward.example.yaml ]; then
        cp /app/steward.example.yaml "$config"
        echo "steward: no config found, wrote an example to $config" >&2
        echo "steward: edit it (or run 'docker compose run --rm steward steward init'), then restart" >&2
    fi
fi

exec "$@"
