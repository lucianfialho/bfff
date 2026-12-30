#!/bin/bash
# Install the pinned Blood release for this system into DIR and check its hash.
#   .github/install-blood.sh DIR
set -euo pipefail
version=0.0.25
case "$(uname -s) $(uname -m)" in
  "Linux x86_64")
    system=linux-x86_64 sum=sha256sum
    sha256=0c5e90877eda2a174500dbe02f37b35b0c5e771a7e60919b3eb42cb517fd7e84 ;;
  "Darwin arm64")
    system=macos-arm64 sum="shasum -a 256" # every Mac has shasum
    sha256=d480f13c805a11a829297fd5dcc9cb0cef71fbcbbacae87725dd3edaabdbe566 ;;
  *) echo "no pinned Blood release for $(uname -s) $(uname -m)" >&2; exit 1 ;;
esac
mkdir -p "$1"
curl -fsSL --retry 3 -o "$1/blood.tar.gz" "https://github.com/anomalyco/blood/releases/download/v$version/blood-$version-$system.tar.gz"
echo "$sha256  $1/blood.tar.gz" | $sum -c -
tar xzf "$1/blood.tar.gz" -C "$1"
rm "$1/blood.tar.gz"
"$1/blood" --version
