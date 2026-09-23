"""Synthetic MCP transport and scoped HTTP boundary checks; no model calls."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import Manager, Handler, ThreadingHTTPServer
import science_mcp
import workflows


class ScienceMCPTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / 'project'; self.project.mkdir()
        self.manager = Manager(self.root / 'data', opener=lambda _: None)
        self.launched = []
        self.manager.launch = lambda j: self.launched.append(j['id'])
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.manager.port = self.server.server_port
        self.server.manager = self.manager
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.job = self.manager.create({'request':'Synthetic arithmetic check', 'project':str(self.project), 'kind':'research'})
        self.jid = self.job['id']; self.manager.jobs[self.jid]['status'] = 'completed'
        self.sid = workflows.science(self.manager,self.jid,{'action':'prepare'})['handoff']['id']
        self.cfg = science_mcp.setup(self.manager)

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
        self.manager.store.db.close(); self.temp.cleanup()

    def post(self, path, body, token, origin=None):
        req = Request(self.manager.origin+path, data=json.dumps(body).encode(), headers={
            'Content-Type':'application/json', 'Origin':origin or self.manager.origin, 'Authorization':'Bearer '+token})
        with urlopen(req,timeout=10) as r: return json.load(r)

    def test_auth_is_scoped_and_survives_setup(self):
        token = self.cfg['env']['CLAUDEX_SCIENCE_TOKEN']
        self.assertEqual(token,science_mcp.setup(self.manager)['env']['CLAUDEX_SCIENCE_TOKEN'])
        self.assertNotEqual(token,self.manager.token)
        for path,body,key,origin in [('/api/science-mcp',{'action':'list'},'wrong',None),
                ('/api/science-mcp',{'action':'list'},token,'https://other.invalid'),
                ('/api/jobs',{},token,None),('/api/science-mcp/setup',{},token,None)]:
            with self.assertRaises(HTTPError) as e: self.post(path,body,key,origin)
            self.assertEqual(e.exception.code,403); e.exception.close()
        self.assertEqual(self.post('/api/science-mcp',{'action':'list'},token),{'requests':[]})

    async def test_real_stdio_transport_scoping_return_and_retry(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        env = {**os.environ, **self.cfg['env']}
        params = StdioServerParameters(command=sys.executable,args=self.cfg['args'],env=env)
        async with stdio_client(params) as (read,write):
            async with ClientSession(read,write) as session:
                await session.initialize()
                self.assertEqual({t.name for t in (await session.list_tools()).tools},{'list_requests','get_request','submit_result'})
                args={'job_id':self.jid,'handoff_id':self.sid}
                self.assertTrue((await session.call_tool('get_request',args)).is_error)
                workflows.science(self.manager,self.jid,{'action':'share','id':self.sid,'enabled':True,'auto_continue':True})
                result=await session.call_tool('get_request',args)
                self.assertFalse(result.is_error)
                self.assertIn('Synthetic arithmetic check',str(result))
                body='합계 12\n평균 4\n출처: 합성 입력. 실행 이력 미확인.'
                for _ in range(2):
                    result=await session.call_tool('submit_result',{**args,'text':body})
                    self.assertFalse(result.is_error)
                self.assertEqual(len(self.launched),2)
                item=self.manager.jobs[self.jid]['science_handoffs'][0]
                child=self.manager.jobs[item['child_id']]
                self.assertEqual((child['lead'],child['review'],child['allow_edit']),('claude','final',False))
                self.assertEqual(item['result_transport'],'mcp')
                self.assertTrue((await session.call_tool('submit_result',{**args,'text':'different'})).is_error)
                workflows.science(self.manager,self.jid,{'action':'share','id':self.sid,'enabled':False})
                self.assertTrue((await session.call_tool('get_request',args)).is_error)
                self.assertEqual(science_mcp.dispatch(self.manager,{'action':'list'}),{'requests':[]})

    def test_retry_recovers_child_after_interrupted_parent_save(self):
        workflows.science(self.manager,self.jid,{'action':'share','id':self.sid,'enabled':True,'auto_continue':True})
        class SimulatedCrash(BaseException): pass
        def crash(_): raise SimulatedCrash()
        self.manager.launch=crash
        values={'action':'submit','job_id':self.jid,'handoff_id':self.sid,'text':'Synthetic\nresult'}
        with self.assertRaises(SimulatedCrash): science_mcp.dispatch(self.manager,values)
        children=[j for j in self.manager.jobs.values() if j.get('parent_id')==self.jid]
        self.assertEqual(len(children),1)
        self.manager.store.db.close()
        self.manager=Manager(self.root/'data',opener=lambda _:None)
        self.server.manager=self.manager
        self.manager.launch=lambda _:self.fail('Retry must not launch another child')
        result=science_mcp.dispatch(self.manager,values)
        self.assertEqual(result['child_id'],children[0]['id'])
        self.assertEqual(len([j for j in self.manager.jobs.values() if j.get('parent_id')==self.jid]),1)

    async def test_science_runtime_mailbox_without_http(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        runtime = Path.home()/'.claude-science/conda/envs/claude-science-mcp'
        runtime = runtime/('python.exe' if os.name == 'nt' else 'bin/python')
        if not runtime.is_file():
            self.skipTest('Science bundled Python is not installed')
        root = self.manager.data/'science-mailbox'
        token = self.cfg['env']['CLAUDEX_SCIENCE_TOKEN']
        # A malformed sender must not kill the host worker or reach dispatch.
        invalid = root/('a'*32+'.request')
        science_mcp.write_message(invalid, {'token':'잘못된 키','expires':0,'values':{'action':'list'}})
        science_mcp.mailbox_poll(self.manager)
        self.assertIn('error',science_mcp.read_message(invalid.with_suffix('.response')))
        worker=threading.Thread(target=science_mcp.mailbox_worker,args=(self.manager,),daemon=True)
        worker.start()
        try:
            env={**os.environ,'CLAUDEX_SCIENCE_TOKEN':token,'CLAUDEX_SCIENCE_MAILBOX':str(root),
                 'CLAUDEX_URL':'http://127.0.0.1:1'}  # HTTP cannot serve this exchange.
            params=StdioServerParameters(command=str(runtime),args=self.cfg['args'],env=env)
            async with stdio_client(params) as (read,write):
                async with ClientSession(read,write) as session:
                    await session.initialize()
                    self.assertEqual({t.name for t in (await session.list_tools()).tools},
                                     {'list_requests','get_request','submit_result'})
                    args={'job_id':self.jid,'handoff_id':self.sid}
                    self.assertTrue((await session.call_tool('get_request',args)).is_error)
                    workflows.science(self.manager,self.jid,{'action':'share','id':self.sid,'enabled':True,'auto_continue':False})
                    self.assertIn('Synthetic arithmetic check',str(await session.call_tool('get_request',args)))
                    for _ in range(2):
                        result=await session.call_tool('submit_result',{**args,'text':'합계 12\n평균 4\n출처: 합성 입력'})
                        self.assertFalse(result.is_error)
                    self.assertEqual(len(self.launched),1)
                    self.assertTrue((await session.call_tool('submit_result',{**args,'text':'changed'})).is_error)
                    workflows.science(self.manager,self.jid,{'action':'share','id':self.sid,'enabled':False})
                    self.assertTrue((await session.call_tool('get_request',args)).is_error)
        finally:
            self.manager.closing=True
            worker.join(5)
        self.assertFalse(worker.is_alive())


if __name__ == '__main__':
    unittest.main()
