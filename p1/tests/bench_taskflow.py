"""Offline paired measurements. Bytes and local CPU times are not model charges."""

import json
from pathlib import Path
import statistics
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
import engine
import worker


def measure():
    payload = {
        "events": [
            {"seq": i, "node": "T1", "kind": "activity", "text": "本地验证 " + str(i)}
            for i in range(800)
        ]
    }
    timings = [[], []]
    sizes = [0, 0]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "state.json"
        for i in range(42):
            for j in (i % 2, 1 - i % 2):
                start = time.perf_counter_ns()
                if j:
                    engine.save(path, payload)
                else:
                    engine.write(
                        path, json.dumps(payload, ensure_ascii=False, indent=2)
                    )
                elapsed = time.perf_counter_ns() - start
                if i >= 2:
                    timings[j].append(elapsed / 1e6)
                sizes[j] = path.stat().st_size
                assert engine.read(path) == payload
        name = "sample.py"
        before = "".join(f"var_{i} = {i}\n" for i in range(800))
        old, new = "var_423 = 423", "var_423 = 424"
        after = before.replace(old, new)
        whole = json.dumps({name: after}, separators=(",", ":"))
        delta = json.dumps(
            {name: [{"find": old, "replace": new}]}, separators=(",", ":")
        )
        worker.materialize(Path(tmp), [name], delta, {name: before})
        assert (Path(tmp) / name).read_bytes() == after.encode()
    return dict(
        snapshotBytes=sizes,
        medianWriteMs=[round(statistics.median(t), 3) for t in timings],
        responseBytes=[len(v.encode()) for v in (whole, delta)],
    )


if __name__ == "__main__":
    print(json.dumps(measure()))
