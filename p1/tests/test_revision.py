import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

import unittest

raises = unittest.TestCase().assertRaises

from revision import affected


def setup():
    import copy

    nodes = [
        dict(id="a", files=["a.py"], task="a", needs=[]),
        dict(id="z", files=["z.py"], task="z", needs=[]),
        dict(id="m", files=[], task="manager", needs=["a", "z"]),
    ]
    state = dict(
        status="running",
        final="m",
        plan=dict(nodes=nodes, change="old"),
        tasks={
            n["id"]: dict(status="running" if n["id"] == "m" else "done") for n in nodes
        },
    )
    return state, dict(change="old + adjust", nodes=copy.deepcopy(nodes))


def test_changed_task_and_downstream_including_manager():
    state, plan = setup()
    plan["nodes"][0]["task"] = "updated"
    assert affected(state, plan) == {"a", "m"}


def test_new_node_and_downstream():
    state, plan = setup()
    plan["nodes"].append(dict(id="n", task="added", files=["n.py"], needs=["a"]))
    plan["nodes"][2]["needs"].append("n")
    assert affected(state, plan) == {"n", "m"}
    plan["nodes"][0]["task"] = "modified"
    assert affected(state, plan) == {"a", "n", "m"}


def test_protects_contract_inputs_and_rejects_text_only_change():
    state, plan = setup()
    with raises(ValueError):
        affected(state, plan)
    plan["nodes"][0]["files"] = ["changed.py"]
    with raises(ValueError):
        affected(state, plan)


def test_rejects_removed_node_and_unfinished_original():
    state, plan = setup()
    del plan["nodes"][1]
    with raises(ValueError):
        affected(state, plan)
    state, plan = setup()
    state["tasks"]["z"]["status"] = "pending"
    with raises(ValueError):
        affected(state, plan)


def test_rejects_sealed_manager_and_invalid_change():
    state, plan = setup()
    state["tasks"]["m"]["sealedForDelivery"] = True
    with raises(ValueError):
        affected(state, plan)
    state, plan = setup()
    plan["change"] = "different"
    with raises(ValueError):
        affected(state, plan)


def test_reorder_and_weakening():
    state, plan = setup()
    plan["nodes"].reverse()
    with raises(ValueError):
        affected(state, plan)
    plan["nodes"][0]["needs"].pop()
    with raises(ValueError):
        affected(state, plan)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(
        unittest.FunctionTestCase(fn)
        for name, fn in globals().items()
        if name.startswith("test_")
    )
