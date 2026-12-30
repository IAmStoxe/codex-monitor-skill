import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
import uuid
from unittest.mock import patch

SCRIPTS = Path(__file__).parent / "codex-monitor" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import monitor


class LiveTests(unittest.TestCase):
    def start(self, *args):
        owner = str(uuid.uuid4())
        proc = subprocess.Popen(
            [sys.executable, str(SCRIPTS / "monitor.py"), "watch", "test", *args],
            env=dict(os.environ, CODEX_THREAD_ID=owner), stdout=subprocess.PIPE, text=True)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait, timeout=3)
        self.addCleanup(proc.kill)
        header = proc.stdout.readline()
        self.assertIn(owner, header)
        self.assertIn(f"pid={proc.pid} ", header)
        return proc, header.split("ticket=")[1].strip()

    def test_default_runs_until_cancel(self):
        p, ticket = self.start()
        monitor.send(ticket, "ready", "first")
        time.sleep(.4)
        monitor.send(ticket, "failed", "second")
        time.sleep(.4)
        monitor.send(ticket, "cancel", "stop")
        lines = p.communicate(timeout=3)[0].splitlines()
        self.assertEqual([line.split()[-1] for line in lines],
                         ["ready=1", "failed=1", "cancelled"])

    def test_timeout_flushes_pending_batch(self):
        p, ticket = self.start("--ttl", "1", "--batch-ms", "5000")
        monitor.send(ticket, "changed", "last")
        self.assertIn("changed=1 ended (timeout)", p.communicate(timeout=3)[0])

    def test_repeat(self):
        p, ticket = self.start("--limit", "2")
        self.assertEqual(monitor.send(ticket, "ready", "1"), "accepted")
        self.assertEqual(monitor.send(ticket, "ready", "1"), "duplicate")
        monitor.send(ticket, "ready", "2")
        time.sleep(.35)
        monitor.send(ticket, "failed", "3")
        lines = p.communicate(timeout=3)[0].splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("ready=2", lines[0])
        self.assertIn("failed=1 ended (batch cap)", lines[1])
        self.assertIn("restart", lines[1])

    def test_isolation(self):
        a, ta = self.start("--limit", "1")
        b, tb = self.start()
        with self.assertRaises(ValueError):
            monitor.send(ta.split(".")[0] + "." + tb.split(".")[1], "ready", "1")
        monitor.send(tb, "cancel", "2")
        monitor.send(ta, "blocked", "1")
        self.assertIn("cancelled", b.communicate(timeout=3)[0])
        self.assertIn("blocked=1", a.communicate(timeout=3)[0])

    def test_timeout(self):
        p, _ = self.start("--ttl", "1")
        self.assertIn("timeout). If still needed, restart", p.communicate(timeout=3)[0])

    def test_filter(self):
        p, ticket = self.start("--limit", "1")
        subprocess.run([sys.executable, str(SCRIPTS / "monitor.py"), "signal",
                        ticket, "changed", "--contains", "OK"],
                       input="noise\nOK private\nOK private\n", text=True, check=True)
        output = p.communicate(timeout=3)[0]
        self.assertIn("changed=2", output)
        self.assertNotIn("private", output)

    def test_pipe_delivers_before_eof(self):
        watcher, ticket = self.start("--limit", "1", "--ttl", "5")
        with subprocess.Popen(
                [sys.executable, str(SCRIPTS / "monitor.py"), "signal",
                 ticket, "failed", "--contains", "ERROR"],
                stdin=subprocess.PIPE) as sender:
            sender.stdin.write(b"irrelevant\nERROR test\n")
            sender.stdin.flush()
            result = watcher.communicate(timeout=3)[0]
            self.assertIn("failed=1", result)
            self.assertIsNone(sender.poll())
        self.assertEqual(sender.returncode, 0)

    def test_utf8_pipe(self):
        p, ticket = self.start("--ttl", "2", "--limit", "1")
        subprocess.run([sys.executable, str(SCRIPTS / "monitor.py"), "signal",
                        ticket, "ready", "--contains", "🔍"],
                       env=dict(os.environ, PYTHONIOENCODING="cp1252"),
                       input=b"bad\xff\n" + "🔍 private\n".encode(), check=True)
        self.assertIn("ready=1", p.communicate(timeout=3)[0])

    def test_invalid(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                monitor.thread_id()
        for args in [("x", 0, 1, 0), ("x", 10, 101, 0), ("a b", 1, 1, 0)]:
            with self.assertRaises(ValueError):
                monitor.watch(*args)

class ScriptTests(unittest.TestCase):
    def start(self, source, *args):
        import tempfile
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        script = Path(folder.name, "health.py")
        script.write_text(source, encoding="utf-8")
        proc = subprocess.Popen(
            [sys.executable, str(SCRIPTS / "monitor.py"), "run", str(script), *args],
            env=dict(os.environ, CODEX_THREAD_ID=str(uuid.uuid4())),
            stdout=subprocess.PIPE, encoding="utf-8")
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait, timeout=3)
        self.addCleanup(proc.kill)
        header = proc.stdout.readline()
        self.assertIn("[monitor health#", header)
        return proc, header.split("ticket=")[1].strip()

    def test_live_and_cancel(self):
        source = "import time\nprint('down')\ntime.sleep(.5)\nprint('up')\ntime.sleep(60)"
        p, ticket = self.start(source, "--ttl", "5")
        self.assertIn("events=1 down", p.stdout.readline())
        self.assertIn("events=1 up", p.stdout.readline())
        self.assertIsNone(p.poll())
        monitor.send(ticket, "cancel", "stop")
        self.assertIn("cancelled", p.communicate(timeout=3)[0])

    def test_burst(self):
        p, _ = self.start("print('x'*100000)\nprint('a\\x1bb\\n\\nc\\ndropped')", "--batch-ms", "2000")
        out = p.communicate(timeout=3)[0]
        self.assertIn("events=4", out)
        self.assertIn("... | ab | c", out)
        self.assertNotIn("dropped", out)
        self.assertLess(len(out), 320)

    def test_timeout(self):
        p, _ = self.start("import time; time.sleep(60)", "--ttl", "1")
        self.assertIn("timeout", p.communicate(timeout=3)[0])

    def test_failure(self):
        p, _ = self.start("import sys; print('private', file=sys.stderr); sys.exit(3)")
        out = p.communicate(timeout=3)[0]
        self.assertIn("script exit 3", out)
        self.assertNotIn("private", out)

    def test_one_shot(self):
        p, _ = self.start("import time; print('ready'); time.sleep(60)", "--limit", "1")
        self.assertIn("ready ended (batch cap)", p.communicate(timeout=3)[0])
