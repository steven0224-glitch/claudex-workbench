"""Offline process-start failure checks; no live provider is launched."""
import io
import unittest
from unittest.mock import Mock, patch

import test_app


class ProcessFailureTests(unittest.TestCase):
    setUp = test_app.WorkbenchTests.setUp
    tearDown = test_app.WorkbenchTests.tearDown
    create = test_app.WorkbenchTests.create

    def test_spawn_failure_closes_job_and_log(self):
        job = self.create()
        containment = Mock()
        logs = []

        def fail_spawn(*_args, **kwargs):
            logs.append(kwargs['stderr'])
            raise OSError('synthetic launch failure')

        with patch('app.git', return_value=None), patch('app.Job', return_value=containment), \
                patch('app.subprocess.Popen', side_effect=fail_spawn):
            self.manager.run(job)
        self.assertEqual(job['status'], 'failed')
        self.assertIn('synthetic launch failure', job['error'])
        containment.close.assert_called_once()
        containment.assign.assert_not_called()
        self.assertTrue(logs[0].closed)
        self.assertNotIn(job['id'], self.manager.workers)
        self.assertNotIn(job['id'], self.manager.domains)

    def test_assignment_failure_kills_unassigned_child(self):
        job = self.create()
        containment = Mock()
        containment.assign.side_effect = OSError('synthetic assignment failure')
        proc = Mock(pid=123, stdin=io.StringIO(), stdout=io.StringIO())
        proc.poll.return_value = None
        logs = []

        def spawn(*_args, **kwargs):
            logs.append(kwargs['stderr'])
            return proc

        with patch('app.git', return_value=None), patch('app.Job', return_value=containment), \
                patch('app.subprocess.Popen', side_effect=spawn):
            self.manager.run(job)
        self.assertEqual(job['status'], 'failed')
        self.assertIn('synthetic assignment failure', job['error'])
        proc.kill.assert_called_once()
        proc.wait.assert_called_once_with(timeout=10)
        containment.terminate.assert_not_called()
        containment.close.assert_called_once()
        self.assertTrue(logs[0].closed and proc.stdin.closed and proc.stdout.closed)
        self.assertNotIn(job['id'], self.manager.workers)
        self.assertNotIn(job['id'], self.manager.domains)

    def test_broken_config_pipe_releases_confirmed_cleanup(self):
        job = self.create()
        containment = Mock()
        stdin = Mock()
        stdin.flush.side_effect = BrokenPipeError('synthetic config flush failure')
        stdin.close.side_effect = BrokenPipeError('synthetic secondary close failure')
        proc = Mock(pid=123, stdin=stdin, stdout=io.StringIO())
        proc.poll.return_value = 1
        logs = []

        def spawn(*_args, **kwargs):
            logs.append(kwargs['stderr'])
            return proc

        with patch('app.git', return_value=None), patch('app.Job', return_value=containment), \
                patch('app.subprocess.Popen', side_effect=spawn):
            self.manager.run(job)
        self.assertEqual(job['status'], 'failed')
        self.assertEqual(job['error'], 'synthetic config flush failure')
        stdin.close.assert_called_once()
        proc.wait.assert_called_once_with(timeout=10)
        containment.terminate.assert_called_once()
        containment.close.assert_called_once()
        self.assertTrue(logs[0].closed and proc.stdout.closed)
        self.assertNotIn(job['id'], self.manager.workers)
        self.assertNotIn(job['id'], self.manager.domains)

    def test_retained_blocked_worker_does_not_repeat_timeout_diagnostics(self):
        job = self.create()
        job['status'] = 'blocked'
        self.manager.domains[job['id']] = job['domain']
        self.manager.workers[job['id']] = {'last_output': 0, 'seen_output': True}
        before = self.manager.store.events(job=job['id'])
        with patch.object(self.manager, 'stop') as stop:
            self.manager.check_timeouts(2000)
            self.manager.check_timeouts(2001)
        stop.assert_not_called()
        self.assertEqual(self.manager.store.events(job=job['id']), before)
        self.assertIn(job['id'], self.manager.workers)
        self.assertIn(job['id'], self.manager.domains)

    def test_unconfirmed_child_cleanup_keeps_project_locked(self):
        job = self.create()
        containment = Mock()
        containment.assign.side_effect = OSError('synthetic assignment failure')
        proc = Mock(pid=123, stdin=io.StringIO(), stdout=io.StringIO())
        proc.poll.return_value = None
        proc.kill.side_effect = OSError('synthetic cleanup failure')
        with patch('app.git', return_value=None), patch('app.Job', return_value=containment), \
                patch('app.subprocess.Popen', return_value=proc):
            self.manager.run(job)
        self.assertEqual(job['status'], 'blocked')
        self.assertIn(job['id'], self.manager.workers)
        self.assertIn(job['id'], self.manager.domains)
        containment.close.assert_not_called()


if __name__ == '__main__':
    unittest.main()
