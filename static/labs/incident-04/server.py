#!/usr/bin/env python3
"""The server that crashes with CUDA out of memory. This is the file you change.

gpu.free() returns the bytes free right now.
BYTES_PER_TOKEN is how much each token takes in the KV cache.
"""
from gpu import BYTES_PER_TOKEN, KVCache


class Server:
    def __init__(self, gpu):
        self.gpu = gpu
        self.active = {}
        self.caches = {}

    def can_start(self, req):
        """Can the next request in the queue start now?"""
        return len(self.active) < 10

    def start(self, req):
        self.caches[req.id] = KVCache(self.gpu, req.prompt)
        self.active[req.id] = req

    def generate_token(self, req):
        self.caches[req.id].grow()

    def finish(self, req):
        del self.active[req.id]


if __name__ == "__main__":
    import traffic
    traffic.summary(traffic.run(Server))
