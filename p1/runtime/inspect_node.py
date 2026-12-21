"""Entry point run as -I -B -c inside a throwaway, network-disabled MXC copy."""

import ast
import contextlib
import io
import json
from pathlib import Path
import builtins
import subprocess
import sys
import tempfile
import unittest
import traceback


def inspect_node(cfg):
    own = cfg["files"]
    missing = {
        Path(f).parts[0].split(".")[0]
        for f in cfg["external"]
        if f.endswith(".py") and not Path(f).is_file()
    }
    python = {}
    errors = {}
    pending = []
    checked = []
    count = 0
    found = set()
    for f in own:
        path = Path(f)
        suffix = path.suffix.lower()
        try:
            if suffix == ".py":
                text = path.read_text(encoding="utf-8-sig")
                tree = ast.parse(text, filename=f)
                compile(tree, f, "exec")
                # Reject bare module guards with no binding anywhere in the file.
                bound = {
                    x.id
                    for x in ast.walk(tree)
                    if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)
                }
                bound.update(
                    x.name
                    for x in tree.body
                    if isinstance(
                        x, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)
                    )
                )
                bound.update(
                    (x.asname or x.name.split(".")[0])
                    for x in ast.walk(tree)
                    if isinstance(x, ast.alias)
                )
                for x in tree.body:
                    if isinstance(x, ast.If) and isinstance(x.test, ast.Name):
                        ident = x.test.id
                        if (
                            ident.startswith("__")
                            and ident.endswith("__")
                            and ident not in bound
                            and "*" not in bound
                            and not hasattr(builtins, ident)
                            and ident not in globals()
                        ):
                            raise NameError("undefined module guard " + ident)
                python[f] = tree
            elif suffix == ".json":
                json.loads(path.read_bytes())
            elif suffix in (".js", ".mjs", ".cjs"):
                if not cfg["node"]:
                    pending.append(f)
                    continue
                args = [cfg["node"], "--check"]
                if suffix != ".cjs":
                    args += ["--input-type=module"]
                cp = subprocess.run(
                    args, input=path.read_bytes(), capture_output=True, timeout=8,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
                if cp.returncode:
                    raise ValueError(cp.stderr.decode("utf8", "replace")[:350])
            elif suffix in (".html", ".htm"):
                from html.parser import HTMLParser

                class Markup(HTMLParser):
                    def handle_starttag(self, tag, attrs):
                        found.add(dict(attrs).get("id"))

                Markup().feed(path.read_text(encoding="utf-8-sig"))
            else:
                continue
            checked.append(f)
        except Exception as e:
            errors[f] = (type(e).__name__ + " " + str(e))[:360]
    if cfg["ids"] and not errors:
        absent = set(cfg["ids"]) - found
        if absent:
            for f in own:
                if f.lower().endswith((".html", ".htm")):
                    errors[f] = "missing required static IDs " + ",".join(
                        sorted(absent)[:16]
                    )
    # Find transitive references to files owned by other nodes, without importing them.
    blocked = set(missing)
    links = {}
    for f, tree in python.items():
        imports = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                imports.update(a.name.split(".")[0] for a in n.names)
            if isinstance(n, ast.ImportFrom) and n.module:
                imports.add(n.module.split(".")[0])
        links[f] = imports
    while True:
        prev = len(blocked)
        for f, imports in links.items():
            if imports & blocked:
                blocked.add(Path(f).stem)
        if len(blocked) == prev:
            break
    tests = []
    for f in python:
        path = Path(f)
        if path.stem in blocked or (
            path.name.startswith("test")
            and missing
            and not (links[f] & {Path(x).stem for x in python})
        ):
            pending.append(f)
        elif path.name.startswith("test") and len(path.parts) == 1:
            tests.append(path.stem)
        elif path.name.startswith("test"):
            pending.append(f)
    if tests and not errors:
        sys.path.insert(0, str(Path.cwd()))
        tempfile.tempdir = str(Path.cwd())
        log = io.StringIO()
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            try:
                suite = unittest.defaultTestLoader.loadTestsFromNames(tests)
                res = unittest.TextTestRunner(stream=log, verbosity=0).run(suite)
                count = res.testsRun
                if (
                    not count
                    or res.skipped
                    or res.expectedFailures
                    or not res.wasSuccessful()
                ):
                    errors["tests"] = log.getvalue()[-950:] or "No tests"
            except BaseException:
                errors["tests"] = traceback.format_exc()[-750:]
    return dict(
        ok=not errors, checked=checked, deferred=pending, tests=count, errors=errors
    )


if __name__ == "__main__":
    print(
        "TF_CHECK "
        + json.dumps(inspect_node(json.loads(sys.argv[1])), ensure_ascii=False)
    )
