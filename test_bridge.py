"""Offline guardrail tests. No requests are made to Gemini."""
import unittest,json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import local_tools as tools
from desktop import reserve
import dispatch, bridge, asyncio
import desktop, startup, accounts, quota, hub
from types import SimpleNamespace
from quiet import Unavailable

class Tests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.object(dispatch,"DB",Path(temp.name)/"unit.db"))
        self.enterContext(patch.object(accounts,"CONFIG",Path(temp.name)/"accounts.json"))
        accounts.save(2)
        self.enterContext(patch.object(desktop,'ROOT',dispatch.DB.parent))
        self.enterContext(patch.object(hub,"DB",dispatch.DB.with_name("mock-hub.db")))

    def test_cold_start_both_profiles(self):
        ids={}
        started=[]
        def launch(exe,profile,existing):
            slot=2 if profile else 1
            self.assertEqual(existing,[])
            started.append(slot)
            ids[slot+100]=slot
        def windows(mapping,slot):
            return [SimpleNamespace(ProcessId=pid) for pid,s in mapping.items() if s==slot]
        with patch.object(desktop,"processes",return_value=ids),patch.object(desktop,"windows",windows), \
             patch.object(desktop,"foreground",return_value=False),patch.object(startup,"launch",launch), \
             patch.object(startup,"executable",return_value="Gemini.exe"):
            self.assertIn("未打开",desktop.status()["1"])
            self.assertFalse(started)
            for slot in (1,2,1,2):
                self.assertEqual(desktop.connect(slot).ProcessId,100+slot)
            self.assertEqual(started,[1,2])

    def test_no_takeover(self):
        with patch.object(desktop,"processes",return_value={1:1}), \
             patch.object(desktop,"windows",return_value=[SimpleNamespace(ProcessId=1)]), \
             patch.object(desktop,"foreground",return_value=True),patch.object(startup,"launch") as launch:
            with self.assertRaises(Unavailable):
                desktop.connect(1)
            launch.assert_not_called()
        with self.assertRaisesRegex(Unavailable,"登录"):
            desktop.chat_ready(SimpleNamespace(login=True,edit=None))

    def test_version_and_missing_profile(self):
        with TemporaryDirectory() as tmp:
            for v in ("1.9.8","1.12.0","broken"):
                folder=Path(tmp)/("app-"+v)
                folder.mkdir()
                (folder/"Gemini.exe").touch()
            exe=startup.executable(Path(tmp))
            self.assertEqual(exe.parent.name,"app-1.12.0")
            with self.assertRaises(Unavailable):
                startup.launch(exe,Path(tmp)/"missing",[])
    def test_dispatch(self):
        with TemporaryDirectory() as tmp, patch.object(dispatch,"DB",Path(tmp)/"test.db"):
            with reserve(91):
                with dispatch.acquire([91,92],reserve) as chosen:
                    self.assertEqual(chosen,92)
                    with self.assertRaises(TimeoutError):
                        with dispatch.acquire([91],reserve,0):
                            self.fail("should time out")
            self.assertEqual(dispatch.report()["waiting"],0)
            dispatch.record(1)
            dispatch.record(1,done=True)
            self.assertEqual(dispatch.report()["today"]["1"],{"sends":1,"completed":1})

    def test_batch(self):
        active=peak=0
        async def mock_task(prompt,*args,**kwargs):
            nonlocal active,peak
            active+=1
            peak=max(active,peak)
            await asyncio.sleep(.03 if prompt=="a" else .001)
            active-=1
            return prompt
        with patch.object(bridge,"gemini_ask",mock_task),patch.object(accounts,"enabled",return_value=[1,2]):
            self.assertEqual(asyncio.run(bridge.gemini_batch(["a","b","c"]))["results"],["a","b","c"])
            self.assertEqual(peak,2)
            self.assertIn("error",asyncio.run(bridge.gemini_batch([""]*33)))
    def test_files(self):
        with TemporaryDirectory() as tmp, patch.object(tools,"INBOX",Path(tmp)),patch.object(tools,"OUTBOX",Path(tmp)/"out"):
            (Path(tmp)/"x.txt").write_text("a\nb",encoding="utf8")
            for bad in ["../x.txt",r"C:\x.txt","x.exe","x.txt:stream","x.txt/../x.txt"]:
                with self.assertRaises(ValueError):
                    tools.LocalTools([bad],False)
            task=tools.LocalTools(["x.txt"],True)
            for req in [{"tool":"read","file":"y.txt"},{"tool":"shell","command":"echo test"}]:
                with self.assertRaises(PermissionError):
                    task.handle(json.dumps(req))
            self.assertIn('2: b',task.handle('{"tool":"search","file":"x.txt","keyword":"b"}'))
            task.handle('{"tool":"save","text":"note","path":"x.txt"}')
            self.assertEqual(Path(task.actions[-1]["path"]).parent,tools.OUTBOX)
            self.assertEqual((Path(tmp)/"x.txt").read_text(),"a\nb")
            with self.assertRaises(PermissionError):
                task.handle('{"tool":"save","text":"again"}')
            self.assertIsNone(tools.LocalTools([],False).handle('{"tool":"read","file":"x.txt"}'))
    def test_lock(self):
        with reserve(99):
            with self.assertRaises(BlockingIOError):
                with reserve(99):
                    self.fail("incorrect lock")
        with reserve(99):
            pass


    def test_modes(self):
        import modes
        self.assertEqual(modes.option("已选中 更深入的分析 4 Neon",False),"neon")
        self.assertEqual(modes.option("Everyday help 4 Hydrogen",False),"hydrogen")
        self.assertEqual(modes.option("高 超级详尽",True),"high")
        row={"id":"neon","label":"4 Neon","ui_enabled":True}
        self.assertIs(modes.choose([row],"NEON"),row)
        for rows in ([],[row,row],[dict(row,ui_enabled=False)]):
            with self.assertRaises(ValueError): modes.choose(rows,"neon")

    def test_dedup(self):
        import concurrent.futures
        with TemporaryDirectory() as tmp, patch.object(dispatch,"DB",Path(tmp)/"a.db"):
            with concurrent.futures.ThreadPoolExecutor(6) as pool:
                self.assertEqual(sum(pool.map(dispatch.claim,["abc"]*12)),1)
            self.assertTrue(dispatch.claim("def"))
            self.assertFalse(dispatch.claim("abc"))

    def test_single_profile(self):
        async def task(prompt,*a,**kw):
            await asyncio.sleep(.005)
            return {"answer":prompt}
        async def exercise():
            self.assertIn("error",await bridge.gemini_pair("a","b"))
            r=await bridge.gemini_submit(["a","b"],request_id="single")
            self.assertIn("error",await bridge.gemini_submit(["a","b"],request_id="single"))
            data=await bridge.gemini_result(r["job_id"],3)
            self.assertEqual(data["results"],[{"answer":"a"},{"answer":"b"}])
        with TemporaryDirectory() as tmp, patch.object(dispatch,"DB",Path(tmp)/"a.db"),patch.object(accounts,"enabled",return_value=[1]),patch.object(bridge,"gemini_ask",task):
            asyncio.run(exercise())

    def test_no_resend_on_timeout(self):
        from contextlib import nullcontext
        with TemporaryDirectory() as tmp,patch.object(dispatch,"DB",Path(tmp)/"t.db"),patch.object(accounts,"enabled",return_value=[1,2]),patch.object(desktop,"processes",return_value={1:1,2:2}),patch.object(desktop,"connect"),patch.object(desktop,"View",return_value=SimpleNamespace(login=False)),patch.object(desktop,"background",return_value=nullcontext()),patch.object(desktop,"wait"),patch.object(desktop,"quota_gate"),patch.object(desktop,"fresh"),patch.object(desktop,"turn",side_effect=TimeoutError("uncertain")) as turn:
            (Path(tmp)/"Local State").touch()
            with self.assertRaises(TimeoutError): desktop.run(dict(prompt="x",slot=0,timeout=10))
            turn.assert_called_once()
            self.assertEqual(dispatch.report()["waiting"],0)

    def test_n_profiles(self):
        with TemporaryDirectory() as tmp,patch.object(accounts,"CONFIG",Path(tmp)/"accounts.json"),patch.object(accounts,"DATA",Path(tmp)),patch.object(accounts,"profile2",return_value=Path(tmp)/"Profile2"):
            self.assertEqual(accounts.total(),1)
            accounts.save(12)
            for n in (2,3,11,12):
                accounts.profile(n).mkdir()
                (accounts.profile(n)/"Local State").touch()
            self.assertEqual(accounts.enabled(),[1,2,3,11,12])
            self.assertFalse(bridge.invalid("ok",12,20,"",""))
            accounts.save(1)
            self.assertTrue(bridge.invalid("ok",12,20,"",""))
            self.assertEqual(accounts.enabled(),[1])
            self.assertTrue((accounts.profile(12)/"Local State").is_file())
            for n in (-1,0,False,2.5):
                with self.assertRaises(ValueError): accounts.save(n)

    def test_n_concurrency(self):
        async def run(n):
            active=peak=0
            async def work(prompt,*args,**kwargs):
                nonlocal active,peak
                active+=1
                peak=max(active,peak)
                await asyncio.sleep(.002)
                active-=1
                return prompt
            tasks=list(map(str,range(45)))
            with patch.object(accounts,"enabled",return_value=list(range(1,n+1))),patch.object(bridge,"gemini_ask",work):
                self.assertEqual((await bridge.gemini_batch(tasks))["results"],tasks)
                self.assertEqual(peak,n)
        for n in (1,3,7): asyncio.run(run(n))

    def test_quota(self):
        data=quota.parse([["当前用量","已使用 1%","重置时间：2:22"],["每周限额","重置时间：12月21日17:22","已使用 2%"]])
        self.assertEqual(data["weekly"]["remaining_pct"],98)
        self.assertEqual(data["current"]["reset_display"],"重置时间：2:22")
        self.assertFalse(quota.parse([["Current usage","<1% used"],["其他","已用 98%"],["每周限额","已使用 120%"]]))
        self.assertEqual(quota.parse([["Weekly limit","12.5% used"]])["weekly"]["remaining_pct"],87.5)
        self.assertEqual(quota.parse([["Current usage","22% remaining"]])["current"]["remaining_pct"],22)

    def test_monitor(self):
        with TemporaryDirectory() as tmp, patch.object(dispatch,"DB",Path(tmp)/"m.db"):
            self.assertEqual(quota.schedule(),15)
            self.assertEqual(quota.schedule(1),1)
            self.assertFalse(quota.schedule(claim=True))
            with patch.object(quota.time,"time",return_value=9999999999):
                self.assertTrue(quota.schedule(claim=True))
                self.assertFalse(quota.schedule(claim=True))
            self.assertEqual(quota.schedule(0),0)

    def test_skip_logged_out(self):
        from contextlib import nullcontext
        with TemporaryDirectory() as tmp,patch.object(dispatch,"DB",Path(tmp)/"db"),patch.object(accounts,"enabled",return_value=[1,2,3]),patch.object(accounts,"slots",return_value=range(1,4)),patch.object(desktop,"processes",return_value={1:1,2:2,3:3}),patch.object(desktop,"connect",side_effect=[Unavailable("登录"),Unavailable("登录"),object()]),patch.object(desktop,"View",return_value=SimpleNamespace(login=False)),patch.object(desktop,"background",return_value=nullcontext()),patch.object(desktop,"wait"),patch.object(desktop,"quota_gate"),patch.object(desktop,"fresh"),patch.object(desktop,"turn",return_value="ok") as turn:
            self.assertEqual(desktop.run(dict(prompt="x",slot=0,timeout=10))["slot"],3)
            turn.assert_called_once()

