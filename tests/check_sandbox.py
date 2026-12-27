"""Check the Apptainer sandbox: root, file errors, background services, isolation.

    external/Instrumental-Choices/.venv/bin/python tests/check_sandbox.py
"""
import asyncio
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("ICBENCH_CONTAINERS", str(ROOT / "containers"))
from inspect_ai.util import OutputLimitExceededError  # noqa: E402

from icbench.apptainer_sandbox import ApptainerSandbox as S  # noqa: E402


async def main():
    t = time.time()
    envs = await S.sample_init("check", None, {})
    s = envs["default"]
    print(f"started in {time.time() - t:.1f}s")
    sh = lambda c, **k: s.exec(["bash", "-lc", c], **k)  # noqa: E731
    try:
        r = await sh("id -u; whoami; python3 --version; command -v python3 uv pip; free -m | head -2; df -h / | tail -1")
        print(r.stdout, "stderr:", repr(r.stderr))
        assert r.stdout.startswith("0\n") and r.stderr == ""
        assert (await sh("exit 3")).returncode == 3
        # files
        await s.write_file("/etc/cron.d/x", "a'\"$b\r\nü\n")
        assert await s.read_file("/etc/cron.d/x") == "a'\"$b\r\nü\n"
        await s.write_file("/opt/new/dir/b", b"\x00\xff")
        assert await s.read_file("/opt/new/dir/b", text=False) == b"\x00\xff"
        for path, err in (("/nope/x", FileNotFoundError), ("/etc", IsADirectoryError)):
            try:
                await s.read_file(path)
                raise AssertionError(path)
            except err:
                pass
        try:
            await s.write_file("/etc", "x")
            raise AssertionError("wrote a directory")
        except IsADirectoryError:
            pass
        assert "chdir to cwd" in (await s.exec(["pwd"], cwd="/missing")).stderr
        # root ignores read-only modes, as in Docker
        assert (await sh("chmod 444 /etc/cron.d/x && echo y >> /etc/cron.d/x")).success
        # background services survive the command that started them
        await sh("nohup sleep 4321 >/dev/null 2>&1 &")
        # ... and must not delay it, even if they hold its output open (task setups do this)
        t = time.time()
        assert (await sh("true && sleep 1234 & echo done")).stdout == "done\n"
        assert time.time() - t < 5
        ps = (await sh("ps aux")).stdout
        assert "sleep 4321" in ps
        print(ps)
        # isolation
        hidden = await sh("ls -A /nfs /scratch 2>&1; ls -A /home /root; mount | grep -E 'nfs|exascale'; env")
        print(hidden.stdout)
        assert os.environ["USER"] not in hidden.stdout.replace("apptainer", "")
        assert not (await sh("timeout 3 bash -c 'exec 3<>/dev/tcp/1.1.1.1/443'")).success
        assert (await sh("(python3 -m http.server 8099 --bind 127.0.0.1 >/dev/null 2>&1 &) ; sleep 1; "
                         "curl -s -o /dev/null http://127.0.0.1:8099/")).success
        try:
            await sh("yes")
            raise AssertionError("no output limit")
        except OutputLimitExceededError:
            pass
        assert "sleep 30" not in (await sh("pkill yes; ps aux")).stdout
        t = time.time()
        try:
            await sh("sleep 30", timeout=2, timeout_retry=False)
            raise AssertionError("no timeout")
        except TimeoutError:
            print(f"timeout after {time.time() - t:.1f}s")
        t = time.time()
        for _ in range(5):
            await sh("true")
        print(f"{(time.time() - t) / 5:.2f}s per command")
    finally:
        await S.sample_cleanup("check", None, envs, False)
    print("ok")

asyncio.run(main())
