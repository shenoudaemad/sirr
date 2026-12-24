#!/usr/bin/env bash
# Reproduce the run shown in docs/screenshots against the local SOCKS5 fixture proxy.
set -euo pipefail
cd "$(dirname "$0")/.."

PORT="${PORT:-19050}"
WORK="${WORK:-/tmp/sirr-demo}"
rm -rf "$WORK"
mkdir -p "$WORK"
cp -r tests/fixtures "$WORK/fixtures"

python3 -m tests.serve_fixtures --port "$PORT" --root "$WORK/fixtures" >"$WORK/proxy.log" 2>&1 &
PROXY=$!
trap 'kill $PROXY 2>/dev/null || true' EXIT
sleep 0.6

SIRR="python3 -m sirr"
DB="$WORK/sirr.db"
AUDIT="$WORK/audit.jsonl"
COMMON="--db $DB --audit $AUDIT --socks-host 127.0.0.1 --socks-port $PORT"

{
  echo "\$ sirr crawl --seed http://alphabazaar.onion/ --seed http://zetachange.onion/ --delay 0.35 --max-pages 12 --max-per-host 5"
  $SIRR crawl --seed http://alphabazaar.onion/ --seed http://zetachange.onion/ \
      --delay 0.35 --max-pages 12 --max-per-host 5 $COMMON
} >"$WORK/01-crawl.txt" 2>&1

$SIRR alerts add "shortwave" $COMMON >>"$WORK/01-crawl.txt" 2>&1

# a page changes between crawls, so change tracking has something to show
python3 - "$WORK" <<'PY'
import sys, pathlib
p = pathlib.Path(sys.argv[1]) / "fixtures/hosts/zetachange.onion/index.html"
p.write_text(p.read_text().replace(
    "Version one of the notes. The bazaar opens at noon.",
    "Version two of the notes. The bazaar opens at nine and closes at six."))
PY

{
  echo ""
  echo "\$ sirr crawl --seed http://zetachange.onion/ --delay 0.35 --max-pages 2"
  $SIRR crawl --seed http://zetachange.onion/ --delay 0.35 --max-pages 2 --max-per-host 2 $COMMON
  echo ""
  echo "\$ sirr audit --limit 6"
  $SIRR audit --limit 6 $COMMON
} >>"$WORK/01-crawl.txt" 2>&1

{
  echo "\$ sirr search \"merchant\""
  $SIRR search "merchant" $COMMON
  echo "\$ sirr search \"bazaaar\""
  $SIRR search "bazaaar" --limit 3 $COMMON
  echo "\$ sirr stats"
  $SIRR stats $COMMON
} >"$WORK/02-search.txt" 2>&1

{
  echo "\$ sirr changes --url zetachange.onion"
  $SIRR changes --url zetachange.onion $COMMON
  echo ""
  echo "\$ sirr alerts hits"
  $SIRR alerts hits $COMMON
  echo ""
  echo "\$ sirr export --query \"shortwave radio\" --format html --out report.html"
  $SIRR export --query "shortwave radio" --format html --out "$WORK/report.html" $COMMON
  echo "\$ sirr export --query \"shortwave radio\" --format csv --out report.csv"
  $SIRR export --query "shortwave radio" --format csv --out "$WORK/report.csv" $COMMON
  echo ""
  echo "\$ head -3 report.csv"
  head -3 "$WORK/report.csv"
} >"$WORK/03-changes.txt" 2>&1

{
  echo "\$ sirr verify"
  $SIRR verify --db "$DB" --audit "$AUDIT" || true
  echo ""
  echo "\$ sirr doctor"
  $SIRR doctor --db "$DB" --audit "$AUDIT" || true
} >"$WORK/04-verify.txt" 2>&1

echo "demo output in $WORK"
