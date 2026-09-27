"""Process containment for the local workbench; stdlib only.

Windows uses nested Job Objects. macOS/Linux use a freeze-then-kill process-tree walk.
"""
import ctypes
from ctypes import wintypes as w
import os
import signal
import subprocess
import sys
import time
import threading

# Hide console windows on Windows; POSIX Popen rejects any non-zero creationflags.
NO_WINDOW = 0x08000000 if os.name == 'nt' else 0
# Worker spawn: POSIX workers lead their own session so the tree walk has a stable root.
WORKER_SPAWN = {'creationflags': NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}


class Limits(ctypes.Structure):
    _fields_ = [('process_time', ctypes.c_int64), ('job_time', ctypes.c_int64),
        ('flags', w.DWORD), ('min_set', ctypes.c_size_t), ('max_set', ctypes.c_size_t),
        ('process_limit', w.DWORD), ('affinity', ctypes.c_size_t), ('priority', w.DWORD), ('scheduling', w.DWORD)]


class IO(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint64) for n in ('read_ops', 'write_ops', 'other_ops', 'read_bytes', 'write_bytes', 'other_bytes')]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [('basic', Limits), ('io', IO), ('process_memory', ctypes.c_size_t),
        ('job_memory', ctypes.c_size_t), ('peak_process', ctypes.c_size_t), ('peak_job', ctypes.c_size_t)]


class Accounting(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int64) for n in ('user', 'kernel', 'period_user', 'period_kernel')] + [
        (n, w.DWORD) for n in ('faults', 'total', 'active', 'terminated')]


class Job:
    def __init__(self):
        self.lock = threading.RLock()
        if os.name != 'nt':
            raise RuntimeError('This release requires Windows process containment.')
        self.api = ctypes.WinDLL('kernel32', use_last_error=True)
        for name, restype, args in [
            ('CreateJobObjectW', w.HANDLE, [ctypes.c_void_p, w.LPCWSTR]),
            ('SetInformationJobObject', w.BOOL, [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]),
            ('QueryInformationJobObject', w.BOOL, [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.c_void_p]),
            ('AssignProcessToJobObject', w.BOOL, [w.HANDLE, w.HANDLE]),
            ('TerminateJobObject', w.BOOL, [w.HANDLE, w.UINT]),
            ('OpenProcess', w.HANDLE, [w.DWORD, w.BOOL, w.DWORD]),
            ('CloseHandle', w.BOOL, [w.HANDLE]),
        ]:
            fn = getattr(self.api, name)
            fn.restype, fn.argtypes = restype, args
        self.handle = self.api.CreateJobObjectW(None, None)
        self.check(self.handle)
        info = ExtendedLimits()
        info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        try:
            self.check(self.api.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)))
        except BaseException:
            self.close()
            raise

    @staticmethod
    def check(value):
        if not value:
            raise ctypes.WinError(ctypes.get_last_error())

    def assign(self, pid):
        process = self.api.OpenProcess(0x0100 | 0x0001 | 0x0400, False, pid)
        self.check(process)
        try:
            self.check(self.api.AssignProcessToJobObject(self.handle, process))
        finally:
            self.api.CloseHandle(process)

    def active(self):
        info = Accounting()
        self.check(self.api.QueryInformationJobObject(self.handle, 1, ctypes.byref(info), ctypes.sizeof(info), None))
        return info.active

    def terminate(self, timeout=10):
        with self.lock:
            if not self.handle:
                return
            self.check(self.api.TerminateJobObject(self.handle, 1))
            deadline = time.monotonic() + timeout
            while self.active():
                if time.monotonic() >= deadline:
                    raise TimeoutError('Process containment did not empty; keep the project lock held.')
                time.sleep(0.02)

    def close(self):
        with self.lock:
            if self.handle:
                self.api.CloseHandle(self.handle)
                self.handle = None


def _process_table():
    with subprocess.Popen(['ps', '-A', '-o', 'pid=,ppid=,pgid=,stat='], stdout=subprocess.PIPE, text=True) as ps:
        out, _ = ps.communicate(timeout=10)
    if ps.returncode:
        raise OSError(f'ps exited {ps.returncode}')
    rows = []
    for line in out.splitlines():
        parts = line.split(None, 3)
        # Exclude the ps probe itself: it is a fresh child on every call and would never let the walk settle.
        if len(parts) == 4 and int(parts[0]) != ps.pid:
            rows.append((int(parts[0]), int(parts[1]), int(parts[2]), parts[3]))
    return rows


def _tree(roots):
    """Live members: the roots, their descendants by parent link, and their process groups."""
    rows, found, changed = _process_table(), set(), True
    while changed:
        changed = False
        for pid, ppid, pgid, stat in rows:
            if pid not in found and (pid in roots or ppid in found or pgid in roots):
                found.add(pid)
                changed = True
    zombies = {pid for pid, _, _, stat in rows if stat.startswith('Z')}
    return found - zombies - {os.getpid()}


def _signal_all(pids, sig):
    for pid in pids:
        try:
            os.kill(pid, sig)
        except (ProcessLookupError, PermissionError):
            pass


class PosixJob:
    """Same interface as Job. Descendants that setsid still keep their parent link, so the walk finds them.

    ponytail: no kernel KILL_ON_JOB_CLOSE equivalent. A process whose parent already exited is
    reparented to launchd and is only found through its process group. Workers call
    exit_with_parent() to cover backend crashes; upgrade path is a launchd/cgroup supervisor.
    """
    def __init__(self):
        self.lock = threading.RLock()
        self.roots = set()
        self.handle = True

    def assign(self, pid):
        self.roots.add(pid)

    def active(self):
        return len(_tree(self.roots))

    def terminate(self, timeout=10):
        with self.lock:
            if not self.handle:
                return
            deadline = time.monotonic() + timeout
            while True:
                # Freeze first: stopped processes cannot fork and their children are not reparented.
                frozen = set()
                while True:
                    members = _tree(self.roots)
                    if members <= frozen:
                        break
                    _signal_all(members - frozen, signal.SIGSTOP)
                    frozen |= members
                _signal_all(frozen, signal.SIGKILL)
                if not _tree(self.roots):
                    return
                if time.monotonic() >= deadline:
                    raise TimeoutError('Process containment did not empty; keep the project lock held.')
                time.sleep(0.02)

    def close(self):
        with self.lock:
            self.handle = None


def exit_with_parent(interval=0.5):
    """POSIX worker guard: if the backend dies, kill this worker's tree and exit."""
    if os.name == 'nt':
        return
    parent = os.getppid()
    def watch():
        while os.getppid() == parent:
            time.sleep(interval)
        try:
            job = PosixJob(); job.assign(os.getpid()); job.terminate(timeout=5)
        finally:
            try:
                sys.stdout.flush()  # The backend pipe is usually gone; never let that skip the exit.
            finally:
                os._exit(1)
    threading.Thread(target=watch, daemon=True).start()


if os.name != 'nt':
    Job = PosixJob
