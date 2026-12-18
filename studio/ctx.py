"""Which user the current code is running for.

Web requests get it from the session cookie (set by the middleware in server.py). Background threads have no
request, so they set it themselves from the job, recording or post they are working on. Every module that
touches user data asks here, which is what keeps one user's creators, clips and accounts away from
another's."""
import collections
import contextlib
import contextvars
import threading
import time

_uid = contextvars.ContextVar("peakcut_uid", default=None)


class NoUser(RuntimeError):
    pass


def uid() -> str:
    u = _uid.get()
    if u is None:
        raise NoUser("No signed-in user in this context")
    return u


def uid_or_none():
    return _uid.get()


def set_uid(u):
    """For a thread that works for one user for its whole life."""
    _uid.set(u)


@contextlib.contextmanager
def as_user(u):
    token = _uid.set(u)
    try:
        yield
    finally:
        _uid.reset(token)


class Stopped(BaseException):
    """The owner pressed Stop on this video (or it was stopped for being stuck). Nothing to report: the work just ends.
    Not an Exception on purpose, like KeyboardInterrupt: the many `except Exception` fallbacks (try the next model, use
    the loudness picker, skip this caption) must not swallow a Stop and carry on with the video."""


class Scope:
    """One video's Stop button. stop() wakes every wait and ends every program (ffmpeg and the like) the video started,
    so a stop takes a second or two instead of waiting for a long download or a long cut to end by itself."""

    def __init__(self):
        self.event = threading.Event()
        self.reason = "Stopped by you."
        self._procs = set()
        self._lock = threading.Lock()

    def stop(self, reason=None):
        if reason:
            self.reason = reason
        self.event.set()
        with self._lock:
            procs = list(self._procs)
        for p in procs:
            _kill(p)

    def add(self, p):
        with self._lock:
            self._procs.add(p)
        if self.event.is_set():                   # stopped a moment ago: this one must not run either
            _kill(p)

    def drop(self, p):
        with self._lock:
            self._procs.discard(p)


def _kill(p):
    try:
        p.kill()
    except (OSError, ValueError):
        pass


_scope = contextvars.ContextVar("peakcut_stop_scope", default=None)


def scope():
    return _scope.get()


def stopped() -> bool:
    s = _scope.get()
    return bool(s and s.event.is_set())


def check():
    """Raises Stopped when the video this code works for was stopped. Cheap: call it between steps and inside loops."""
    s = _scope.get()
    if s and s.event.is_set():
        raise Stopped(s.reason)


def sleep(seconds: float):
    """time.sleep that ends at once, with Stopped, when the video is stopped."""
    s = _scope.get()
    if s is None:
        time.sleep(seconds)
    elif s.event.wait(max(0.0, seconds)):
        raise Stopped(s.reason)


@contextlib.contextmanager
def in_scope(s):
    token = _scope.set(s)
    try:
        yield
    finally:
        _scope.reset(token)


def bind(fn):
    """Wrap fn so it runs as the current user and for the current video's Stop button, even on another thread (threads do not inherit this)."""
    u, sc = _uid.get(), _scope.get()

    def run(*a, **k):
        token, t2 = _uid.set(u), _scope.set(sc)
        try:
            return fn(*a, **k)
        finally:
            _scope.reset(t2)
            _uid.reset(token)

    return run


# A number per user that goes up whenever something they can see changes (a job, a creator, an account).
# The page sends back the number it last saw; if it is the same, the server answers "nothing new" without
# touching the disk or building anything. With many people online this is what keeps the page checks cheap.
_ver = collections.defaultdict(int)


def bump(u=None):
    u = u or _uid.get()
    if u:
        _ver[u] += 1


def version(u=None) -> int:
    return _ver[u or uid()]
