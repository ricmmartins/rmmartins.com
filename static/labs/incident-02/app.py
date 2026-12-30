#!/usr/bin/env python3
"""The application that is getting 429s. This is the file you change.

Two workloads share the same deployment:
  - chat: 1 user question per second, for 30 seconds
  - batch: 60 documents to summarize, with nobody waiting
"""
import threading, time

from client import Client, RateLimitError

QUESTIONS = 30
DOCUMENTS = 60


def create_client(base_url):
    return Client(base_url)


def call(client, text, source, ident):
    """Return True if a response came back."""
    for attempt in range(5):
        try:
            client.ask(text, source=source, ident=ident)
            return True
        except RateLimitError:
            continue
    return False


def run_batch(client, results):
    """Summarize every document."""
    threads = []
    for n in range(DOCUMENTS):
        t = threading.Thread(target=lambda n=n: results.__setitem__(
            n, call(client, f"Summarize document {n}", "batch", n)))
        t.start()
        threads.append(t)
    for t in threads:
        t.join()


# No need to change anything below: this is the user traffic.
def run_chat(client, results, waits):
    def one(n):
        start = time.monotonic()
        results[n] = call(client, f"Question {n}", "chat", n)
        waits[n] = time.monotonic() - start

    threads = []
    for n in range(QUESTIONS):
        t = threading.Thread(target=one, args=(n,))
        t.start()
        threads.append(t)
        time.sleep(1)
    for t in threads:
        t.join()


def run(base_url):
    client = create_client(base_url)
    chat, waits, batch = [False] * QUESTIONS, [0.0] * QUESTIONS, [False] * DOCUMENTS
    t1 = threading.Thread(target=run_chat, args=(client, chat, waits))
    t1.start()
    time.sleep(3)
    t2 = threading.Thread(target=run_batch, args=(client, batch))
    t2.start()
    t1.join()
    t2.join()
    return chat, waits, batch


if __name__ == "__main__":
    import server
    s, state = server.create()
    print("Running for about 30 seconds...")
    chat, waits, batch = run(f"http://127.0.0.1:{s.server_port}")
    server.summary(state, chat, batch)
    print(f" Longest chat wait:      {max(waits):.1f} s")
