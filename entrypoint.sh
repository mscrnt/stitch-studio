#!/bin/sh
# Validate the configured paths, then replace this shell with the server.
# The container never starts as root and never changes ownership: the volume
# mounted at /data must already be writable by the configured UID:GID.
set -eu

trim() { printf '%s' "$1" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'; }

# Blank values mean "use the default", matching the backend.
KNITTING_DATA_DIR=$(trim "${KNITTING_DATA_DIR:-}")
KNITTING_LOG_DIR=$(trim "${KNITTING_LOG_DIR:-}")
KNITTING_STATIC_DIR=$(trim "${KNITTING_STATIC_DIR:-}")
export KNITTING_DATA_DIR="${KNITTING_DATA_DIR:-/data}"
export KNITTING_LOG_DIR="${KNITTING_LOG_DIR:-$KNITTING_DATA_DIR/logs}"
export KNITTING_STATIC_DIR="${KNITTING_STATIC_DIR:-/app/frontend/build}"
for directory in "$KNITTING_DATA_DIR" "$KNITTING_LOG_DIR" "$KNITTING_STATIC_DIR"; do
    case "$directory" in
        /*) ;;
        *) echo "Configured paths must be absolute (received $directory)" >&2; exit 1 ;;
    esac
done

# Times in the logs follow TZ. An unknown name would silently mean UTC.
TZ=$(trim "${TZ:-}")
export TZ="${TZ:-UTC}"
if [ ! -f "/usr/share/zoneinfo/$TZ" ]; then
    echo "Unknown time zone TZ=$TZ. Using UTC. Names look like Europe/Oslo or America/Los_Angeles." >&2
    TZ=UTC
fi

if [ "$(id -u)" = "0" ]; then
    echo "Refusing to run as root. Set a numeric non-root user (for example --user 99:100)." >&2
    exit 1
fi
for directory in "$KNITTING_DATA_DIR" "$KNITTING_LOG_DIR"; do
    if ! mkdir -p "$directory" 2>/dev/null || [ ! -w "$directory" ]; then
        echo "$directory is not writable by uid=$(id -u) gid=$(id -g)." >&2
        echo "On the host, run: chown -R $(id -u):$(id -g) <the folder mounted at /data>" >&2
        exit 1
    fi
done
# A folder that was copied or restored by somebody else would only fail later, in the middle of something.
for entry in recipes.db recipes revisions backups stock yarns branding; do
    if [ -e "$KNITTING_DATA_DIR/$entry" ] && [ ! -w "$KNITTING_DATA_DIR/$entry" ]; then
        echo "$KNITTING_DATA_DIR/$entry is not writable by uid=$(id -u) gid=$(id -g)." >&2
        echo "On the host, run: chown -R $(id -u):$(id -g) <the folder mounted at /data>" >&2
        exit 1
    fi
done

echo "Stitch Studio starting (uid=$(id -u) gid=$(id -g), time zone $TZ)"
cd /app/backend
exec python serve.py
