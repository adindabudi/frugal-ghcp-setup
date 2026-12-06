#!/usr/bin/env bash
# Build the guide (mdBook) into site/book/.
# Usage: site/build.sh               build once
#        site/build.sh serve [port]  serve it with live reload on http://localhost:3000
set -euo pipefail
cd "$(dirname "$0")"
MDBOOK=${MDBOOK:-mdbook}
if ! command -v "$MDBOOK" >/dev/null 2>&1; then
  echo "site/build.sh: $MDBOOK is not on PATH; install mdBook 0.5 (https://rust-lang.github.io/mdBook/) or set MDBOOK" >&2
  exit 1
fi
if [ "${1:-}" = "serve" ]; then
  exec "$MDBOOK" serve -n 127.0.0.1 -p "${2:-3000}"
fi
"$MDBOOK" build
touch book/.nojekyll
echo "built: site/book"
