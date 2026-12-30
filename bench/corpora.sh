#!/bin/bash
# Download and unpack the two test repositories, with varied file times (set_mtimes.py).
#
#   bench/corpora.sh DIR [vscode] [linux]      -> DIR/vscode, DIR/linux
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
dir=$1; shift
[ $# -gt 0 ] || set -- vscode linux
mkdir -p "$dir"
sum=sha256sum; command -v sha256sum > /dev/null || sum="shasum -a 256" # not every macOS has sha256sum

get() { # name url sha256
  if [ -e "$dir/$1" ]; then echo "$dir/$1 exists"; return; fi
  curl -fsSL --retry 3 -o "$dir/$1.tar" "$2"
  echo "$3  $dir/$1.tar" | $sum -c -
  mkdir "$dir/$1.part"
  tar xf "$dir/$1.tar" -C "$dir/$1.part" --strip-components=1
  rm "$dir/$1.tar"
  python3 "$here/set_mtimes.py" "$dir/$1.part"
  mv "$dir/$1.part" "$dir/$1"
}

for name in "$@"; do
  case $name in
    vscode) get vscode https://github.com/microsoft/vscode/archive/refs/tags/1.151.1.tar.gz \
      065cb1bae23dc8e36a2d3fa00470ed065956768801f1edb816d2ce00c971e33f ;;
    linux) get linux https://cdn.kernel.org/pub/linux/kernel/v7.x/linux-7.4.tar.xz \
      59e4a4492710120c2bbbb4308a230137d40e5c3addfda656ef443153f02c5db6 ;;
    *) echo "unknown corpus: $name" >&2; exit 2 ;;
  esac
done