class QuotaRouting(unittest.TestCase):
    def setUp(self):
        from datetime import datetime
        self.now=datetime(2026,12,31,23,50).timestamp()
        self.enterContext(patch("time.time",return_value=self.now))
        root=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(dispatch,"DB",root/"db"))
        self.enterContext(patch.object(accounts,"CONFIG",root/"accounts.json"))
        accounts.save(2)
        self.enterContext(patch.object(desktop,'ROOT',dispatch.DB.parent))
        self.enterContext(patch.object(hub,"DB",dispatch.DB.with_name("mock-hub.db")))

    def data(self,cur=80,week=60,reset="重置时间：0:10"):
        from datetime import datetime
        return dict(checked_at=datetime.fromtimestamp(self.now).astimezone().isoformat(),
                    current=dict(remaining_pct=cur,reset_display=reset),
                    weekly=dict(remaining_pct=week,reset_display="重置时间：1月2日17:22"))

    def test_priority(self):
        import routing
        score=lambda data:routing.state(data)["score"]
        self.assertGreater(score(self.data()),score(self.data(20)))
        self.assertGreater(score(self.data()),score(self.data(90,2)))
        self.assertGreater(score(self.data()),score(self.data(reset="重置时间：3:00")))
        self.assertEqual(score(self.data(week=0)),0)
        self.assertEqual(score(self.data(cur=0)),0)

    def test_reset_clock(self):
        import routing
        self.assertEqual(routing.reset_epoch("重置时间：0:10",self.now,"current"),self.now+1200)
        self.assertEqual(routing.reset_epoch("Resets at 12:10 AM",self.now,"current"),self.now+1200)
        self.assertEqual(routing.reset_epoch("重置时间：1月1日0:10",self.now,"weekly"),self.now+1200)
        self.assertEqual(routing.reset_epoch("Resets Jan 1, 12:10 AM",self.now,"weekly"),self.now+1200)
        self.assertIsNone(routing.reset_epoch("unavailable",self.now,"current"))
        self.assertTrue(routing.state(self.data(),self.now-1)["refresh"])

    def test_reset_is_not_credit(self):
        import routing
        data=self.data(cur=0,reset="重置时间：23:52")
        self.assertFalse(routing.state(data,self.now+119)["refresh"])
        self.assertTrue(routing.state(data,self.now+120)["refresh"])
        self.assertTrue(routing.state(data,self.now+121)["blocked"])
        quota.store_reading(1,data)
        with patch("time.time",return_value=self.now+121),patch.object(quota,"capture_locked",side_effect=RuntimeError("offline")):
            with self.assertRaises(Unavailable): desktop.quota_gate(1,None)
        self.assertTrue(quota.routing_state(1)["blocked"])
        with patch("time.time",return_value=self.now+121),patch.object(quota,"capture_locked",side_effect=lambda slot,w:quota.store_reading(slot,self.data())):
            self.assertEqual(desktop.quota_gate(1,None)["status"],"ready")

    def test_partial_does_not_clear_zero(self):
        quota.store_reading(1,self.data(week=0))
        partial=self.data()
        del partial["weekly"]
        with self.assertRaises(RuntimeError): quota.store_reading(1,partial)
        self.assertEqual(quota.routing_state(1)["blocked"],["weekly"])

    def test_monitor_claim_at_reset(self):
        quota.schedule(15)
        quota.store_reading(1,self.data(cur=0,reset="重置时间：23:52"))
        with patch("time.time",return_value=self.now+121):
            self.assertTrue(quota.schedule(claim=True))
            self.assertFalse(quota.schedule(claim=True))
        quota.schedule(0)
        self.assertFalse(quota.schedule(claim=True))

    def test_actual_dispatch_skip_and_restore(self):
        from contextlib import nullcontext
        self.enterContext(patch.object(accounts,"enabled",return_value=[1,2]))
        self.enterContext(patch.object(desktop,"processes",return_value={90:1,91:2}))
        connect=self.enterContext(patch.object(desktop,"connect"))
        self.enterContext(patch.object(desktop,"background",return_value=nullcontext()))
        self.enterContext(patch.object(desktop,"View",return_value=SimpleNamespace(login=False)))
        for fn in ("wait","fresh","turn"):
            self.enterContext(patch.object(desktop,fn,return_value="ok"))
        job=dict(slot=0,prompt="test",timeout=10)
        quota.store_reading(1,self.data(0))
        quota.store_reading(2,self.data(10))
        self.assertEqual(desktop.run(job)["slot"],2)
        connect.assert_called_once_with(2)
        with self.assertRaisesRegex(RuntimeError,"耗尽"): desktop.run(dict(job,slot=1))
        quota.store_reading(2,self.data(week=0))
        with self.assertRaisesRegex(RuntimeError,"耗尽"): desktop.run(job)
        quota.store_reading(1,self.data(100))
        self.assertEqual(desktop.run(job)["slot"],1)

    def test_recheck_after_work(self):
        quota.store_reading(1,self.data(cur=4))
        quota.after_send(1)
        self.assertTrue(quota.routing_state(1)["refresh"])
        quota.store_reading(2,self.data())
        for _ in range(3): quota.after_send(2)
        self.assertFalse(quota.routing_state(2)["refresh"])
        quota.after_send(2)
        self.assertTrue(quota.routing_state(2)["refresh"])
        quota.store_reading(2,self.data())
        quota.after_send(2,uncertain=True)
        self.assertTrue(quota.routing_state(2)["refresh"])

