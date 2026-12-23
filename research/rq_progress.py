"""Lightweight atomic JSON progress writer for long-running research scripts (T-408)."""
import json
import os
import time


class Progress:
    def __init__(self, step, total=0, unit='items', path=None, min_interval=0.5):
        self.path = path or os.environ.get('RQ_PROGRESS') or os.environ.get('DMSH_PROGRESS') or ''
        self.step = step
        self.total = total
        self.unit = unit
        self.min_interval = min_interval
        self.started_at = time.time()
        self._last = 0.0

    def update(self, done, step=None, force=False, **extra):
        if not self.path:
            return
        now = time.time()
        step_changed = step is not None and step != self.step
        if step is not None:
            self.step = step
        if not force and not step_changed and (now - self._last) < self.min_interval:
            return
        self._last = now
        data = {'step': self.step, 'done': done, 'total': self.total, 'unit': self.unit, 'started_at': self.started_at}
        data.update(extra)
        tmp = f'{self.path}.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        os.replace(tmp, self.path)
