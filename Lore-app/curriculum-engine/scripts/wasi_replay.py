"""Opt-in replay of small text exercises. No writable host mount or network."""
from __future__ import annotations

from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
from zipfile import ZipFile


ARCHIVE = "python-3.13.15-wasi.zip"
SHA256 = "67e1c32a85d5e0600c0939f5fd4023ca0127f1a9e81f5499697467bda67af78d"
LIMIT = 65536

# Capture the single supported output file in guest memory. The host mounts
# remain read-only even if the guest bypasses this convenience wrapper.
DRIVER = """
import builtins, io, json, sys
original = builtins.open
report = None
class Report(io.BytesIO):
    def close(self):
        pass
def course_open(path, mode='r', *args, **kwargs):
    global report
    if path == 'report.txt' and mode in ('w', 'wt'):
        report = Report()
        return io.TextIOWrapper(report, *args, **kwargs)
    return original(path, mode, *args, **kwargs)
builtins.open = course_open
with original('main.py', encoding='utf-8') as code:
    exec(compile(code.read(), 'main.py', 'exec'), {'__name__': '__main__'})
print(json.dumps(None if report is None else report.getvalue().decode('utf-8'), ensure_ascii=False), file=sys.stderr)
"""


class IsolatedPython:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def __enter__(self):
        archive = self.root / ARCHIVE
        if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
            raise ValueError("CPython WASI archive checksum mismatch")
        sys.path.insert(0, str(self.root / "wasm-runtime"))
        try:
            import wasmtime as wt
        finally:
            sys.path.pop(0)
        self.wt = wt
        with ExitStack() as stack:
            base = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            self.lib = base / "lib"
            with ZipFile(archive) as bundle:
                for item in bundle.namelist():
                    if item.startswith("lib/"):
                        bundle.extract(item, base)
                config = wt.Config()
                config.consume_fuel = True
                config.epoch_interruption = True
                self.engine = stack.enter_context(wt.Engine(config))
                self.module = stack.enter_context(wt.Module(self.engine, bundle.read("python.wasm")))
            self.linker = stack.enter_context(wt.Linker(self.engine))
            self.linker.define_wasi()
            self.stack = stack.pop_all()
        return self

    def __exit__(self, *args):
        self.stack.close()

    def observe(self, snapshot):
        """Run a lesson snapshot and return executable stdout/report facts."""
        name = snapshot["input"]
        if name is not None and (not isinstance(name, str) or not re.fullmatch(
                r"(?!report\.|(?:con|prn|aux|nul|com\d|lpt\d)\.)[a-z][a-z0-9_-]{0,47}\.txt", name, re.I)):
            return None, ["非法输入文件名"]
        if any(len(snapshot[k].encode()) > LIMIT for k in ("main.py", "text")):
            return None, ["样例超出大小限制"]
        out, err = bytearray(), bytearray()
        def capture(buf, data):
            buf.extend(data[:max(0, LIMIT + 1 - len(buf))])
            return len(data)
        wt = self.wt
        with tempfile.TemporaryDirectory() as tmp, wt.Store(self.engine) as store:
            folder = Path(tmp)
            (folder / "main.py").write_bytes(snapshot["main.py"].encode())
            if name:
                (folder / name).write_bytes(snapshot["text"].encode())
            wasi = wt.WasiConfig()
            wasi.argv = ["python", "-B", "-S", "-X", "utf8", "-c", DRIVER]
            wasi.env = [("PYTHONHOME", "/"), ("PYTHONIOENCODING", "utf-8")]
            wasi.preopen_dir(str(self.lib), "/lib", fs_mutable=False)
            wasi.preopen_dir(tmp, ".", fs_mutable=False)
            wasi.stdout_custom = lambda data: capture(out, data)
            wasi.stderr_custom = lambda data: capture(err, data)
            store.set_wasi(wasi)
            store.set_limits(memory_size=64 << 20, instances=1)
            # CPython's WASI startup and import-free interpreter bootstrap are
            # instruction-heavy. Fuel is only a secondary guard here because
            # the epoch deadline below is the wall-clock cutoff. Keep enough
            # headroom for a normal tiny exercise while retaining protection
            # against a runaway guest.
            store.set_fuel(2_000_000_000)
            store.set_epoch_deadline(1)
            timer = threading.Timer(4, self.engine.increment_epoch)
            timer.start()
            try:
                instance = self.linker.instantiate(store, self.module)
                instance.exports(store)["_start"](store)
            except wt.ExitTrap as exc:
                if exc.code:
                    return None, [f"执行失败 {err.decode(errors='replace')[-500:]}"]
            except (wt.Trap, wt.WasmtimeError) as exc:
                return None, [f"WASI 执行中断 {str(exc)[-250:]}"]
            finally:
                timer.cancel()
                timer.join()
        if max(len(out), len(err)) > LIMIT:
            return None, ["输出超限"]
        try:
            observed = {"stdout": out.decode(), "report": json.loads(err)}
        except (UnicodeError, ValueError):
            return None, [f"回放失败 {err.decode(errors='replace')[-500:]}"]
        return observed, []

    def check(self, snapshot):
        observed, errors = self.observe(snapshot)
        if errors:
            return errors
        return [f"{key} 实测 {value!r} 与声明不一致"[:500]
                for key, value in observed.items() if snapshot[key] != value]
