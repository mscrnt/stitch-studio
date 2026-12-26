#!/bin/sh
# The backend tests inside an image, several modules at a time: each test module (as `unittest discover -s tests` finds
# test_*.py) runs in its own disposable container with its own copy of the tests, so modules never share a folder, a
# port or a process. The pinned English OCR pack is installed once, and every module gets a copy. Explicit test data in
# disposable memory only, never in the image, release artifacts or an operator's library.
#   PARALLEL=4 SHARD=1/3 sh scripts/backend_tests.sh IMAGE BACKEND_DIR LOG_DIR
# SHARD=i/n runs the i-th of n parts (default 1/1, all of them): the modules in the order below are dealt to the parts
# back and forth (1, 2, 3, 3, 2, 1, ...), so that each part gets some long ones. Every module is in exactly one part.
# Prints each module's time and result, the whole log of every module that failed, and exits 1 if any failed.
set -u
if [ "${1:-}" = "--one" ]; then
  m=$2; start=$(date +%s)
  docker run --rm --entrypoint sh -v "$SRC:/src:ro" -v "$OCR:/ocr:ro" --tmpfs /work:mode=1777 \
    -e STITCH_TEST_OCR_MODELS=/work/ocr-fixture "$IMAGE" \
    -c "cp -r /src/. /work && mkdir /work/ocr-fixture && cp -r /ocr/. /work/ocr-fixture/ && cd /work/tests && PYTHONPATH=/work exec python -m unittest $m" \
    > "$LOGS/$m.log" 2>&1
  code=$?
  echo "$m $(( $(date +%s) - start )) $code" >> "$LOGS/summary.txt"
  echo "$m: $(( $(date +%s) - start ))s, $( [ $code -eq 0 ] && echo ok || echo "FAILED ($code)")"
  exit 0
fi

IMAGE=$1; SRC=$(cd "$2" && pwd); LOGS=$3; PARALLEL=${PARALLEL:-4}
mkdir -p "$LOGS" && LOGS=$(cd "$LOGS" && pwd)
: > "$LOGS/summary.txt"
OCR=$LOGS/ocr-fixture
mkdir -p "$OCR" && chmod 777 "$OCR"
docker run --rm --entrypoint sh -v "$SRC:/src:ro" -v "$OCR:/ocr" --tmpfs /work:mode=1777 "$IMAGE" \
  -c 'cp -r /src/. /work && cd /work && python -c "from pathlib import Path; from app.ocr import models; models.ROOT=Path(\"/ocr\"); models.install(\"en\", download=True)"' \
  || { echo "The pinned OCR pack could not be installed"; exit 1; }

# The longest modules first (as measured in CI, 2026-12-26), so that no long one starts last; every other module after
# them, in name order.
FIRST="test_privacy test_admission test_projects test_mail test_household test_ai_execution test_community test_social test_conversion
  test_library test_backups test_native_transfer test_native test_charts test_stitch_foundation test_stock test_ravelry_connections
  test_username_case test_extraction test_moderation"
ALL=$(cd "$SRC/tests" && ls test_*.py | sed 's/\.py$//')
ORDER=$( (for m in $FIRST; do echo "$ALL" | grep -x "$m"; done; echo "$ALL" | grep -v -x -F "$(echo $FIRST | tr ' ' '\n')") )
SHARD=${SHARD:-1/1}; part=${SHARD%/*}; parts=${SHARD#*/}
case "$part/$parts" in *[!0-9/]*|/*|*/) echo "SHARD must be i/n, not $SHARD"; exit 1;; esac
[ "$part" -ge 1 ] && [ "$part" -le "$parts" ] || { echo "SHARD must be i/n with 1 <= i <= n, not $SHARD"; exit 1; }
MINE=$(echo "$ORDER" | awk -v p="$part" -v n="$parts" '{ k = NR - 1; i = k % n; if (int(k / n) % 2) i = n - 1 - i; if (i == p - 1) print }')
echo "part $SHARD: $(echo "$MINE" | grep -c .) of $(echo "$ALL" | wc -l) modules"
export IMAGE SRC LOGS OCR
echo "$MINE" | xargs -P "$PARALLEL" -I{} sh "$0" --one {}

total=$(echo "$MINE" | grep -c .); ran=$(wc -l < "$LOGS/summary.txt")
failed=$(awk '$3 != 0 {print $1}' "$LOGS/summary.txt")
echo "modules: $total, ran: $ran; longest:"; sort -k2 -n -r "$LOGS/summary.txt" | head -8
for m in $failed; do echo "::group::$m (failed)"; cat "$LOGS/$m.log"; echo "::endgroup::"; done
[ "$ran" -eq "$total" ] && [ -z "$failed" ] || { echo "FAILED: ${failed:-a module did not run}"; exit 1; }
grep -h '^Ran ' "$LOGS"/test_*.log | awk '{n += $2} END {print "tests: " n}'
