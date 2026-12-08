#!/usr/bin/env bash
#
# sync-mirror.sh -- make this cPanel account's public_html hold the published
# site, so that jakebowers.web.illinois.edu serves the same files as
# jakebowers.org.
#
# Runs ON the campus server (web.illinois.edu), from cron, every 15 minutes.
#
# Why the campus server pulls instead of GitHub pushing: web.illinois.edu
# accepts SSH and SFTP from off campus only over the campus VPN, so GitHub's
# build machines cannot upload to it. Pulling needs only an outbound HTTPS
# connection from the campus server to github.com.
#
# Why it copies the gh-pages branch and not the live jakebowers.org: Cloudflare
# rewrites the live HTML on its way out (it replaces the email address with an
# encoded string that only a browser decodes). A copy of the live site would
# lack the plain-text address that the mirror exists to show. gh-pages holds
# exactly the files GitHub Pages serves, before Cloudflare touches them.
#
# How: a bare, shallow clone of gh-pages lives in ~/site-src.git, and git uses
# ~/public_html as that clone's working folder. Each run fetches the newest
# gh-pages commit and runs `git reset --hard` on it, which
#   - writes every changed file,
#   - deletes files that have left the branch,
#   - restores any site file edited or deleted by hand on the server, and
#   - leaves alone files git has never tracked, such as cPanel's .well-known
#     folder (the automatic SSL certificate renews through it) and cgi-bin.
# This needs only git, which cPanel's Git Version Control feature provides;
# it does not need rsync, which the campus server may or may not have.
#
# Quiet when nothing changed. When the site changes, it appends one line to
# ~/logs/sync-mirror.log. Errors go to stderr, so cron mails them to you if
# the cPanel "Cron Email" address is set.
#
# Overrides (for testing elsewhere): SITE_REPO, SITE_BRANCH, SITE_GITDIR,
# SITE_DEST, SITE_LOG. Check the result from any machine with
# bin/check-mirror.py.
#
# Exit 0 on success, 1 on a failed git step, 2 on a setup error.

set -euo pipefail

REPO="${SITE_REPO:-https://github.com/jwbowers/jakebowers.org.git}"
BRANCH="${SITE_BRANCH:-gh-pages}"
GITDIR="${SITE_GITDIR:-$HOME/site-src.git}"
DEST="${SITE_DEST:-$HOME/public_html}"
LOG="${SITE_LOG:-$HOME/logs/sync-mirror.log}"

if ! command -v git >/dev/null; then
  echo "sync-mirror: git not found on this server" >&2
  exit 2
fi
if [ ! -d "$DEST" ]; then
  echo "sync-mirror: $DEST does not exist (is this the cPanel account?)" >&2
  exit 2
fi
mkdir -p "$(dirname "$LOG")"

# Two runs at once (cron firing while a slow run is still going) would both
# write into public_html. flock makes the second run exit quietly instead.
if command -v flock >/dev/null; then
  exec 9>"$GITDIR.lock"
  flock -n 9 || exit 0
fi

# Every git command below uses the bare clone as its repository and
# public_html as its working folder.
site_git() { git --git-dir="$GITDIR" --work-tree="$DEST" "$@"; }

if [ ! -d "$GITDIR" ]; then
  # --bare: the clone keeps no files of its own; public_html is its working
  # folder. --depth 1: the mirror needs the current files, not the history.
  git clone --quiet --bare --depth 1 --single-branch --branch "$BRANCH" \
    "$REPO" "$GITDIR" || exit 1
fi

# git writes its index (its record of what it put in public_html) on the first
# reset. No index yet means public_html has never been filled from git.
if [ -f "$GITDIR/index" ]; then
  before="$(site_git rev-parse HEAD)"
else
  before="none"
fi

site_git fetch --quiet --depth 1 origin "$BRANCH" || exit 1
# reset --hard, not merge: the deploy action rewrites gh-pages, and public_html
# holds no work of Jake's that git should try to keep.
site_git reset --quiet --hard FETCH_HEAD || exit 1
after="$(site_git rev-parse HEAD)"

if [ "$before" != "$after" ]; then
  echo "$(date '+%Y-%m-%d %H:%M:%S') synced $BRANCH ${after:0:7} (was ${before:0:7})" >> "$LOG"
fi
