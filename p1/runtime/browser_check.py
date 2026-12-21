"""Manager-defined UI contracts on an isolated copy. Never evaluate arbitrary JS from the plan."""

import asyncio
import ast
import json
from pathlib import Path
import re
import installation
import os
import subprocess
import sys
import handoff

HERE = Path(__file__).resolve().parent


def validate(steps):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 32:
        raise ValueError("浏览器验收限 1 至 32 步")
    for entry in steps:
        if not isinstance(entry, str) or len(entry) > 240 or not entry.isprintable():
            raise ValueError("浏览器步骤应为单行，最多240字")
        bits = entry.split("|", 2)
        if entry in ("reload", "narrow"):
            continue
        n = {"show": 2, "number": 2, "click": 2, "fill": 3, "text": 3}.get(bits[0])
        if len(bits) != n or not bits[1].strip() or (bits[0] == "text" and not bits[2]):
            raise ValueError(
                "浏览器步骤使用 show|CSS、number|CSS、click|CSS、fill|CSS|值、text|CSS|子串、reload、narrow"
            )


def enabled(plan, manifest, wd):
    if "browser" in plan:
        validate(plan["browser"])
        return True
    if not {"app.py", "index.html"} <= manifest.keys():
        return False
    try:
        tree = ast.parse((wd / "app.py").read_bytes())
    except SyntaxError:
        return False
    return any(
        isinstance(n, ast.FunctionDef)
        and n.name == "make_server"
        and len(n.args.args) >= 2
        and n.args.args[1].arg == "port"
        for n in tree.body
    )


async def run(wd, steps):
    from worker import Codex

    client = Codex("ui-check", lambda *a, **k: None, wd)
    client.workspace = True
    job = proc = None

    def fail(msg):
        return dict(
            ok=False, steps=len(steps), summary="浏览器未通过。" + str(msg)[:560]
        )

    try:
        if steps:
            validate(steps)
        for item in wd.iterdir():
            if re.match(
                r"(?i)^(?:_http_|_port\.txt$|_stop$|_taskflow_probe\.db)", item.name
            ):
                return fail("临时文件名冲突 " + item.name)
        if not (wd / "app.py").is_file():
            return fail("缺少 app.py")
        await client.open(tools=[])
        job = asyncio.create_task(
            client.rpc(
                "command/exec",
                dict(
                    command=[
                        sys.executable,
                        "-I",
                        "-B",
                        "-X",
                        "utf8",
                        "-c",
                        (HERE / "browser_relay.py").read_text(encoding="utf8"),
                    ],
                    cwd=str(wd),
                    timeoutMs=56000,
                    sandboxPolicy=dict(
                        type="workspaceWrite",
                        writableRoots=[str(wd)],
                        networkAccess=False,
                        excludeTmpdirEnvVar=True,
                        excludeSlashTmp=True,
                    ),
                ),
            )
        )
        for _ in range(110):
            p = wd / "_port.txt"
            if p.exists() and 0 < handoff.regular(p).st_size <= 5:
                port = int(p.read_text())
                if not 1024 <= port <= 65535:
                    return fail("无效服务端口")
                break
            if job.done():
                r = await job
                return fail(
                    "app.make_server 未启动 "
                    + r.get("stderr", "").replace(str(wd), ".")[-320:]
                )
            await asyncio.sleep(0.10)
        else:
            return fail("等待服务超时")
        node = installation.node()
        if not node:
            return fail("未找到 Node.js")
        edge = installation.edge()
        if not edge:
            return fail("未找到 Microsoft Edge，请安装或修复 Edge 后再验收")
        env = dict(os.environ,TASKFLOW_EDGE_PATH=edge)
        if installation.CONFIG:
            env["TASKFLOW_PLAYWRIGHT_ROOT"] = str(installation.APP / "desktop")
        proc = await asyncio.create_subprocess_exec(
            node,
            str(HERE / "browser_host.mjs"),
            str(port),
            str(wd),
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        stdout, err = await asyncio.wait_for(
            proc.communicate(json.dumps(steps).encode()), 35
        )
        if proc.returncode:
            return fail(
                "检查 Edge 和 playwright-core。" + err.decode("utf8", "replace")[:180]
            )
        result = json.loads(stdout)
        if result["ok"] is not True:
            return fail(result["summary"])
        return dict(
            ok=True, steps=len(steps), summary=f"Edge 首页与 {len(steps)} 项操作通过"
        )
    except (ValueError, RuntimeError, OSError, TimeoutError, KeyError) as exc:
        return fail(type(exc).__name__ + " " + str(exc))
    finally:
        if proc and proc.returncode is None:
            proc.kill()
            await proc.wait()
        try:
            if job:
                if not job.done():
                    handoff.regular(wd, True)
                    (wd / "_stop").touch(exist_ok=False)
                await job
        finally:
            await client.close()
