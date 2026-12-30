#!/usr/bin/env python3
"""Decides what the engine does in each step. This is the file you change.

Each request has: id, prompt, output, prompt_left (tokens not processed yet).
"""
from engine import MAX_ACTIVE


def build_step(queue, active):
    """Return a list of (request, prompt tokens to process now).

    queue:  waiting requests, oldest first
    active: requests already admitted (processing prompt or generating answer)
    """
    slots = MAX_ACTIVE - len(active)
    return [(req, req.prompt_left) for req in queue[:slots]]


if __name__ == "__main__":
    import engine
    engine.summary(*engine.run(build_step))
