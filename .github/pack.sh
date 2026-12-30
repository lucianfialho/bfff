#!/bin/bash
# Pack a program for a release, with the licences of everything in it, and write its checksum.
# The archive is named after the system this runs on, which has to be the one the program is for.
#   .github/pack.sh PROGRAM BLOOD_DIR OUT_DIR
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
case "$(uname -s) $(uname -m)" in
  "Linux x86_64") name=bfff-linux-x86_64 ;;
  "Darwin arm64") name=bfff-macos-arm64 ;;
  *) echo "no release for $(uname -s) $(uname -m)" >&2; exit 1 ;;
esac
mkdir -p "$3/$name"
install -m 755 "$1" "$3/$name/bfff"
cp "$here"/LICENSE "$here"/LICENSE-fff "$here"/LICENSE-frizbee "$3/$name/"
# the program contains parts of Blood's standard library and its `walk` package
cp "$2/LICENSE" "$3/$name/LICENSE-blood"
cp "$2/THIRD-PARTY-NOTICES.md" "$2/UNICODE-LICENSE.txt" "$3/$name/"
if [ "$(uname -s)" = Linux ]; then
  tar -C "$3" --sort=name --owner=0 --group=0 --numeric-owner -czf "$3/$name.tar.gz" "$name"
  sum=sha256sum
else
  # macOS's tar cannot sort, so it gets the names sorted; and its own metadata, as ._ files
  # and extended attributes, stays out of the archive
  (cd "$3" && find "$name" | LC_ALL=C sort |
    COPYFILE_DISABLE=1 tar --no-recursion --no-mac-metadata --no-xattrs --uid 0 --gid 0 --numeric-owner -czf "$name.tar.gz" -T -)
  sum="shasum -a 256"
fi
rm -r "${3:?}/$name"
(cd "$3" && $sum "$name.tar.gz" | tee "$name.tar.gz.sha256")
