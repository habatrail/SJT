#!/bin/bash
# Run the SJT tests on the Pi desktop. Takes over the mouse and keyboard - hands off while it runs.
#   ./run-tests.sh          quick: formatting/contrast, self-check, main suite without the 100-batch run (~2 min)
#   ./run-tests.sh full     adds the 100-batch run (~8 min)
#   ./run-tests.sh long     adds the 38-minute long-stage + 1000-batch run
cd "$(dirname "$0")"
fail=0
run() { echo; echo "######## $1"; shift; "$@" || fail=1; }
run "Timer text and colour contrast" python3 tests/test_format.py
run "Self-check: screen checks catch a hidden window" python3 tests/sjt_selfcheck.py
if [ "$1" = "full" ] || [ "$1" = "long" ]; then
  run "Main suite incl. 100 batches" python3 tests/sjt_drive.py
else
  run "Main suite" env SJT_N=0 python3 tests/sjt_drive.py
fi
[ "$1" = "long" ] && run "Long tests" python3 tests/sjt_long.py
echo; [ $fail = 0 ] && echo "ALL PASSED" || echo "SOME TESTS FAILED - see above"
exit $fail
