"""Taskflow Windows local distribution. Never calls a model or writes global settings."""

import sys

if sys.version_info < (3, 13):
    raise SystemExit("需要 Python 3.13 或更高版本。安装后重新打开 Taskflow.cmd。")
import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import tomllib
import uuid
from pathlib import Path

BASE = Path(__file__).resolve().parent
VERSION = "0.21.0-beta.2"
MARKET = "taskflow-local"
ID = "taskflow@" + MARKET
HOME = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").absolute()
CONFIG = HOME / "config.toml"
CACHE = HOME / "plugins/cache" / MARKET / "taskflow"
DEFAULT = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData/Local") / "Taskflow"
PREFIX = "package/vendor/x86_64-pc-windows-msvc/"
CLI = "cli/bin/codex.exe"


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def dump(p, obj):
    write(p, (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode())


def write(p, raw):
    p.parent.mkdir(parents=True, exist_ok=True)
    temp = p.parent / (".taskflow-" + uuid.uuid4().hex)
    try:
        temp.write_bytes(raw)
        os.replace(temp, p)
    finally:
        temp.unlink(missing_ok=True)


def load(p):
    return json.loads(p.read_bytes())


def cleanpath(p):
    need(
        not p.is_symlink() and not p.is_junction(),
        "路径含链接，已停止。请使用真实目录。",
    )


def tree(p):
    cleanpath(p)
    for f in p.rglob("*"):
        cleanpath(f)


def manifest():
    files = {}
    for line in (BASE / "SHA256SUMS.txt").read_text(encoding="utf8").splitlines():
        sha, rel = line.split("  ", 1)
        p = BASE / rel
        need(
            p.resolve().is_relative_to(BASE)
            and p.is_file()
            and not p.is_symlink()
            and digest(p) == sha,
            "包内文件缺失或校验失败，请重新解压完整 ZIP。",
        )
        files[rel] = sha
    need(
        all(
            n in files
            for n in [
                "setup.py",
                "payload/p1/runtime/judgment.py",
                "payload/p1/runtime/preview.py",
                "payload/p1/runtime/dsh_bridge.py",
                "payload/p1/dsh/client.js",
                "payload/p1/dsh/index.js",
                "vendor/codex.tgz",
                "vendor/playwright-core.tgz",
            ]
        ),
        "清单不完整",
    )
    need("vendor/origins.json" in files, "缺少依赖来源清单")
    return files


def process(args, **kw):
    env = dict(os.environ, CODEX_HOME=str(HOME), TASKFLOW_NO_PRICING_SYNC="1")
    for k in list(env):
        if k.startswith(("CODEX_APP_", "CODEX_MCP_")) or k in (
            "CODEX_THREAD_ID",
            "CODEX_SESSION_ID",
        ):
            env.pop(k)
    return subprocess.run(
        args,
        env=env,
        timeout=45,
        capture_output=True,
        encoding="utf8",
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW,
        **kw,
    )


def desktop():
    ps = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    try:
        q = process(
            [
                str(ps),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "(Get-AppxPackage -Name OpenAI.Codex | Select-Object -First 1).Version.ToString()",
            ]
        )
        if q.returncode == 0 and re.fullmatch(r"[0-9.]{1,40}", q.stdout.strip()):
            return q.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    exe = shutil.which("codex.exe")
    if (
        exe
        and Path(exe).parent.name.lower() == "resources"
        and (Path(exe).parents[1] / "Codex.exe").is_file()
    ):
        return "桌面端路径，版本待核对"
    return None


DSH_ID = "dsh-taskflow-local"


def discover_profile():
    if os.getenv("DSH_PROFILE"):
        return Path(os.environ["DSH_PROFILE"]).absolute()
    return (
        Path(os.getenv("DSH_HOME") or Path.home() / ".dsh").absolute()
        / "profiles/desktop"
    )


class DshProfile:
    """One explicit profile and one owned junction. Do not run profile package scripts."""

    def __init__(self, target, profile, previous):
        self.dir = Path(profile).absolute()
        self.cfg = self.dir / "package.json"
        self.link = self.dir / "node_modules" / DSH_ID
        self.source = target / "p1/dsh"
        self.old = previous or {}
        for path in [self.dir, self.cfg, self.link.parent]:
            cleanpath(path)
        need(
            self.cfg.is_file() and self.link.parent.is_dir(),
            "请先初始化 DSH 桌面 profile，并指定含 package.json 和 node_modules 的目录。",
        )
        need(
            not self.old or Path(self.old["profile"]) == self.dir,
            "请使用原 DSH profile 升级或卸载",
        )
        self.before = self.cfg.read_bytes()
        self.doc = json.loads(self.before.decode("utf-8-sig"))
        self.bundles = self.doc.get("dsh", {}).get("profile", {}).get("bundles")
        need(
            isinstance(self.bundles, list)
            and isinstance(self.doc.get("dependencies", {}), dict),
            "不是 DSH profile 配置",
        )
        self.deps = self.doc.setdefault("dependencies", {})
        self.value = "link:" + self.source.as_posix()
        self.existed = os.path.lexists(self.link)
        if not self.old:
            need(
                not self.existed
                and DSH_ID not in self.deps
                and DSH_ID not in self.bundles,
                "同名 DSH 插件由其他来源管理，未覆盖。",
            )
        need(not self.existed or self.owned(), "DSH 链接指向其他安装，未修改")
        need(
            self.deps.get(DSH_ID, self.value) == self.value
            and self.bundles.count(DSH_ID) <= 1,
            "DSH 插件配置已由其他来源接管",
        )
        self.changed = False
        self.touched = False

    def owned(self):
        return self.link.is_junction() and self.link.resolve() == self.source.resolve()

    def connect(self):
        import _winapi

        staged = self.link.with_name(".taskflow-link-" + uuid.uuid4().hex)
        need(not os.path.lexists(staged), "临时链接已存在")
        try:
            _winapi.CreateJunction(str(self.source), str(staged))
            need(
                staged.is_junction() and staged.resolve() == self.source.resolve(),
                "目录链接验证失败",
            )
            staged.rename(self.link)
            self.touched = True
        except PermissionError as exc:
            raise ValueError(
                "无法创建 DSH 本机目录链接。请在普通用户可写的本地 NTFS 目录操作，或先只安装 Codex。"
            ) from exc
        finally:
            if (
                os.path.lexists(staged)
                and staged.parent.resolve() == self.link.parent.resolve()
            ):
                staged.rmdir()

    def disconnect(self):
        need(self.owned(), "DSH 链接已变化，未移除")
        self.link.rmdir()  # unlink the junction only
        self.touched = True

    def verify(self):
        doc = load(self.cfg)
        need(
            self.owned()
            and doc["dependencies"].get(DSH_ID) == self.value
            and DSH_ID in doc["dsh"]["profile"]["bundles"]
            and load(self.link / "package.json")["version"] == VERSION
            and (self.link / "client.js").is_file(),
            "DSH 组件未连接，请在同一目录重装",
        )
        print("DSH 配置、目录链接和版本通过。桌面加载、浏览器交互需在宿主中另验。")

    def apply(self, backup, remove):
        need(
            self.cfg.read_bytes() == self.before
            and os.path.lexists(self.link) == self.existed
            and (not self.existed or self.owned()),
            "DSH 配置正在变化，已停止",
        )
        (backup / "dsh-package.json").write_bytes(self.before)
        initial = self.old.get("initial", backup.name)
        first_hash = self.old.get("initialHash", digest(self.cfg))
        clean = not self.old or (
            self.old["clean"] and digest(self.cfg) == self.old["last"]
        )
        if remove:
            self.deps.pop(DSH_ID, None)
            if DSH_ID in self.bundles:
                self.bundles.remove(DSH_ID)
            if self.existed:
                self.disconnect()
        else:
            self.deps[DSH_ID] = self.value
            if DSH_ID not in self.bundles:
                self.bundles.append(DSH_ID)
            if not self.existed:
                self.connect()
        data = (json.dumps(self.doc, ensure_ascii=False, indent=2) + "\n").encode()
        if clean and remove:
            origin = backup.parent / initial / "dsh-package.json"
            need(
                origin.resolve().is_relative_to(backup.parent.resolve())
                and digest(origin) == first_hash,
                "DSH 备份校验失败",
            )
            data = origin.read_bytes()
        need(self.cfg.read_bytes() == self.before, "DSH 配置已修改")
        write(self.cfg, data)
        self.changed = True
        if not remove:
            self.verify()
        return dict(
            profile=str(self.dir),
            initial=initial,
            initialHash=first_hash,
            clean=clean,
            last=digest(self.cfg),
        )

    def rollback(self):
        if self.changed:
            write(self.cfg, self.before)
        if self.touched:
            if self.existed and not os.path.lexists(self.link):
                self.connect()
            elif not self.existed and self.owned():
                self.disconnect()


def detect(target, profile=None):
    sys.path.insert(0, str(BASE / "payload/p1/runtime"))
    import installation

    x64 = os.getenv("PROCESSOR_ARCHITEW6432", platform.machine()).upper() in (
        "AMD64",
        "X86_64",
    )
    os_ok = sys.platform == "win32" and x64 and sys.getwindowsversion().build >= 22000
    app = desktop()
    node = installation.node()
    nv = None
    if node:
        try:
            nv = process([node, "--version"]).stdout.strip().lstrip("v")
        except (OSError, subprocess.SubprocessError):
            pass
    installed = target / "p1"
    cli = installed / CLI
    cli_status = "预装包就绪，安装后实测"
    if cli.is_file() and digest(cli) == load(BASE / "vendor/origins.json")["cliSha256"]:
        cli_status = "文件校验通过，启动请选验证安装"
    elif installed.exists():
        cli_status = "版本或校验不符，请重装" if cli.is_file() else "缺失，请重装"
    dsh = (profile or discover_profile()) / "package.json"
    return {
        "Windows 11 x64（验证平台）": "正常"
        if os_ok
        else "平台未验证，请换 Windows 11 x64 试用",
        "Python 3.13+（必需）": "正常 " + platform.python_version(),
        "Codex 桌面端（聊天入口必需）": "检测到 " + app
        if app
        else "未检测到商店版，请安装或打开 Codex 桌面端并登录",
        "隔离 CLI（内置）": cli_status,
        "Codex 内置浏览器（可选）": "由当前经理在会话内检查授权，安装器无法探测",
        "Node.js 18+（无头回归及 JS 校验）": (
            "正常 " + nv
            if nv and re.fullmatch(r"\d+\.\d+\.\d+", nv) and int(nv.split(".")[0]) >= 18
            else "版本不符，请安装当前 LTS"
        )
        if node
        else "可选缺失，安装 Node.js LTS 后重装插件",
        "Microsoft Edge（可选无头回归）": "检测到"
        if installation.edge()
        else "可选缺失，请安装或修复 Edge",
        "Playwright Core（内置）": "1.66.1 随包"
        if not installed.exists()
        or (installed / "desktop/node_modules/playwright-core/package.json").is_file()
        else "缺失，请重装",
        "DSH（可选）": "发现 profile，需 DSH 右栏与工具接口（对照 0.3.0-rc.4），实际版本在宿主核对"
        if dsh.is_file()
        else "未检测到默认配置，可指定 DSH_PROFILE，不影响 Codex",
        "宿主插件": "已登记"
        if ID in config().get("plugins", {})
        else "未登记，运行安装",
    }


def config():
    return (
        tomllib.loads(CONFIG.read_text(encoding="utf-8-sig")) if CONFIG.exists() else {}
    )


def unrelated(cfg):
    for name, key in (("plugins", ID), ("marketplaces", MARKET)):
        section = cfg.get(name, {})
        section.pop(key, None)
        if not section:
            cfg.pop(name, None)
    return cfg


def plugin(app, *args):
    ret = process([str(app / CLI), "plugin", *args], cwd=app)
    need(
        not ret.returncode,
        "Codex 本地插件命令失败。请检查配置格式、目录权限和宿主版本，再重试。",
    )
    return ret.stdout


def unpack(pkg, dst, prefix):
    with tarfile.open(BASE / "vendor" / pkg, "r:gz") as t:
        for entry in t:
            if not entry.name.startswith(prefix):
                continue
            name = entry.name[len(prefix) :]
            p = dst / name
            need(
                entry.isfile()
                and ":" not in name
                and p.resolve().is_relative_to(dst.resolve()),
                "依赖路径异常",
            )
            p.parent.mkdir(parents=True, exist_ok=True)
            with t.extractfile(entry) as src, p.open("xb") as out:
                shutil.copyfileobj(src, out)


def stage(dst, app, files):
    for rel in files:
        if rel.startswith("payload/p1/"):
            p = dst / rel.removeprefix("payload/p1/")
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(BASE / rel, p)
    unpack("codex.tgz", dst / "cli", PREFIX)
    unpack(
        "playwright-core.tgz", dst / "desktop/node_modules/playwright-core", "package/"
    )
    dump(
        dst / "installation.json",
        dict(
            version=VERSION, python=sys.executable, node=shutil.which("node.exe"), id=ID
        ),
    )
    mcp = dict(
        command=sys.executable,
        args=["-I", "-B", "-X", "utf8", str(app / "runtime/mcp_app.py")],
        startup_timeout_sec=30,
        tool_timeout_sec=550,
    )
    dump(dst / "codex/plugins/taskflow/.mcp.json", dict(mcpServers=dict(taskflow=mcp)))
    need(
        digest(dst / CLI) == load(BASE / "vendor/origins.json")["cliSha256"]
        and process([str(dst / CLI), "--version"]).stdout.strip()
        == "codex-cli 0.179.0",
        "隔离 CLI 未能启动，请检查 Windows 平台和安全软件提示。",
    )


def smoke(target):
    app = target / "p1"
    cache = CACHE / VERSION
    need(app.is_dir() and cache.is_dir(), "插件未安装或版本不符，请先安装。")
    for src in (BASE / "payload/p1").rglob("*"):
        if src.is_file():
            installed = app / src.relative_to(BASE / "payload/p1")
            need(
                installed.is_file() and digest(src) == digest(installed),
                "程序文件缺失或损坏，请重装",
            )
    info = load(app / "installation.json")
    need(info["version"] == VERSION and info["id"] == ID, "插件版本不符")
    cfg = config()
    need(
        cfg.get("plugins", {}).get(ID, {}).get("enabled") is True,
        "请在 Codex 启用任务拓扑",
    )
    need(owned_source(cfg, app), "本地市场来源不匹配")
    for name in (".mcp.json", "skills/taskflow/SKILL.md", ".codex-plugin/plugin.json"):
        need(
            digest(cache / name) == digest(app / "codex/plugins/taskflow" / name),
            "插件缓存不一致，请运行安装修复",
        )
    m = load(cache / ".mcp.json")["mcpServers"]["taskflow"]
    need(
        m["command"] == info["python"]
        and Path(m["command"]).is_absolute()
        and Path(m["command"]).samefile(sys.executable)
        and m["args"] == ["-I", "-B", "-X", "utf8", str(app / "runtime/mcp_app.py")],
        "入口异常，请重装",
    )
    need(
        (app / CLI).is_file()
        and digest(app / CLI) == load(BASE / "vendor/origins.json")["cliSha256"],
        "CLI 校验失败，请重装",
    )
    need(
        process([str(app / CLI), "--version"]).stdout.strip() == "codex-cli 0.179.0",
        "隔离 CLI 不可用，请重装",
    )
    methods = [("initialize", {}), ("tools/list", {}), ("resources/list", {})]

    def query(methods):
        request = "".join(
            json.dumps(dict(jsonrpc="2.0", id=i, method=k, params=v)) + "\n"
            for i, (k, v) in enumerate(methods)
        )
        proc = process([m["command"], *m["args"]], input=request, cwd=app)
        need(
            proc.returncode == 0, "MCP 服务启动失败，请重新安装 Python 3.13+ 后修复插件"
        )
        return {
            item["id"]: item["result"]
            for item in map(json.loads, proc.stdout.splitlines())
        }

    r = query(methods)
    need(r[0]["serverInfo"]["version"] == VERSION, "服务版本不匹配")
    tools = {t["name"]: t for t in r[1]["tools"]}
    need(
        len(tools) == 9
        and "concerns" in tools["taskflow_pm_commit"]["inputSchema"]["properties"]
        and "iabObservation"
        in tools["taskflow_pm_commit"]["inputSchema"]["properties"]["decision"][
            "properties"
        ],
        "工具清单不完整",
    )
    uri = tools["taskflow_open"]["_meta"]["ui"]["resourceUri"]
    html = query([("resources/read", dict(uri=uri))])[0]["contents"][0]["text"]
    need(
        html.encode() == (app / "view/board.html").read_bytes() and VERSION in html,
        "侧栏资源不一致",
    )
    print("通过：隔离 CLI、缓存、MCP 版本、9 个工具和侧栏完整性。未调用模型。")


def owned_source(cfg, app):
    path = cfg.get("marketplaces", {}).get(MARKET, {}).get("source")
    return bool(
        path
        and Path(path.removeprefix("\\\\?\\")).resolve() == (app / "codex").resolve()
    )


def change(target, remove, files, profile=None):
    target.mkdir(parents=True, exist_ok=True)
    HOME.mkdir(parents=True, exist_ok=True)
    app = target / "p1"
    receipt = target / "installed.json"
    for p in (
        target,
        app,
        receipt,
        CONFIG,
        HOME / "plugins",
        HOME / "plugins/cache",
        CACHE.parent,
        CACHE,
        target / "backups",
    ):
        cleanpath(p)
    cfg = config()
    registered = MARKET in cfg.get("marketplaces", {}) or ID in cfg.get("plugins", {})
    need(
        not registered or owned_source(cfg, app),
        "检测到另一路径管理的同名插件。请使用原安装目录，未覆盖。",
    )
    exists = app.exists()
    if exists:
        tree(app)
        need(
            receipt.is_file()
            and load(receipt)["id"] == ID
            and load(app / "installation.json")["id"] == ID,
            "此目录不归安装器管理，请另选目录",
        )
        need(load(receipt)["home"] == str(HOME), "请使用原安装时的 CODEX_HOME")
    else:
        need(
            not receipt.exists() and not registered and not CACHE.exists(),
            "发现非本安装器管理的配置或缓存，已停止",
        )
        if remove:
            print("此处尚未安装。")
            return
    if CACHE.exists():
        tree(CACHE)
    before = CONFIG.read_bytes() if CONFIG.exists() else None
    old = load(receipt) if exists else {}
    registered_dsh = old.get("dsh")
    if registered_dsh and profile is None:
        profile = Path(registered_dsh["profile"])
    need(not (remove and profile and not registered_dsh), "本安装未管理 DSH")
    dsh = DshProfile(target, profile, registered_dsh) if profile else None
    key = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    backup = target / "backups" / key
    backup.mkdir(parents=True)
    if before is not None:
        (backup / "config.toml").write_bytes(before)
    else:
        (backup / "no-config").touch()
    if exists:
        shutil.copyfile(receipt, backup / "installed.json")
    with tempfile.TemporaryDirectory(dir=target, prefix="tf-") as td:
        td = Path(td)
        # Never execute the old installation to repair or uninstall it.
        stage(td / "new", app, files)
        if CACHE.exists():
            shutil.copytree(CACHE, td / "cache")
        need(
            (CONFIG.read_bytes() if CONFIG.exists() else None) == before,
            "配置正在改变，请稍后再试",
        )
        try:
            if registered:
                if ID in cfg.get("plugins", {}):
                    plugin(td / "new", "remove", ID)
                if MARKET in cfg.get("marketplaces", {}):
                    plugin(td / "new", "marketplace", "remove", MARKET)
            if not remove:
                if exists:
                    app.rename(td / "old")
                (td / "new").rename(app)
                plugin(app, "marketplace", "add", str(app / "codex"), "--json")
                plugin(app, "add", ID, "--json")
                smoke(target)
            need(
                unrelated(config()) == unrelated(cfg), "宿主的其他设置发生变化，已停止"
            )
            dsh_info = dsh.apply(backup, remove) if dsh else None
            if remove:
                need(
                    ID not in config().get("plugins", {})
                    and MARKET not in config().get("marketplaces", {}),
                    "插件未移除",
                )
                if (
                    before is not None
                    and hashlib.sha256(before).hexdigest() == old["last"]
                    and old.get("pristine")
                ):
                    origin = target / "backups" / old["initial"]
                    need(
                        origin.resolve().is_relative_to((target / "backups").resolve()),
                        "备份位置异常",
                    )
                    if (origin / "no-config").exists():
                        CONFIG.unlink(missing_ok=True)
                    else:
                        saved = (origin / "config.toml").read_bytes()
                        need(
                            hashlib.sha256(saved).hexdigest() == old["initialHash"],
                            "原始备份校验失败",
                        )
                        write(CONFIG, saved)
                app.rename(td / "old")
                receipt.unlink()
            else:
                unchanged = not old or (
                    old.get("pristine")
                    and before is not None
                    and old["last"] == hashlib.sha256(before).hexdigest()
                )
                dump(
                    receipt,
                    dict(
                        id=ID,
                        version=VERSION,
                        cliSha=digest(app / CLI),
                        dsh=dsh_info,
                        home=str(HOME),
                        last=digest(CONFIG),
                        initial=old.get("initial", key),
                        initialHash=old.get(
                            "initialHash", hashlib.sha256(before or b"").hexdigest()
                        ),
                        pristine=bool(unchanged),
                    ),
                )
        except Exception:
            if before is None:
                CONFIG.unlink(missing_ok=True)
            else:
                write(CONFIG, before)
            if CACHE.exists():
                tree(CACHE)
                shutil.rmtree(CACHE)
            if (td / "cache").exists():
                CACHE.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(td / "cache", CACHE)
            if (td / "old").exists() or not exists:
                if app.exists():
                    app.rename(td / "failed-app")
                if (td / "old").exists():
                    (td / "old").rename(app)
            if dsh:
                dsh.rollback()
            raise
    print(
        "已卸载，项目数据与备份保留。"
        if remove
        else "安装完成。请在 Codex 新聊天中打开任务拓扑。"
    )
    print("备份目录", backup)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "action",
        nargs="?",
        choices=["install", "uninstall", "doctor", "diagnose", "verify"],
    )
    ap.add_argument("--target", type=Path, default=DEFAULT)
    ap.add_argument("--dsh-profile", type=Path, help="同时接入指定 DSH 桌面 profile")
    ap.add_argument("--with-dsh", action="store_true", help="使用检测到的 DSH profile")
    a = ap.parse_args()
    profile = a.dsh_profile or (discover_profile() if a.with_dsh else None)
    target = a.target.absolute()
    need(
        target != Path(target.anchor)
        and target != Path.home()
        and not BASE.is_relative_to(target / "p1"),
        "请选择独立安装目录",
    )
    files = manifest()
    print("Taskflow", VERSION, "| 本机用户安装 | 不上传诊断")
    if not a.action:
        print("安装位置", target)
        print(
            "1 安装或升级   2 自检   3 验证安装   4 导出诊断   5 卸载   6 双端安装或升级   0 退出"
        )
        a.action = {
            "1": "install",
            "2": "doctor",
            "3": "verify",
            "4": "diagnose",
            "5": "uninstall",
            "6": "dual",
        }.get(input("选择数字 > ").strip())
        if not a.action:
            return
    if a.action == "dual":
        profile = profile or discover_profile()
        a.action = "install"
    if profile:
        print("DSH profile", profile)
    if a.action in ("install", "doctor", "diagnose"):
        results = detect(target, profile)
        for k, v in results.items():
            print(k, "·", v)
        if a.action == "diagnose":
            path = target / ("Taskflow-diagnostic-" + uuid.uuid4().hex[:8] + ".json")
            try:
                smoke(target)
                ok = True
            except Exception:
                ok = False
            dump(
                path,
                dict(
                    version=VERSION,
                    windowsBuild=sys.getwindowsversion().build,
                    checks=results,
                    serviceOK=ok,
                ),
            )
            print("脱敏文件仅保存在本地", path)
    if a.action in ("install", "uninstall"):
        change(target, a.action == "uninstall", files, profile)
    elif a.action == "verify":
        smoke(target)
        old = load(target / "installed.json").get("dsh")
        if old:
            DshProfile(target, profile or old["profile"], old).verify()
        elif profile:
            raise ValueError("此安装未配置 DSH")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(
            "操作未完成。",
            str(e)[:260]
            if isinstance(e, ValueError)
            and not isinstance(e, (json.JSONDecodeError, tomllib.TOMLDecodeError))
            else type(e).__name__,
            "请查看使用说明中的排障步骤。",
        )
        sys.exit(1)
