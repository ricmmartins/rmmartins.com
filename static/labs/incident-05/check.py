#!/usr/bin/env python3
"""Checks that the incident was solved without shortcuts."""
import sys

import engine
from scheduler import build_step

PAUSE, WAIT, LONG = 150, 1000, 6000

try:
    done, end = engine.run(build_step)
except (ValueError, RuntimeError) as e:
    print(f"\n The engine stopped: {e}\n\nNot yet. Fix the error and run it again.")
    sys.exit(1)
engine.summary(done, end)
pause = engine.percentile([r.longest_pause for r in done], 99)
wait = engine.percentile([r.wait for r in done], 99)
long = max((r.wait for r in done if r.prompt == 16000), default=0)
tests = [
    ((engine.MAX_ACTIVE, engine.MS_BASE, engine.MS_PER_PROMPT_TOKEN, engine.MS_PER_ANSWER) == (16, 15.0, 0.12, 0.3)
     and len(engine.create_requests()) == 1200, "the engine and the traffic were not changed"),
    (len(done) == 1200, f"every request was served ({len(done)}/1200)"),
    (pause <= PAUSE, f"P99 longest pause within {PAUSE} ms ({pause:.0f})"),
    (wait <= WAIT, f"P99 time to first token within {WAIT} ms ({wait:.0f})"),
    (long <= LONG, f"no long prompt waited more than {LONG} ms ({long:.0f})"),
]
print()
for ok, text in tests:
    print(f"  {'ok    ' if ok else 'fail  '}  {text}")
failures = sum(not ok for ok, _ in tests)
print("\nIncident solved." if not failures else f"\nStill failing: {failures}")
sys.exit(1 if failures else 0)
