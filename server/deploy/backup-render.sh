#!/usr/bin/env bash
# The off-Render backup, run inside the server's container as its user
# (agatha-render; docs/self-hosting/render.md, decision record 0142).
#
#   backup-render.sh                           back up now
#   backup-render.sh --restore-data STAMP KEY  restore /data from backup STAMP
#
# A backup is AGATHA_BACKUP_REMOTE/<UTC stamp>/ with
#   agatha.pgdump.age  pg_dump (custom format) of AGATHA_DATABASE_URL: events and node tables
#   data.tar.age       the /data disk: node home (config, node and encryption keys,
#                      log clone, drafts, separable content)
#   SHA256SUMS
# encrypted with age to AGATHA_BACKUP_RECIPIENT (public keys, space-separated)
# before anything is written, then copied with rclone (config: RCLONE_CONFIG,
# a Render secret file). Nothing unencrypted is left in the container.
#
# --restore-data fetches STAMP, checks it, decrypts data.tar.age with the age
# identity file KEY and swaps it in as /data's content; the previous content
# moves to /data/before-restore-<time>. The database is restored separately
# (Render's point-in-time recovery, or pg_restore of agatha.pgdump.age).
set -euo pipefail

data="${AGATHA_DATA:-/data}"
remote="${AGATHA_BACKUP_REMOTE:-}"

die() { echo "backup: $*" >&2; exit 1; }
[[ -n "$remote" ]] || die "set AGATHA_BACKUP_REMOTE to an rclone destination, e.g. backup:agatha"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
umask 077

if [[ "${1:-}" == "--restore-data" ]]; then
    stamp="${2:-}" identity="${3:-}"
    [[ -n "$stamp" && -r "$identity" ]] || die "usage: --restore-data STAMP IDENTITY_FILE"
    rclone copy "$remote/$stamp" "$work"
    (cd "$work" && sha256sum --check --quiet SHA256SUMS) || die "checksums of $stamp do not match"
    age --decrypt --identity "$identity" --output "$work/data.tar" "$work/data.tar.age"
    # Extract on /data's own device, so the swap below is renames: the running
    # server's sync loop may recreate /data/home between the two moves, and a
    # copy from another device (/tmp) left it seconds to do so.
    restored="$data/.restoring-$stamp"
    rm -rf "$restored"
    mkdir "$restored"
    tar -C "$restored" -xf "$work/data.tar"
    rm -f "$work/data.tar"
    aside="$data/before-restore-$(date -u +%Y%m%dT%H%M%SZ)"
    mkdir "$aside"
    find "$data" -mindepth 1 -maxdepth 1 ! -name 'before-restore-*' ! -name '.restoring-*' \
        -exec mv -t "$aside" {} +
    find "$restored" -mindepth 1 -maxdepth 1 ! -name 'before-restore-*' -exec mv -t "$data" {} +
    rmdir "$restored"
    echo "backup: /data restored from $stamp; the previous content is in $aside"
    echo "backup: restart the service now (a manual deploy) so the server reads it"
    exit 0
fi

recipients=()
for key in ${AGATHA_BACKUP_RECIPIENT:-}; do recipients+=(--recipient "$key"); done
[[ ${#recipients[@]} -gt 0 ]] || die "set AGATHA_BACKUP_RECIPIENT to the age public key(s)"

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir "$work/$stamp"
out="$work/$stamp"

if [[ -n "${AGATHA_DATABASE_URL:-}" ]]; then
    if [[ -n "${AGATHA_DATABASE_PASSWORD_FILE:-}" ]]; then
        PGPASSWORD="$(cat "$AGATHA_DATABASE_PASSWORD_FILE")"
        export PGPASSWORD
    fi
    pg_dump --format=custom --dbname="$AGATHA_DATABASE_URL" \
        | age --encrypt "${recipients[@]}" --output "$out/agatha.pgdump.age"
fi

# The server keeps running: a file may change while tar reads it (exit 1). The
# log repository is the authority for events, so that copy is still usable.
{ tar -C "$data" --exclude='./before-restore-*' --exclude=./backup-last -cf - . \
    || [[ $? -eq 1 ]]; } \
    | age --encrypt "${recipients[@]}" --output "$out/data.tar.age"

(cd "$out" && sha256sum -- *.age > SHA256SUMS)
rclone copy "$out" "$remote/$stamp"
touch "$data/backup-last"
echo "backup: copied $stamp to $remote/$stamp"
