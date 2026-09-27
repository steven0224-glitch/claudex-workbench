"""POSIX process containment checks; synthetic sleep processes only."""
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from processes import Job, WORKER_SPAWN, exit_with_parent


def alive(pid):
    try:
        stat = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, text=True).stdout.strip()
    except OSError:
        return False
    return bool(stat) and not stat.startswith('Z')


def wait_dead(pid, seconds=5):
    deadline = time.monotonic() + seconds
    while alive(pid) and time.monotonic() < deadline:
        time.sleep(.02)
    return not alive(pid)


@unittest.skipIf(os.name == 'nt', 'POSIX-only containment')
class PosixContainmentTests(unittest.TestCase):
    def test_stop_kills_worker_and_detached_grandchild(self):
        worker = subprocess.Popen([sys.executable, __file__, '--worker'], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, text=True, **WORKER_SPAWN)
        job = Job()
        try:
            job.assign(worker.pid)
            worker.stdin.write('start\n'); worker.stdin.flush()
            grandchild = int(worker.stdout.readline())
            self.assertTrue(alive(grandchild))
            job.terminate()
            self.assertEqual(job.active(), 0)
            self.assertTrue(wait_dead(grandchild))
        finally:
            job.close(); worker.kill(); worker.wait(timeout=5)
            worker.stdin.close(); worker.stdout.close()

    def test_backend_crash_kills_worker_tree(self):
        backend = subprocess.Popen([sys.executable, __file__, '--crash'], stdout=subprocess.PIPE, text=True)
        worker, grandchild = map(int, backend.stdout.readline().split())
        backend.wait(timeout=10)
        backend.stdout.close()
        self.assertTrue(wait_dead(worker, 10))
        self.assertTrue(wait_dead(grandchild, 10))


if __name__ == '__main__':
    if '--worker' in sys.argv:
        exit_with_parent(0.05)
        assert sys.stdin.readline().strip() == 'start'
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'], start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(child.pid, flush=True)
        time.sleep(300)
    elif '--crash' in sys.argv:
        worker = subprocess.Popen([sys.executable, __file__, '--worker'], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, text=True, **WORKER_SPAWN)
        worker.stdin.write('start\n'); worker.stdin.flush()
        print(worker.pid, worker.stdout.readline().strip(), flush=True)
        os._exit(17)
    else:
        unittest.main()
