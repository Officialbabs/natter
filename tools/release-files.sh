#!/bin/sh
# Attaches the two small files Natter Den's counts come from to a release on GitHub:
#
#   sh tools/release-files.sh v0.1.21
#
# latest.json: each copy's daily update check downloads the latest release's (natter/update.py).
# install.json: get.sh downloads the release's once it has installed it.
# Nothing reads either file. GitHub counts each file's downloads, and tools/usage.py reads those
# counts. Run this for every release, right after `gh release create`; a release without the files
# still works (checks ask GitHub's API instead), it just isn't counted.
set -eu

tag="${1:-}"
case "$tag" in
    v[0-9]*) ;;
    *) echo "Usage: tools/release-files.sh vX.Y.Z" >&2; exit 2 ;;
esac
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
for name in latest install; do
    printf '{"name": "Natter Den", "tag_name": "%s"}\n' "$tag" >"$work/$name.json"
done
gh release upload "$tag" "$work/latest.json" "$work/install.json" --clobber --repo Officialbabs/natter
echo "Attached latest.json and install.json to $tag."
