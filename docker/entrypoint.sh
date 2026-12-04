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
    # Parse, do not `source`: `.env` is a user-editable data file, and one
    # stray line (a template marker, an unquoted value) must not stop the
    # container from starting on the next boot.
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in
            ''|'#'*) continue ;;
            *=*) ;;
            *) continue ;;
        esac
        key=${line%%=*}
        case "$key" in
            *[!A-Za-z0-9_]*) continue ;;
        esac
        value=${line#*=}
        case "$value" in
            \"*\") value=${value#\"}; value=${value%\"} ;;
            \'*\') value=${value#\'}; value=${value%\'} ;;
        esac
        export "$key=$value"
    done < "$env_file"
fi

# `docker run ghcr.io/.../steward --help` is friendlier than an exec error.
case "${1:-}" in
    -*) set -- steward "$@" ;;
esac

# First run with no config. The whole install is meant to be one command:
# pull the image, run it with a volume and a model key, and it works. So set
# itself up here instead of failing with "no steward.yaml found" from inside a
# container whose filesystem the buyer cannot see.
if [ "${1:-} ${2:-}" = "steward run" ] || [ "${1:-} ${2:-}" = "steward ui" ]; then
    if [ ! -f "$config" ]; then
        echo "steward: first run - writing $config, profiles, skills and context" >&2
        # `--yes` reads STEWARD_LLM_PROVIDER and any provider key from the
        # environment, so a compose file with one key set needs no other step.
        # A failure here is printed by init itself and the daemon then explains
        # what is missing, so the logs stay readable instead of exiting silently.
        steward init --yes || true
    fi
    echo "steward: http://127.0.0.1:${STEWARD_PORT:-8790}  ui /ui  health /healthz" >&2
fi

exec "$@"
