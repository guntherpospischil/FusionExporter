"""Measuring what the platform actually does (PLAN.md M1).

The four numeric defaults in SPEC.md section 5.1 are reasoned guesses. Published
measurements put a document open and export at roughly five seconds, and report
memory climbing to 8-12 GB over a few hundred operations with each iteration slower
than the last. M1 exists partly to replace those figures with observations, so the
skeleton is instrumented from its first run rather than later.

M7 turns these measurements into the defaults themselves, so each sample now
carries enough to be analysed after the fact, across every run of a supervised
export (``python -m fusion_exporter.tune``):

- its **position in the Fusion process's lifetime**, not just in the run. Memory
  growth and slowdown accumulate per process, and an interactive user may run the
  exporter several times in one Fusion session. A counter at module level survives
  between runs because the add-in's modules stay loaded for the life of Fusion; a
  random lifetime token tells processes apart where a process id could be reused.
- **what the environment was doing** (SPEC.md section 14.6): whether Fusion was
  minimised, signed in, offline, or in a remote session. Recorded, never acted on:
  nothing yet says these readings are trustworthy enough to stop a run on.
"""

import ctypes
import os
import time
import uuid
from collections import namedtuple
from datetime import datetime

Sample = namedtuple(
    'Sample',
    'index name seconds memory_bytes item_id outcome lifetime lifetime_index at '
    'environment',
    defaults=(None, None, None, None, None, None))

#: Unique to this Python process, which in Fusion is the Fusion process.
LIFETIME = uuid.uuid4().hex[:12]

#: Designs opened by this process so far, across runs.
_opened_in_lifetime = 0


def new_lifetime():
    """What starting Fusion afresh does to the counters. Real Fusion never needs
    it -- a new process gets new module state -- but the fake Fusion in the tests
    launches every "process" inside one Python process."""
    global LIFETIME, _opened_in_lifetime
    LIFETIME = uuid.uuid4().hex[:12]
    _opened_in_lifetime = 0


def _next_lifetime_index():
    global _opened_in_lifetime
    _opened_in_lifetime += 1
    return _opened_in_lifetime


def sample_to_dict(sample):
    """A sample as the Run Report's JSON carries it."""
    return {
        'index': sample.index,
        'item_id': sample.item_id,
        'name': sample.name,
        'outcome': sample.outcome,
        'seconds': round(sample.seconds, 3),
        'memory_bytes': sample.memory_bytes,
        'lifetime': sample.lifetime,
        'lifetime_index': sample.lifetime_index,
        'at': sample.at,
        'environment': dict(sample.environment or {}),
    }


def process_memory_bytes():
    """Private bytes committed by this process, or None where unavailable.

    Private bytes specifically, via the EX form of the PSAPI structure, because
    the published figures this is meant to be compared against (8-12 GB over a few
    hundred operations, SPEC.md section 3.5) are private bytes. Working set is a
    different and smaller measure and would understate the problem.

    Windows only. Fusion's bundled Python has no psutil, and adding a dependency
    to measure memory would be a poor trade.
    """
    try:
        class Counters(ctypes.Structure):
            """PROCESS_MEMORY_COUNTERS_EX -- the EX form adds PrivateUsage."""

            _fields_ = [
                ('cb', ctypes.c_ulong),
                ('PageFaultCount', ctypes.c_ulong),
                ('PeakWorkingSetSize', ctypes.c_size_t),
                ('WorkingSetSize', ctypes.c_size_t),
                ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                ('PagefileUsage', ctypes.c_size_t),
                ('PeakPagefileUsage', ctypes.c_size_t),
                ('PrivateUsage', ctypes.c_size_t),
            ]

        # The signature must be declared. Without it ctypes passes the process
        # handle as a 32-bit int, the call fails, and the only symptom is a zero
        # return -- which a guard then reports as "memory unavailable".
        get_memory_info = ctypes.windll.psapi.GetProcessMemoryInfo
        get_memory_info.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
        get_memory_info.restype = ctypes.c_int

        get_current_process = ctypes.windll.kernel32.GetCurrentProcess
        get_current_process.restype = ctypes.c_void_p

        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        if not get_memory_info(
                get_current_process(), ctypes.byref(counters), counters.cb):
            return None
        return int(counters.PrivateUsage)
    except Exception:
        return None


def physical_memory_bytes():
    """Installed physical memory, or None where unavailable.

    What a chunk's memory growth is measured against: the same growth is harmless
    on a 64 GB machine and fatal on a 16 GB one.
    """
    try:
        class Status(ctypes.Structure):
            _fields_ = [
                ('dwLength', ctypes.c_ulong),
                ('dwMemoryLoad', ctypes.c_ulong),
                ('ullTotalPhys', ctypes.c_ulonglong),
                ('ullAvailPhys', ctypes.c_ulonglong),
                ('ullTotalPageFile', ctypes.c_ulonglong),
                ('ullAvailPageFile', ctypes.c_ulonglong),
                ('ullTotalVirtual', ctypes.c_ulonglong),
                ('ullAvailVirtual', ctypes.c_ulonglong),
                ('ullAvailExtendedVirtual', ctypes.c_ulonglong),
            ]

        status = Status()
        status.dwLength = ctypes.sizeof(Status)
        global_memory_status = ctypes.windll.kernel32.GlobalMemoryStatusEx
        global_memory_status.argtypes = [ctypes.POINTER(Status)]
        global_memory_status.restype = ctypes.c_int
        if not global_memory_status(ctypes.byref(status)):
            return None
        return int(status.ullTotalPhys)
    except Exception:
        return None


