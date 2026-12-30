"""Measure local idle CPU and event-to-stdout latency, excluding Codex scheduling."""
import contextlib
import os
import queue
import statistics
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from test_monitor import monitor


class Lines:
    def __init__(self):
        self.lines = queue.Queue()
        self.pending = ""

    def write(self, text):
        self.pending += text
        if self.pending.endswith("\n"):
            self.lines.put(self.pending.strip())
            self.pending = ""

    def flush(self):
        pass


if __name__ == "__main__":
    # This isolated benchmark never delivers events to a Codex turn.
    os.environ["CODEX_THREAD_ID"] = str(uuid.uuid4())
    output = Lines()
    delays = []
    with contextlib.redirect_stdout(output):
        watcher = threading.Thread(target=monitor.watch, args=("bench", 30, 11, 200), daemon=True)
        watcher.start()
        ticket = output.lines.get(timeout=3).split("ticket=")[1]
        cpu = time.process_time()
        time.sleep(3)
        idle = time.process_time() - cpu
        for i in range(10):
            start = time.perf_counter()
            monitor.send(ticket, "ready", str(i))
            assert "ready=1" in output.lines.get(timeout=2)
            delays.append((time.perf_counter() - start) * 1000)
        with ThreadPoolExecutor(8) as workers:
            replies = list(workers.map(lambda _: monitor.send(ticket, "ready", "retry"), range(32)))
        assert replies.count("accepted") == 1
        assert "ready=1 ended" in output.lines.get(timeout=2)
        watcher.join(2)
        assert not watcher.is_alive()
    print(f"Idle CPU over 3s: {idle:.4f}s. 10 batches: median {statistics.median(delays):.1f} ms, max {max(delays):.1f} ms. 32 concurrent retries: 1 event.")
