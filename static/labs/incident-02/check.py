#!/usr/bin/env python3
"""Checks that the incident was solved without shortcuts. Takes about 45 seconds."""
import sys

import app, server

s, state = server.create()
print("Testing your version of app.py...")
chat, waits, batch = app.run(f"http://127.0.0.1:{s.server_port}")
server.summary(state, chat, batch)

accepted = {(o, i) for _, o, i, ok in state.records if ok}
total = len(state.records)
n_chat = sum(("chat", i) in accepted for i in range(30))
n_batch = sum(("batch", i) in accepted for i in range(60))
chat_end = max((t for t, o, _, _ in state.records if o == "chat"), default=0)

# With the service down, how many requests does a single ask produce?
s2, down = server.create()
down.reject_all = True
gave_up = app.call(app.create_client(f"http://127.0.0.1:{s2.server_port}"), "test", "chat", 0) is False
per_ask = len(down.records)

tests = [
    (server.RPM == 300 and server.PER_SECOND == 5 and server.SQUEEZE == (14, 18, 2),
     "the service limit was not changed"),
    (n_chat == 30, f"all 30 chat questions were answered ({n_chat})"),
    (n_batch == 60, f"all 60 documents were processed ({n_batch})"),
    (max(waits) <= 5, f"no user waited more than 5 s ({max(waits):.1f} s)"),
    (total <= 150, f"at most 150 requests for 90 asks ({total})"),
    (gave_up and 2 <= per_ask <= 7,
     f"with the service down, one ask produces 2 to 7 requests ({per_ask})"),
    (chat_end >= 28, "the chat traffic was not reduced"),
]
print()
for ok, text in tests:
    print(f"  {'ok    ' if ok else 'fail  '}  {text}")
failures = sum(not ok for ok, _ in tests)
print("\nIncident solved." if not failures else f"\nStill failing: {failures}")
sys.exit(1 if failures else 0)
