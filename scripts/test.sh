#!/bin/sh
# Run every check in tests/. Plain Python 3, no packages needed.
# The VM tests expect systemctl calls, so they pin the runner; tests/test_embedded.py covers the other one itself.
export MC_RUNNER=${MC_RUNNER:-systemd}
cd "$(dirname "$0")/.." || exit 1
fail=0
for t in tests/test_*.py; do
  printf '%s: ' "$(basename "$t")"
  if out=$(python3 -u "$t" 2>&1); then echo "$out" | tail -1; else echo FAILED; echo "$out" | tail -15; fail=1; fi
done
exit $fail
