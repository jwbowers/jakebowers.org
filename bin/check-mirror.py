#!/usr/bin/env python3
"""
check-mirror.py -- does jakebowers.web.illinois.edu serve the same site as
jakebowers.org?

jakebowers.org is GitHub Pages serving the gh-pages branch of this repo,
behind Cloudflare. The mirror at jakebowers.web.illinois.edu (campus cPanel
hosting) should serve exactly the same files. This script compares the mirror
against the gh-pages branch itself, not against the live jakebowers.org,
because Cloudflare rewrites the HTML on its way out: it replaces the email
address with an encoded string that a script on the page decodes. So the live
pages never match the files in git, and the mirror (which has no Cloudflare in
front of it) should match the files in git.

Checks:
  1. Every file on gh-pages is served by the mirror with the same SHA-256 as
     the file in git. A file that is missing (404) or stale (different bytes)
     fails. Dotfiles (.gitignore, .nojekyll, ...) are skipped: they are build
     metadata, not pages, and Apache on cPanel refuses to serve dotfiles.
  2. The mirror's bare address ("/") serves index.html, so the link you give
     people works without "index.html" on the end.
  3. The mirror's front page contains "jwbowers@illinois.edu" and "Professor"
     as plain text in the raw HTML. This is the reason the mirror exists: an
     illinois.edu page from which a script, not only a browser, can read the
     address and title.

Exit 0 if every check passes, 1 if any fails, 2 on a setup error.

Usage:
  python3 bin/check-mirror.py                 # check https://jakebowers.web.illinois.edu
  python3 bin/check-mirror.py --mirror URL    # check some other copy
  python3 bin/check-mirror.py --no-fetch      # use the local origin/gh-pages as is
"""

import argparse
import hashlib
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

REF = "origin/gh-pages"
# Strings a verifier needs to find on the front page (check 3).
REQUIRED_ON_FRONT_PAGE = [b"jwbowers@illinois.edu", b"Professor"]


def git(*args):
    """Run git in the current repo and return stdout as bytes."""
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def published_files(ref):
    """Map each path on the published branch to the SHA-256 of its bytes.

    We hash with SHA-256 ourselves rather than use git's blob ids, because the
    mirror only gives us file bytes, and git's ids hash a header plus the bytes.
    """
    out = {}
    # -z: NUL-separated, so paths with spaces or braces come through intact
    # (static/papers has several).
    for entry in git("ls-tree", "-r", "-z", ref).split(b"\0"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        _mode, kind, blob = meta.split()
        path = path.decode()
        if kind != b"blob":
            continue
        if any(part.startswith(".") for part in path.split("/")):
            continue  # dotfiles: see check 1 in the header
        out[path] = hashlib.sha256(git("cat-file", "blob", blob.decode())).hexdigest()
    return out


def fetch(url):
    """Return (bytes, None) on success or (None, reason) on any failure."""
    req = urllib.request.Request(url, headers={"User-Agent": "check-mirror/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read(), None
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}"
    except urllib.error.URLError as e:
        return None, f"cannot connect: {e.reason}"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mirror", default="https://jakebowers.web.illinois.edu")
    ap.add_argument("--no-fetch", action="store_true",
                    help="do not refresh origin/gh-pages from GitHub first")
    args = ap.parse_args()
    base = args.mirror.rstrip("/")

    try:
        if not args.no_fetch:
            # Compare against what GitHub Pages publishes right now, not a stale
            # local copy; otherwise a fresh mirror could fail against old files.
            # No --depth 1: in a clone that already holds an older
            # origin/gh-pages, a depth-1 fetch records the new commit as
            # parentless, so git refuses to move the branch and marks the
            # clone shallow. The "+" lets the branch move even if a deploy
            # ever replaces gh-pages instead of adding a commit to it.
            git("fetch", "origin", "+gh-pages:refs/remotes/origin/gh-pages")
        expected = published_files(REF)
    except subprocess.CalledProcessError as e:
        print(f"setup error: {' '.join(e.cmd)}\n{e.stderr.decode()}", file=sys.stderr)
        return 2
    if not expected:
        print(f"setup error: no files found on {REF}", file=sys.stderr)
        return 2

    failures = []

    # Check 1: every published file, byte for byte.
    for path, want in sorted(expected.items()):
        body, err = fetch(f"{base}/{urllib.parse.quote(path)}")
        if err:
            failures.append(f"missing  {path}  ({err})")
        elif hashlib.sha256(body).hexdigest() != want:
            failures.append(f"differs  {path}")

    # Check 2: the bare address serves the front page.
    root, err = fetch(f"{base}/")
    if err:
        failures.append(f"root     /  ({err})")
    elif hashlib.sha256(root).hexdigest() != expected.get("index.html"):
        failures.append("root     /  (does not serve index.html)")

    # Check 3: the address and title are readable without running JavaScript.
    if root is not None:
        for s in REQUIRED_ON_FRONT_PAGE:
            if s not in root:
                failures.append(f"front    /  (raw HTML lacks {s.decode()!r})")

    n = len(expected)
    if failures:
        print(f"FAIL: {len(failures)} problem(s) checking {base} against {REF} ({n} files)")
        for f in failures:
            print("  " + f)
        return 1
    print(f"OK: {base} serves all {n} files of {REF}, and its front page "
          f"shows the address and title in plain HTML")
    return 0


if __name__ == "__main__":
    sys.exit(main())
