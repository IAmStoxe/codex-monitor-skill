"""Bounded, turn-local signals. Python 3.10+, standard library only."""
import argparse
from collections import Counter, OrderedDict
import os
from pathlib import Path
import queue
import subprocess
import threading
import re
import secrets
import signal
import socket
import sys
import time
import uuid

HISTORY_SIZE = 4096
HOST = "127.0.0.1"
STATES = ("ready", "failed", "blocked", "changed", "cancel")
SLUG = r"[A-Za-z0-9_-]{1,32}"


def thread_id():
    value = os.getenv("CODEX_THREAD_ID") or os.getenv("CODEX_SESSION_ID")
    if not value:
        raise ValueError("Missing Codex thread identity")
    return str(uuid.UUID(value))


def receive(server, secret, timeout, seen):
    server.settimeout(timeout)
    try:
        conn, _ = server.accept()
    except TimeoutError:
        return
    with conn:
        # A batch boundary must not cut an accepted signal short.
        conn.settimeout(0.5)
        try:
            with conn.makefile("rb") as stream:
                line = stream.readline(128)
            if not line.endswith(b"\n"):
                return
            token, status, key = line.decode("ascii").split()
            if not secrets.compare_digest(token, secret):
                return
            if status not in STATES or not re.fullmatch(SLUG, key):
                return
            duplicate = key in seen and status != "cancel"
            conn.sendall(b"duplicate\n" if duplicate else b"accepted\n")
            if not duplicate:
                seen[key] = None
                if len(seen) > HISTORY_SIZE:
                    seen.popitem(last=False)
                return status
        except (ValueError, OSError):
            return


def read_events(child, inbox):
    """Keep the pipe bounded even if a producer forgets its newlines."""
    with child.stdout as stream:
        while chunk := stream.readline(4096):
            line = chunk.decode("utf-8", "replace").strip()
            text = "".join(c for c in line if c.isprintable())
            if text:
                inbox.put(("event", text[:157] + "..." if len(text) > 160 else text))
            while chunk and not chunk.endswith(b"\n"):
                chunk = stream.readline(4096)
    inbox.put(("exit", child.wait()))


def listen(server, secret, inbox):
    seen = OrderedDict()
    while True:
        try:
            status = receive(server, secret, None, seen)
        except OSError:
            return
        if status:
            inbox.put(("signal", status))
            if status == "cancel":
                return


def relay(prefix, ttl, limit, batch_ms, inbox):
    deadline = time.monotonic() + ttl
    until = deadline
    counts = Counter()
    samples = []
    reason = None
    while True:
        remaining = until - time.monotonic()
        if remaining > 0:
            try:
                kind, value = inbox.get(timeout=remaining)
            except queue.Empty:
                continue
            if kind == "exit":
                reason = f"script exit {value}"
            elif kind == "signal" and value == "cancel":
                print(prefix, "cancelled", flush=True)
                return
            else:
                if not counts:
                    until = min(deadline, time.monotonic() + batch_ms / 1000)
                if kind == "event":
                    if len(samples) < 3:
                        samples.append(value)
                    counts["events"] += 1
                else:
                    counts[value] += 1
                continue

        summary = " ".join(f"{k}={n}" for k, n in counts.items())
        if samples:
            summary += " " + " | ".join(samples)
        if counts and limit is not None:
            limit -= 1
        if not reason and limit == 0:
            reason = "batch cap"
        if not reason and time.monotonic() >= deadline:
            reason = "timeout"
        if reason:
            notice = f"ended ({reason}). If still needed, restart the monitor."
            print(prefix, (summary + " " + notice).strip(), flush=True)
            return
        print(prefix, summary, flush=True)
        counts.clear()
        samples.clear()
        until = deadline


def watch(label, ttl, limit, batch_ms, script=None):
    if not re.fullmatch(SLUG, label) or not 1 <= ttl <= 3600:
        raise ValueError("Use a short slug and 1–3600 seconds")
    if (limit is not None and not 1 <= limit <= 100) or not 0 <= batch_ms <= 5000:
        raise ValueError("Use 1–100 batches and 0–5000 ms")
    owner = thread_id()
    secret = secrets.token_hex(16)
    with socket.socket() as server:
        server.bind((HOST, 0))
        server.listen(16)
        port = server.getsockname()[1]
        prefix = f"[monitor {label}#{port}]"
        inbox = queue.Queue(maxsize=128)
        child = None
        try:
            if script:
                child = subprocess.Popen(
                    [sys.executable, "-u", str(script.resolve(strict=True))],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    env=dict(os.environ, PYTHONIOENCODING="utf-8"))
                threading.Thread(target=read_events, args=(child, inbox), daemon=True).start()
            threading.Thread(target=listen, args=(server, secret, inbox), daemon=True).start()
            print(f"{prefix} armed pid={os.getpid()} ttl={ttl}s batches={limit or 'unlimited'} "
                  f"thread={owner} ticket={port}.{secret}", flush=True)
            relay(prefix, ttl, limit, batch_ms, inbox)
        finally:
            if child and child.poll() is None:
                child.kill()
                child.wait()


def send(ticket, status, key):
    if not re.fullmatch(r"[0-9]{1,5}\.[a-f0-9]{32}", ticket):
        raise ValueError("Invalid ticket")
    port, secret = ticket.split(".")
    if not 1 <= int(port) <= 65535 or not re.fullmatch(SLUG, key) or status not in STATES:
        raise ValueError("Invalid signal")
    with socket.create_connection((HOST, int(port)), timeout=2) as conn:
        conn.sendall(f"{secret} {status} {key}\n".encode("ascii"))
        with conn.makefile("rb") as stream:
            reply = stream.readline(16)
        if reply not in (b"accepted\n", b"duplicate\n"):
            raise ValueError("Signal rejected")
        return reply.decode().strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    options = argparse.ArgumentParser(add_help=False)
    options.add_argument("--ttl", type=int, default=300, help="seconds until expiry (default 300)")
    options.add_argument("--limit", type=int, help="stop after N batches")
    options.add_argument("--batch-ms", type=int, default=200)
    run = commands.add_parser("run", parents=[options], help="watch a verified Python script")
    run.add_argument("script", type=Path)
    run.add_argument("--label", help="short label (default: script stem)")
    commands.add_parser("watch", parents=[options], help="listen for external signals").add_argument("label")
    emit = commands.add_parser("signal")
    emit.add_argument("ticket")
    emit.add_argument("status", choices=STATES)
    group = emit.add_mutually_exclusive_group()
    group.add_argument("--id", help="unique event slug, reuse on retry")
    group.add_argument("--contains", help="signal for matching stdin lines only")
    args = parser.parse_args()
    try:
        if args.action == "run":
            sys.stdout.reconfigure(encoding="utf-8")
            watch(args.label or args.script.stem, args.ttl, args.limit, args.batch_ms, args.script)
        elif args.action == "watch":
            watch(args.label, args.ttl, args.limit, args.batch_ms)
        elif args.contains is not None:
            if not args.contains or args.status == "cancel":
                raise ValueError("Use a nonempty filter and event status")
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")
            for line in sys.stdin:
                if args.contains in line:
                    send(args.ticket, args.status, secrets.token_hex(8))
        else:
            print(send(args.ticket, args.status, args.id or secrets.token_hex(8)))
    except (OSError, ValueError) as error:
        parser.error(str(error))


def shutdown(signum, frame):
    # Unwind watch() so a terminal hangup also reaps the script on POSIX.
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    if os.name == "posix":
        signal.signal(signal.SIGHUP, shutdown)
        signal.signal(signal.SIGTERM, shutdown)
    main()