class GenerationTests(unittest.TestCase):
    def run_views(self,frames,timeout=10):
        ticks=iter(frames)
        clock=[0]
        def window(_):
            t,busy,tag,answer=next(ticks)
            clock[0]=t
            return SimpleNamespace(busy=busy,queries=[tag],responses=[1],login=False,answer=lambda:answer)
        with patch.object(desktop,"View",window),patch.object(desktop,"visible_text",return_value="pending"),patch.object(desktop.time,"monotonic",side_effect=lambda:clock[0]),patch.object(desktop.time,"sleep"),patch("builtins.print"):
            return desktop.await_answer(None,["GB-match"],timeout,{})

    def test_no_hard_generation_limit(self):
        frames=[(t,True,"GB-match",None) for t in range(0,7201,5)]
        frames.append((7202,False,"GB-match","result"))
        self.assertEqual(self.run_views(frames),"result")

    def test_stale_or_unrelated_window(self):
        for busy,tag in [(True,"different"),(False,"GB-match")]:
            with self.assertRaises(TimeoutError):
                self.run_views([(0,True,"GB-match",None),(61,busy,tag,None),(122,busy,tag,None)])

    def test_delayed_final_controls(self):
        self.assertEqual(self.run_views([(t,True,"GB-match",None) for t in range(0,200,3)]+[(202,False,"GB-match",None),(235,False,"GB-match","abc")]),"abc")

