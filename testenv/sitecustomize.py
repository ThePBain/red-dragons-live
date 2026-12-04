"""Loaded by every Python the test runner starts (test.py puts this folder on PYTHONPATH), so the
gate is the same on any day and with any network:

  RDL_TEST_OFFLINE=1        connections to anything but this computer fail at once (a test that
                            reached a school's site or GitHub would pass or skip by luck)
  RDL_TEST_TODAY=2027-02-25 the clock reads that day (same time of day): to prove a test doesn't
                            change its answer, or start skipping, as the season goes on

Nothing here runs outside tests: the site build and the publishers never set these.
"""
import os

_LOCAL = ("localhost", "127.0.0.1", "::1", "::ffff:127.0.0.1", "0.0.0.0", "")


def _local(host):
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    host = (host or "").strip("[]").lower()
    return host in _LOCAL or host.startswith("127.") or host.endswith(".localhost")


def block_network():
    import socket

    class NetworkBlocked(OSError):
        pass

    def refuse(where):
        raise NetworkBlocked(f"no network in tests (tried {where}); test.py blocks it so the gate never "
                             "depends on another site being up")

    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def check(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple) and not _local(address[0]):
            refuse(f"{address[0]}:{address[1]}")

    def connect(self, address):
        check(self, address)
        return real_connect(self, address)

    def connect_ex(self, address):
        check(self, address)
        return real_connect_ex(self, address)

    def getaddrinfo(host, *a, **k):
        if not _local(host):
            refuse(str(host))
        return real_getaddrinfo(host, *a, **k)

    socket.socket.connect, socket.socket.connect_ex = connect, connect_ex
    socket.getaddrinfo = getaddrinfo
    socket.NetworkBlocked = NetworkBlocked


def fake_today(day):
    from fakeclock import fake_today as fake        # testenv/fakeclock.py (the screen tests use it too)
    fake(day)


def run_the_next_sitecustomize():
    """This file takes the name of Python's own sitecustomize.py (Homebrew's reorders sys.path and sets
    sys.executable), so run that one too: the gate's Python is then set up as a publish's is."""
    import importlib.machinery
    import importlib.util
    import sys
    here = os.path.dirname(os.path.abspath(__file__))
    rest = [p for p in sys.path if os.path.abspath(p or os.curdir) != here]
    spec = importlib.machinery.PathFinder.find_spec("sitecustomize", rest)
    if spec and spec.origin and os.path.abspath(spec.origin) != os.path.abspath(__file__):
        spec.loader.exec_module(importlib.util.module_from_spec(spec))


run_the_next_sitecustomize()
if os.environ.get("RDL_TEST_OFFLINE"):
    block_network()
if os.environ.get("RDL_TEST_TODAY"):
    fake_today(os.environ["RDL_TEST_TODAY"])
