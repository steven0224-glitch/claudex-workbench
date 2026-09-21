"""Regression checks; subprocess reviewers here are explicitly offline stubs."""
from contextlib import redirect_stderr
import asyncio
from html.parser import HTMLParser
import io
import json
import os
from pathlib import Path
import subprocess
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

import test_app
from app import Handler, ThreadingHTTPServer, ROOT, project_domain, overlaps
from providers import redact, bounded, final_answer


class RegressionTests(unittest.TestCase):
    setUp = test_app.WorkbenchTests.setUp
    tearDown = test_app.WorkbenchTests.tearDown
    create = test_app.WorkbenchTests.create

    def test_publication_allows_only_named_app_files(self):
        private = ['.local/runs/job/artifacts/result.md', 'private-material/paper.pdf',
            'request.md', 'docs/private-session.md', 'docs/independent-reviews.json',
            'static/export.json', 'tests/local-result.txt', '.env']
        public = ['app.py', 'static/app.js', 'tests/test_regressions.py', 'AGENTS.md']
        result = subprocess.run(['git', '-C', str(ROOT), 'check-ignore', '--no-index', '--stdin', '-z'],
            input=('\0'.join(private + public) + '\0').encode(), capture_output=True, check=True)
        self.assertEqual(set(result.stdout.decode().split('\0')[:-1]), set(private))

    def test_explicit_form_options_exist(self):
        class Options(HTMLParser):
            def __init__(self):
                super().__init__(); self.current=None; self.values={}
            def handle_starttag(self, tag, attrs):
                attrs=dict(attrs)
                if tag=='select': self.current=attrs.get('id'); self.values[self.current]=[]
                if tag=='option': self.values[self.current].append(attrs.get('value'))
        parsed=Options(); parsed.feed((ROOT/'static/index.html').read_text(encoding='utf-8'))
        self.assertEqual(parsed.values['kind'], ['auto','code','research','document'])
        self.assertEqual(parsed.values['review-mode'], ['auto','final','full','none'])

    def test_latest_events_and_proof(self):
        j=self.create()
        for i in range(12): self.manager.store.event(j['id'], {'kind':'tool_result' if i%2==0 else 'message','text':str(i)})
        self.assertEqual([e['text'] for e in self.manager.store.events(job=j['id'],limit=2)], ['10','11'])
        self.assertEqual([e['text'] for e in self.manager.store.events(job=j['id'],limit=2,kinds=('tool_result',))], ['8','10'])

    def test_question_id_does_not_replace_stream_cursor(self):
        j = self.create()
        question = {'kind':'question','id':'synthetic-question','question_type':'input','message':'Choose a fixture'}
        self.manager.store.question(j['id'], question)
        self.manager.store.event(j['id'], question)
        event = self.manager.store.events(job=j['id'])[-1]
        self.assertIsInstance(event['id'], int)
        self.manager.store.event(j['id'], {'kind':'message','text':'after question'})
        self.assertEqual([e['text'] for e in self.manager.store.events(after=event['id'])], ['after question'])
        self.assertEqual(self.manager.store.questions(j['id'])[0]['id'], 'synthetic-question')

    def test_mixed_domain_lock(self):
        nested=self.project/'child'; nested.mkdir()
        subprocess.run(['git','init',str(nested)],check=True,capture_output=True)
        _, parent=project_domain(str(self.project)); _, child=project_domain(str(nested))
        self.assertNotEqual(parent,child)
        first=self.create(project=nested); second=self.create(project=self.project)
        self.manager.acquire(first)
        acquired=threading.Event()
        thread=threading.Thread(target=lambda:(self.manager.acquire(second),acquired.set()))
        thread.start()
        self.assertFalse(acquired.wait(.1))
        with self.manager.cv:
            self.manager.domains.pop(first['id']); self.manager.compute.discard(first['id']); self.manager.cv.notify_all()
        self.assertTrue(acquired.wait(2)); thread.join()

    def test_revise_fix_escalates_and_manifest_refreshes(self):
        j=self.create(kind='code',request='파일 내용 개선')
        stages=[]
        def stage(*_args,**_kwargs):
            stages.append(1)
            if len(stages)==2: (self.project/'config.json').write_text('{}')
            return 'OFFLINE STUB'
        self.manager.stage=stage
        self.manager.inspect=lambda *_args: {'verdict':'REVISE','summary':'Fix required','findings':[]}
        self.manager.run(j)
        self.assertEqual(j['status'],'blocked'); self.assertEqual(j['review'],'full')
        self.assertTrue(j['remediation_required']); self.assertEqual(j['final_review_count'],1)
        changed=json.loads((self.manager.data/'runs'/j['id']/'artifacts/changes.json').read_text())
        self.assertIn('config.json',changed['observed_interval_changes'])
        phases=[]
        self.manager.stage=lambda _j,phase,*a,**kw: phases.append(phase) or 'OFFLINE REMEDIATION PLAN'
        self.manager.inspect=lambda *_args: {'verdict':'APPROVED','summary':'Offline stub','findings':[]}
        self.manager.resume(j['id']); self.manager.run(j)
        self.assertEqual(j['status'],'completed'); self.assertIn('plan',phases); self.assertEqual(j['final_review_count'],2)

    def test_inspection_budget_persists(self):
        j=self.create(); j.update(final_review_count=2,work_done=True)
        self.manager.inspect=lambda *_args: self.fail('A third review must not start.')
        self.manager.run(j)
        self.assertEqual(j['status'],'blocked')

    def test_final_document_not_truncated(self):
        value='long report ' * 10000
        self.assertEqual(redact(value),value)
        self.assertIn('truncated',bounded(value))

    def test_final_result_excludes_progress(self):
        self.assertEqual(final_answer([('commentary','Working'),('final_answer','Done')]),'Done')
        self.assertEqual(final_answer([(None,'Legacy progress'),(None,'Legacy result')]),'Legacy result')
        with self.assertRaises(RuntimeError): final_answer([('commentary','Working')])

    def test_readonly_source_change_blocks_review_and_resume(self):
        source = self.project / 'source.md'
        source.write_text('original', encoding='utf-8')
        j = self.create()
        def work(*_args, **_kwargs):
            source.write_text('changed during run', encoding='utf-8')
            return 'OFFLINE REPORT'
        self.manager.stage = work
        self.manager.inspect = lambda *_args: self.fail('Changed read-only sources must stop before review.')
        self.manager.run(j)
        self.assertEqual(j['status'], 'blocked')
        changes = self.manager.data / 'runs' / j['id'] / 'artifacts/changes.json'
        self.assertEqual(json.loads(changes.read_text())['observed_interval_changes'], ['source.md'])
        self.assertEqual(source.read_text(), 'changed during run')
        # Resuming must not spend more provider calls on the changed source set.
        j['work_done'] = False
        self.manager.stage = lambda *_args, **_kwargs: self.fail('Resume must stop before calling the lead.')
        self.manager.resume(j['id'])
        self.manager.run(j)
        self.assertEqual(j['status'], 'blocked')

    def test_explicit_research_edit_still_reaches_review(self):
        j = self.create(allow_edit=True)
        def work(*_args, **_kwargs):
            (self.project / 'source.md').write_text('authorized change', encoding='utf-8')
            return 'OFFLINE REPORT'
        self.manager.stage = work
        self.manager.inspect = lambda *_args: {'verdict':'APPROVED','summary':'Offline stub','findings':[]}
        self.manager.run(j)
        self.assertEqual(j['status'], 'completed')

    def test_claude_api_errors_keep_reason_without_retry(self):
        from claude_agent_sdk import ResultMessage
        from providers import claude
        for status, reason, result in ((429, 'usage limit reached', None),
                (429, 'usage limit reached', 'request failed'), (500, 'service unavailable', None)):
            with self.subTest(status=status, result=result):
                message = ResultMessage(subtype='success', duration_ms=1, duration_api_ms=1,
                    is_error=True, num_turns=1, session_id='offline', result=result, errors=[reason], api_error_status=status)
                class Client:
                    calls = 0
                    async def __aenter__(self): return self
                    async def __aexit__(self, *_args): pass
                    async def query(self, _prompt): self.calls += 1
                    async def receive_response(self): yield message
                client = Client()
                cfg = {'kind':'research','readonly':True,'project':str(self.project),
                    'artifact_dir':str(self.root / 'artifacts'),'port':8769,'prompt':'offline only'}
                with patch('providers.cli_path', return_value='offline-claude.exe'), \
                     patch('providers.emit'), patch('claude_agent_sdk.ClaudeSDKClient', return_value=client):
                    with self.assertRaises(RuntimeError) as error:
                        asyncio.run(claude(cfg, None))
                self.assertIn(str(status), str(error.exception))
                self.assertIn(reason, str(error.exception))
                if result:
                    self.assertIn(result, str(error.exception))
                self.assertEqual(client.calls, 1)

    def test_two_clients_question_stream_reconnect_and_no_token_log(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler); server.daemon_threads=True
        self.manager.port=server.server_address[1]; server.manager=self.manager
        thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        logs=io.StringIO()
        def request(path,body=None):
            headers={'Authorization':'Bearer '+self.manager.token}
            data=None
            if body is not None:
                data=json.dumps(body).encode();headers.update({'Origin':self.manager.origin,'Content-Type':'application/json'})
            return urlopen(Request(self.manager.origin+path,data=data,headers=headers),timeout=3)
        try:
            with redirect_stderr(logs):
                j=self.create(); q={'id':'q1','question_type':'input','message':'Synthetic question'}
                self.manager.store.question(j['id'],q)
                # Separate requests represent two authorized tabs; GET intentionally has no Origin.
                with request('/api/jobs') as r: self.assertEqual(json.load(r)['questions'][0]['id'],'q1')
                with request('/api/jobs/'+j['id']+'/answer',{'question':'q1','answer':{'text':'synthetic answer'}}) as r:
                    self.assertTrue(json.load(r)['ok'])
                self.assertEqual(self.manager.store.get_answer('q1')['text'],'synthetic answer')
                self.manager.store.event(j['id'],{'kind':'message','text':'before reconnect'})
                with request('/api/events?after=0') as r: first=json.loads(r.readline())
                self.manager.store.event(j['id'],{'kind':'message','text':'after reconnect'})
                with request('/api/events?after='+str(first['id'])) as r: next_event=json.loads(r.readline())
                self.assertGreater(next_event['id'],first['id'])
            self.assertNotIn(self.manager.token,logs.getvalue())
        finally:
            self.manager.closing=True
            server.shutdown();server.server_close();thread.join()

    def test_review_worker_does_not_inherit_open_question_pipe(self):
        # The stub blocks if it inherits the host's still-open question stdin.
        runner=self.root/'offline_runner.py'
        runner.write_text('''import json,sys
from pathlib import Path
def validate_review(v): return v
if __name__ == '__main__':
    assert sys.stdin.read() == ''
    root=Path(sys.argv[sys.argv.index('--artifacts')+1])/'claudex-offline'
    root.mkdir(parents=True)
    (root/'result.json').write_text(json.dumps({'status':'completed','response':{'verdict':'APPROVED','summary':'OFFLINE STUB','findings':[],'coverage':['stub only'],'limitations':['not a live provider']}}))
''',encoding='utf-8')
        j=self.create(lead='codex'); results=[]; failures=[]
        def run():
            try: results.append(self.manager.stage(j,'final_review',provider='claude',lead='codex',packet=str(runner),review_dir=str(self.root/'review')))
            except Exception as exc: failures.append(str(exc))
        with patch.dict(os.environ,{'CLAUDEX_RUNNER':str(runner)}):
            thread=threading.Thread(target=run);thread.start();thread.join(15)
            if thread.is_alive(): self.manager.stop(j['id']);thread.join(12)
        self.assertFalse(thread.is_alive());self.assertFalse(failures)
        self.assertIn('OFFLINE STUB',results[0])
        self.assertNotIn(j['id'],self.manager.workers)

    def test_large_review_packet_stays_bounded_with_full_references(self):
        j=self.create(); folder=self.manager.data/'runs'/j['id'];(folder/'artifacts').mkdir(parents=True)
        before={'files':{f'document-{i}.md':{'sha256':'a'*64,'copy':'C:/fixture/'+'x'*100,'size':64000} for i in range(5000)},'limitations':[]}
        after={'files':{k:{**v,'sha256':'b'*64} for k,v in before['files'].items()},'limitations':[]}
        events=[{'kind':'tool_result','text':'가'*64000} for _ in range(100)]
        self.manager.stage=lambda *_a,**_kw: json.dumps({'verdict':'APPROVED','summary':'OFFLINE STUB','findings':[]})
        with patch.object(self.manager.store,'events',return_value=events):
            self.manager.inspect(j,'큰 계획 '*100000,before,after,'final')
        packet=folder/'final-packet.md'
        self.assertLess(packet.stat().st_size,200000)
        body=packet.read_text(encoding='utf-8')
        self.assertIn(str(folder/'final-manifest.json'),body)
        self.assertIn(str(folder/'final-proof.json'),body)
        self.assertEqual(len(json.loads((folder/'final-manifest.json').read_text(encoding='utf-8'))['current']['files']),5000)
        self.assertEqual(len(json.loads((folder/'final-proof.json').read_text(encoding='utf-8'))),100)

    def test_watchdog_uses_idle_time_and_distinct_reason(self):
        j=self.create();j['status']='running'
        self.manager.workers[j['id']]={'started':0,'last_output':7199,'seen_output':True}
        stops=[]
        self.manager.stop=lambda jid,reason:stops.append(reason)
        self.manager.check_timeouts(7200)
        self.assertEqual(stops,[])
        self.manager.check_timeouts(9000)
        self.assertIn('출력이 없어',stops[0])
        self.assertNotIn('사용자',stops[0])

    def test_dead_worker_expires_pending_question(self):
        j=self.create();proc=type('DeadWorker',(),{'poll':lambda _self:1})()
        with self.assertRaisesRegex(RuntimeError,'작업자가 종료'):
            self.manager.human(j,{'id':'dead','question_type':'input','message':'test'},proc)
        self.assertEqual(self.manager.store.questions(j['id']),[])

    def test_pairing_values_are_removed_from_events_and_questions(self):
        j=self.create();self.manager.reopen()
        raw=self.manager.token+' '+self.manager.nonce+' #pair=another-code'
        self.manager.store.event(j['id'],{'kind':'message','text':raw})
        self.manager.store.question(j['id'],{'id':'secret-test','question_type':'input','message':raw})
        stored=json.dumps([self.manager.store.events(job=j['id']),self.manager.store.questions(j['id'])])
        self.assertNotIn(self.manager.token,stored);self.assertNotIn(self.manager.nonce,stored);self.assertNotIn('#pair=',stored)

    def test_slow_stop_does_not_hold_scheduler_lock(self):
        j=self.create();j['status']='running';started=threading.Event();release=threading.Event()
        class SlowJob:
            def terminate(self): started.set();release.wait(3)
        self.manager.workers[j['id']]={'job':SlowJob()}
        thread=threading.Thread(target=lambda:self.manager.stop(j['id']));thread.start()
        try:
            self.assertTrue(started.wait(1))
            acquired=self.manager.cv.acquire(timeout=.2)
            if acquired:self.manager.cv.release()
            self.assertTrue(acquired)
        finally:
            release.set();thread.join()

    def test_remediation_does_not_replay_stale_fix(self):
        j=self.create(review='full');j.update(remediation_required=True,work_done=True,final_feedback='old issue')
        phases=[]
        self.manager.stage=lambda _j,phase,*_a,**_kw: phases.append(phase) or 'OFFLINE STUB'
        def inspect(*args):
            phases.append(args[-1]+'_review')
            return {'verdict':'APPROVED','summary':'OFFLINE STUB','findings':[]}
        self.manager.inspect=inspect
        self.manager.run(j)
        self.assertEqual(phases,['plan','plan_review','work','final_review'])
        self.assertEqual(j['status'],'completed')


if __name__=='__main__': unittest.main()