class HubTests(unittest.TestCase):
    def setUp(self):
        path=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(hub,"DB",path/"queue.db"))
        self.enterContext(patch.object(hub,"ENABLED",path/"test.enabled"))
        self.enterContext(patch.object(hub,"OWNER",None))
        hub.register()
        hub.OWNER=None

    def test_cross_client(self):
        async def scenario():
            ticket=hub.enqueue("batch",dict(tasks=["private-marker-303"]))
            self.assertTrue(ticket.startswith("shared-"))
            self.assertNotIn(b"private-marker-303",hub.DB.read_bytes())
            with hub.database() as db:
                hub.OWNER=hub.host(db)[1]
            item=hub.claim()
            self.assertIsNone(hub.claim())
            with patch.object(bridge,"gemini_batch",return_value={"results":[{"answer":"abc"}]}):
                await hub.execute(*item)
            hub.OWNER=None
            self.assertEqual((await bridge.gemini_result(ticket))["results"][0]["answer"],"abc")
            with hub.database() as db:
                db.execute("UPDATE work SET expires=0")
            self.assertIn("error",hub.lookup(ticket))
        asyncio.run(scenario())

    def test_no_replay(self):
        ticket=hub.enqueue("ask",dict(prompt="hi"))
        hub.register()
        self.assertIsNone(hub.claim())
        self.assertEqual(hub.lookup(ticket)["state"],"interrupted")

    def test_stop(self):
        hub.ENABLED.touch()
        hub.stop()
        self.assertFalse(hub.ENABLED.exists())
        self.assertTrue(hub.status()["stopping"])
        self.assertIsNone(hub.enqueue("batch",{}))

    def test_automatic_start(self):
        with patch.object(hub.sys,"frozen",True,create=True),patch.object(hub,"status",side_effect=[{"online":False},{"online":True},{"online":True}]),patch.object(hub.subprocess,"Popen") as launch:
            self.assertTrue(hub.enable()["online"])
            self.assertEqual(hub.ENABLED.read_text("utf8"),str(Path(hub.sys.executable).resolve()))
            launch.assert_called_once()
        with patch.object(hub.subprocess,"Popen") as launch:
            hub.ENABLED.write_text("a different installation","utf8")
            hub.ensure()
            launch.assert_not_called()
