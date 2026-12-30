#!/usr/bin/env python3
"""Checks that the incident was solved without shortcuts."""
import sys

import gpu, traffic
from server import Server

MAX_WAIT = 9000
r = traffic.run(Server)
traffic.summary(r)
tests = [
    (gpu.TOTAL == 24 * gpu.GIB and gpu.BYTES_PER_TOKEN == 131072 and gpu.WEIGHTS == 16_060_000_000
     and len(traffic.create_requests()) == 160, "the GPU and the traffic were not changed"),
    (r["error"] is None, "no CUDA out of memory"),
    (r["done"] == r["total"], f"every request was served ({r['done']}/{r['total']})"),
    (r["error"] is None and r["leftover"] == 0, "memory returns to the starting point when everything finishes"),
    (r["error"] is None and r["longest_wait"] <= MAX_WAIT, f"nobody waited more than {MAX_WAIT} steps in the queue ({r['longest_wait']})"),
]
print()
for ok, text in tests:
    print(f"  {'ok    ' if ok else 'fail  '}  {text}")
failures = sum(not ok for ok, _ in tests)
print("\nIncident solved." if not failures else f"\nStill failing: {failures}")
sys.exit(1 if failures else 0)