def _windows_of_this_process_minimised():
    """True if this process's visible top-level window is minimised, False if
    not, None if that cannot be told -- no window, or not Windows."""
    try:
        user32 = ctypes.windll.user32
        pid = os.getpid()
        found = []

        callback_type = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

        def visit(hwnd, _param):
            owner = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if (owner.value == pid and user32.IsWindowVisible(hwnd)
                    and not user32.GetWindow(hwnd, 4)):  # 4: GW_OWNER
                found.append(bool(user32.IsIconic(hwnd)))
            return 1

        user32.GetWindowThreadProcessId.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
        user32.IsIconic.argtypes = [ctypes.c_void_p]
        user32.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.GetWindow.restype = ctypes.c_void_p
        user32.EnumWindows(callback_type(visit), None)
        if not found:
            return None
        return all(found)
    except Exception:
        return None


def _remote_session():
    try:
        return bool(ctypes.windll.user32.GetSystemMetrics(0x1000))  # SM_REMOTESESSION
    except Exception:
        return None


def _read(read):
    try:
        return read()
    except Exception:
        return None


def observe(app):
    """What the environment was doing as a Design finished (SPEC.md 14.6).

    Every reading is None when it cannot be taken, never a guess: an absent
    ``currentUser`` attribute is not evidence of being signed out.
    """
    def signed_in():
        if not hasattr(app, 'currentUser'):
            return None
        return bool(app.currentUser)

    def offline():
        value = getattr(app, 'isOffLine', None)
        return None if value is None else bool(value)

    return {
        'minimised': _windows_of_this_process_minimised(),
        'signed_in': _read(signed_in),
        'offline': _read(offline),
        'remote_session': _remote_session(),
    }


class Instrumentation:
    """Times each Design and watches for the degradation the docs predict.

    Downloads of Untranslated Uploads are timed separately: they open no document,
    so they say nothing about Fusion's degradation, but a long one is as silent as
    a long export, and the stall timeout has to allow for both.
    """

    def __init__(self):
        self.samples = []
        self.downloads = []
        self._started_at = None
        self._current = None
        self._item_id = None

    def start(self, name, item_id=None):
        self._current = name
        self._item_id = item_id
        self._started_at = time.time()

    def finish(self, outcome=None, observe=None, opened_document=True):
        """Close the current sample. ``observe()``, if given, is read after the
        clock stops, so the time it takes is not charged to the Design."""
        if self._started_at is None:
            return None
        seconds = time.time() - self._started_at
        environment = None
        if observe is not None:
            try:
                environment = observe()
            except Exception:
                environment = None
        target = self.samples if opened_document else self.downloads
        sample = Sample(
            index=len(target) + 1,
            name=self._current,
            seconds=seconds,
            memory_bytes=process_memory_bytes() if opened_document else None,
            item_id=self._item_id,
            outcome=outcome,
            lifetime=LIFETIME,
            lifetime_index=_next_lifetime_index() if opened_document else None,
            at=datetime.now().replace(microsecond=0).isoformat(),
            environment=environment,
        )
        target.append(sample)
        self._started_at = None
        return sample

    # -- what M1 is for ---------------------------------------------------

    @property
    def seconds_per_design(self):
        if not self.samples:
            return None
        return sum(s.seconds for s in self.samples) / len(self.samples)

    def degradation_ratio(self, window=5):
        """Mean time of the last ``window`` Designs over that of the first.

        Greater than one means later Designs are slower, which is the superlinear
        slowdown reported in SPEC.md section 3.5 and the thing chunk_size exists to
        contain. None until there are enough samples to say anything.
        """
        if len(self.samples) < window * 2:
            return None
        first = sum(s.seconds for s in self.samples[:window]) / window
        last = sum(s.seconds for s in self.samples[-window:]) / window
        return (last / first) if first else None

    def summary(self):
        memories = [s.memory_bytes for s in self.samples if s.memory_bytes]
        return {
            'designs': len(self.samples),
            'total_seconds': sum(s.seconds for s in self.samples),
            'seconds_per_design': self.seconds_per_design,
            'slowest_seconds': max((s.seconds for s in self.samples), default=None),
            'degradation_ratio': self.degradation_ratio(),
            'peak_memory_bytes': max(memories) if memories else None,
            'memory_growth_bytes': (
                (memories[-1] - memories[0]) if len(memories) > 1 else None),
            'physical_memory_bytes': physical_memory_bytes(),
            'downloads': len(self.downloads),
            'slowest_download_seconds': max(
                (s.seconds for s in self.downloads), default=None),
            'lifetime': LIFETIME,
        }
