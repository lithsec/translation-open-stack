"""One model, many callers: Hy-MT2 and MADLAD each run on one GPU and translate for every language of every
room. A lock would make them queue call by call. A Batcher runs whatever waits as one batch instead, and a
caller gets its own answer as soon as that is done, not when the slowest of the batch is.

    b = Batcher(run, "madlad")
    b.call(["a", "b"])           -> their results, in order (raises what run() raised)

run(items, done) decodes a batch. It may call done(i, result) for items that finish early, and returns the
results of all of them (only those not yet handed out are read).

A batch that fails with more than one caller in it is run again caller by caller, so one caller's bad input or a
batch too large for the card does not take the others with it.
"""
import contextvars
import threading
from collections import deque
from concurrent.futures import Future

# Set around a translation for a ?priority=1 listener (pipeline.py): what it needs goes into a batch before, and
# without, the rest. Only an ordering among waiting work: nothing running is stopped.
PRIORITY = contextvars.ContextVar("translation_priority", default=False)

# How long a batch waits for more once there is work: a room hands over its languages one by one, microseconds apart.
GATHER_S = 0.005


class Batcher:
    def __init__(self, run, name, max_items=24, gather_s=GATHER_S):
        self.run, self.name, self.max_items, self.gather_s = run, name, max_items, gather_s
        self._waiting = deque()          # (item, future, the call it belongs to, priority)
        self._cv = threading.Condition()
        self._thread = None

    def call(self, items):
        call, prio = object(), PRIORITY.get()
        futures = [Future() for _ in items]
        with self._cv:
            self._waiting.extend((x, f, call, prio) for x, f in zip(items, futures))
            if self._thread is None:
                self._thread = threading.Thread(target=self._loop, daemon=True, name=f"batch-{self.name}")
                self._thread.start()
            self._cv.notify()
        return [f.result() for f in futures]

    def _take(self):
        """The next batch: the priority work that waits, else the oldest."""
        urgent = [w for w in self._waiting if w[3]]
        batch = (urgent or list(self._waiting))[:self.max_items]
        ids = {id(w[1]) for w in batch}
        self._waiting = deque(w for w in self._waiting if id(w[1]) not in ids)
        return batch

    def _loop(self):
        while True:
            with self._cv:
                while not self._waiting:
                    self._cv.wait()
                if len(self._waiting) < self.max_items:
                    self._cv.wait_for(lambda: len(self._waiting) >= self.max_items, self.gather_s)
                batch = self._take()
            self._run(batch)

    def _run(self, batch):
        def done(i, result):
            if not batch[i][1].done():
                batch[i][1].set_result(result)
        try:
            for i, result in enumerate(self.run([w[0] for w in batch], done)):
                done(i, result)
        except Exception as e:
            left = [w for w in batch if not w[1].done()]
            calls = list(dict.fromkeys(w[2] for w in left))
            if len(calls) > 1:
                for c in calls:
                    self._run([w for w in left if w[2] is c])
                return
            for w in left:
                w[1].set_exception(e)
            return
        for w in batch:
            if not w[1].done():
                w[1].set_exception(RuntimeError(f"{self.name}: no result"))
