"""macOS process containment; stdlib process groups and parent-death monitoring."""
import os
import signal
import subprocess
import sys
import time
import threading

WORKER_SPAWN = {'start_new_session': True}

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


class Job:
    """Descendants that setsid still keep their parent link, so the walk finds them.

    ponytail: macOS has no automatic process-tree cleanup on parent exit. A process whose parent already exited is
    reparented to launchd and is only found through its process group. Workers call
    exit_with_parent() to cover backend crashes; upgrade path is a launchd supervisor.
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
    """Mac worker guard: if the backend dies, kill this worker's tree and exit."""
    parent = os.getppid()
    def watch():
        while os.getppid() == parent:
            time.sleep(interval)
        try:
            job = Job(); job.assign(os.getpid()); job.terminate(timeout=5)
        finally:
            try:
                sys.stdout.flush()  # The backend pipe is usually gone; never let that skip the exit.
            finally:
                os._exit(1)
    threading.Thread(target=watch, daemon=True).start()
