"""A fake clock for tests: the day (or the moment) the code under test sees, with time still running from
there. testenv/sitecustomize.py uses it for RDL_TEST_TODAY; the screen tests (test_screens.py) use it to set
their own clock to the moment their frozen site was taken, the same moment the pages in Chrome see.
"""


def shift(seconds):
    """From now on time.time(), time.localtime/gmtime/strftime and datetime's today()/now()/utcnow() read
    `seconds` later than the real clock (earlier if negative)."""
    import datetime as dt
    import time
    real_time, real_localtime, real_gmtime, real_strftime = time.time, time.localtime, time.gmtime, time.strftime

    def now():
        return real_time() + seconds

    time.time = now
    time.localtime = lambda secs=None: real_localtime(now() if secs is None else secs)
    time.gmtime = lambda secs=None: real_gmtime(now() if secs is None else secs)
    time.strftime = lambda fmt, t=None: real_strftime(fmt, time.localtime() if t is None else t)

    class Date(dt.date):
        @classmethod
        def today(cls):
            return cls.fromtimestamp(now())

    class DateTime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(now(), tz)

        @classmethod
        def today(cls):
            return cls.fromtimestamp(now())

        @classmethod
        def utcnow(cls):
            return cls.utcfromtimestamp(now())

    dt.date, dt.datetime = Date, DateTime


def fake_today(day):
    """The clock reads day (YYYY-MM-DD) at the real time of day."""
    import datetime as dt
    import time
    shift((dt.date.fromisoformat(day) - dt.date.fromtimestamp(time.time())).days * 86400)


def fake_now(epoch):
    """The clock reads epoch (seconds) now, and runs on from there."""
    import time
    shift(epoch - time.time())
