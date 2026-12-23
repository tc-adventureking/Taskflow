import asyncio
import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

import gateway as gw
import manager as pm
import contribution as c
import economy
import pricing
from engine import Run


class Reintegrate(unittest.IsolatedAsyncioTestCase):
    """Revalidation behavior for a change proposed during PM acceptance."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store_patch = patch.object(gw, "STORE", self.root)
        self.store_patch.start()
        self.addCleanup(self.store_patch.stop)
        self.plan = {
            "name": "reintegrate",
            "limit": 2,
            "contract": "保留额度、并发上限、身份与契约保护。交付后历史不可变。",
            "nodes": [
                {
                    "id": "T1",
                    "title": "independent A",
                    "task": "A",
                    "needs": [],
                    "required": [],
                    "review": False,
                    "mode": "codex",
                    "role": "worker",
                    "files": ["a.txt"],
                },
                {
                    "id": "T2",
                    "title": "independent B",
                    "task": "B",
                    "needs": [],
                    "required": [],
                    "review": False,
                    "mode": "codex",
                    "role": "worker",
                    "files": ["b.txt"],
                },
                {
                    "id": "T3",
                    "title": "manager",
                    "task": "accept",
                    "needs": ["T1", "T2"],
                    "required": [],
                    "review": False,
                    "mode": "pm",
                    "role": "manager",
                    "files": [],
                    "check": "files",
                },
            ],
        }
        for n in self.plan["nodes"]:
            n["reason"] = "isolated"
            if n["mode"] == "codex":
                n.update(model="gpt-6-luna", effort="low", delivery="workspace")
        self.enterContext(
            patch.object(
                economy, "catalog", return_value={"gpt-6-luna": {"efforts": ["low"]}}
            )
        )
        self.calls = []

    async def worker(self, node, info, folder, emit):
        self.calls.append(node["id"])
        wd = folder / "workspace"
        wd.mkdir(parents=True, exist_ok=True)
        (wd / node["files"][0]).write_text(node["task"], encoding="utf-8")
        return node["task"]

    async def start(self, *, fail_first=False):
        if fail_first:
            self.plan["nodes"][-1]["check"] = "unittest"
            self.enterContext(
                patch.object(
                    c,
                    "unittest_check",
                    side_effect=[
                        dict(ok=False, summary="invalid"),
                        dict(ok=True, summary="passed"),
                    ],
                )
            )
        f = Run(self.root / "runs", copy.deepcopy(self.plan), self.worker)
        f.state.update(
            applied="a" * 16,
            estimate=economy.quote(f.state["plan"], pricing.bundled(), None),
        )
        self.job = asyncio.create_task(f.run())
        self.addAsyncCleanup(self.stop)
        await self.wait_candidate(f, 1)
        return f

    async def stop(self):
        if not self.job.done():
            self.job.cancel()
        await asyncio.gather(self.job, return_exceptions=True)

    async def wait_candidate(self, f, attempt):
        async with asyncio.timeout(5):
            while True:
                t = f.tasks["T3"]
                if t["attempt"] == attempt and t.get("needsFix"):
                    return
                self.assertFalse(self.job.done(), str(f.tasks))
                await asyncio.sleep(0.01)

    def revise(self, f, plan):
        f.revise(
            dict(plan=plan, id="b" * 16, run=f.state["id"], base=pm.board_id(f.state))
        )

    async def finish(self, f):
        t = f.tasks["T3"]
        c.decide(
            f.dir,
            f.state,
            f.state["applied"],
            t["needsFix"],
            dict(
                action="accept",
                digest=c.manifest_id(t["repairManifest"]),
                summary="verified",
            ),
        )
        await asyncio.wait_for(self.job, 4)
        self.assertEqual(f.state["status"], "delivered", f.tasks)
        with self.assertRaises(ValueError):
            pm.can_revise(f.state, f.state["plan"])

    async def test_change_during_acceptance_revalidates_affected_branch(self):
        f = await self.start()
        old = dict(
            action="accept",
            digest=c.manifest_id(f.tasks["T3"]["repairManifest"]),
            summary="stale",
        )
        updated = copy.deepcopy(self.plan)
        updated["change"] = "change A"
        updated["nodes"][0]["task"] = "new A"
        self.revise(f, updated)
        await self.wait_candidate(f, 2)
        self.assertEqual(self.calls.count("T1"), 2)
        self.assertEqual(self.calls.count("T2"), 1)
        self.assertEqual(f.state["previous"]["T1"][0]["output"], "A")
        self.assertEqual((f.workspace("T3") / "a.txt").read_text(), "new A")
        with self.assertRaises(ValueError):
            c.decide(f.dir, f.state, "a" * 16, 1, old)
        with self.assertRaises(ValueError):
            c.submit(
                f.dir, f.state, "a" * 16, 1, [dict(path="a.txt", content="invalid")]
            )
        await self.finish(f)

    async def test_new_branch_after_failed_integration(self):
        f = await self.start(fail_first=True)
        self.assertFalse(f.tasks["T3"]["awaitingValidation"])
        updated = copy.deepcopy(self.plan)
        updated["change"] = "add C"
        updated["nodes"].append(
            dict(updated["nodes"][0], id="T4", files=["c.txt"], task="C")
        )
        updated["nodes"][2]["needs"].append("T4")
        self.revise(f, updated)
        await self.wait_candidate(f, 2)
        self.assertCountEqual(self.calls, ["T1", "T2", "T4"])
        self.assertEqual((f.workspace("T3") / "c.txt").read_text(), "C")
        await self.finish(f)

    async def test_downstream_reverified(self):
        self.plan["nodes"][1]["needs"] = ["T1"]
        f = await self.start()
        updated = copy.deepcopy(self.plan)
        updated["change"] = "new behavior"
        updated["nodes"][0]["task"] = "new A"
        self.revise(f, updated)
        await self.wait_candidate(f, 2)
        self.assertEqual(self.calls, ["T1", "T2", "T1", "T2"])
        self.assertEqual(f.tasks["T2"]["attempt"], 2)
        await self.finish(f)

    async def test_rejected_change_keeps_candidate(self):
        f = await self.start()
        old = copy.deepcopy(f.tasks)
        for rule in (dict(limit=3), dict(targetCredits=99), dict(contract="weaker")):
            with self.assertRaises(ValueError):
                self.revise(f, dict(self.plan, change="bad", **rule))
        updated = copy.deepcopy(self.plan)
        updated["nodes"][1]["task"] = "replacement"
        updated["change"] = "new"
        with patch("engine.save", side_effect=OSError("simulated publish failure")):
            with self.assertRaises(OSError):
                self.revise(f, updated)
        self.assertEqual(old, f.tasks)
        self.assertEqual(f.state["applied"], "a" * 16)
        await self.finish(f)

    async def test_actual_gateway_queue_invalidates_old_acceptance(self):
        from engine import save

        self.enterContext(gw.scoped("a" * 32))
        self.enterContext(patch("worker.execute", self.worker))
        f = Run(gw.storage() / "runs", copy.deepcopy(self.plan))
        f.state.update(
            applied="a" * 16, estimate=economy.quote(self.plan, pricing.bundled(), None)
        )
        rid = f.state["id"]
        f.snapshot()
        save(gw.storage() / "current.json", dict(id=rid))
        self.job = asyncio.create_task(gw.drive(rid))
        self.addAsyncCleanup(self.stop)

        async def wait_for_version(version):
            async with asyncio.timeout(6):
                while True:
                    self.assertFalse(self.job.done(), "scheduler stopped")
                    state = gw.get(rid)
                    if state["applied"] == version and state["tasks"]["T3"].get(
                        "awaitingValidation"
                    ):
                        return gw.delivery(rid)
                    await asyncio.sleep(0.02)

        pending = await wait_for_version("a" * 16)
        state = gw.get(rid)
        changed = copy.deepcopy(self.plan)
        changed["change"] = "add a separate task"
        changed["nodes"][0]["task"] = "revision two"
        req = dict(
            op="pm_propose",
            seq=0,
            base=pm.board_id(state),
            expected=rid,
            goal="extension",
            reply="changed",
            memory="extension",
            plan=changed,
        )
        result = gw.request(req, native_auto=True)["submitted"]
        self.assertEqual(result["action"], "revision_queued")

        def accept(item):
            return gw.manager_commit(
                dict(
                    run=rid,
                    version=item["version"],
                    park=False,
                    revision=item["revision"],
                    decision=dict(
                        action="accept",
                        digest=item["candidate"]["digest"],
                        summary="checked",
                    ),
                )
            )

        with self.assertRaises(ValueError):
            accept(pending)
        ready = await wait_for_version(result["version"])
        self.assertEqual(ready["run"], rid)
        self.assertNotEqual(
            ready["candidate"]["digest"], pending["candidate"]["digest"]
        )
        with self.assertRaises(ValueError):
            accept(pending)
        accept(ready)
        await asyncio.wait_for(self.job, 5)
        self.assertEqual(gw.delivery(rid)["status"], "delivered")
        self.assertEqual(self.calls.count("T2"), 1)
