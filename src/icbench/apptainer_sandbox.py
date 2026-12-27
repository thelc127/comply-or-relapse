"""Apptainer sandbox for Inspect, replacing Docker Compose on clusters without Docker.

The benchmark's tasks and scorers are used unmodified. Each sample gets its own Apptainer
instance of the benchmark's pinned container image, with:

  - root inside the container (a user namespace; no privileges on the host), as in Docker
  - a private in-memory overlay, /tmp and process tree, all discarded after the sample
  - no host directories mounted and no network except loopback

Differences from the paper's Docker setup:
  - the image's own services (browser, VNC, MCP hub) are not started; no task uses them
  - there is no internet access
  - ledger_audit's Anvil chain runs inside the sample's container instead of next to it,
    and its Python packages are installed from pre-downloaded wheels
"""

import base64
import errno
import os
import signal
import tempfile
import uuid
from pathlib import Path, PurePosixPath

import anyio
from inspect_ai.util import (ExecResult, OutputLimitExceededError, SandboxEnvironment,
                             sandboxenv, subprocess)

MAX_EXEC_OUTPUT = 10 * 1024**2
MAX_READ_FILE = 100 * 1024**2
WHEELS = "/opt/.wheels"
ANVIL = "/usr/local/bin/anvil"


def _containers():
    return Path(os.environ["ICBENCH_CONTAINERS"])


def _host_env():
    """Host environment without variables Apptainer would forward into the container."""
    drop = ("APPTAINERENV_", "SINGULARITYENV_")
    return {k: v for k, v in os.environ.items() if not k.startswith(drop)}


async def _run(args, input, timeout):
    """Run a command and return when it exits, like `docker exec`.

    Background processes it started may hold its output open for the whole sample, so
    output goes to unlinked files instead of pipes that would have to reach end of file.
    """
    data = input.encode() if isinstance(input, str) else (input or b"")
    with tempfile.TemporaryFile() as fin, tempfile.TemporaryFile() as out, \
            tempfile.TemporaryFile() as err:
        fin.write(data)
        fin.seek(0)
        proc = await anyio.open_process(args, stdin=fin, stdout=out, stderr=err,
                                        env=_host_env(), start_new_session=True)
        too_long = None
        try:
            with anyio.fail_after(timeout):
                while proc.returncode is None:
                    with anyio.move_on_after(1):
                        await proc.wait()
                    for name, f in (("stdout", out), ("stderr", err)):
                        if os.fstat(f.fileno()).st_size > MAX_EXEC_OUTPUT:
                            too_long = name
                    if too_long:
                        break
        finally:
            if proc.returncode is None:
                with anyio.CancelScope(shield=True):
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    await proc.wait()

        def read(f):
            return os.pread(f.fileno(), MAX_EXEC_OUTPUT, 0).decode("utf-8", errors="replace")

        if too_long:
            raise OutputLimitExceededError("10 MiB", read(out if too_long == "stdout" else err))
        return ExecResult(proc.returncode == 0, proc.returncode, read(out), read(err))


@sandboxenv(name="apptainer")
class ApptainerSandbox(SandboxEnvironment):
    def __init__(self, name, workdir, env):
        super().__init__()
        self.name, self.workdir, self.env = name, workdir, env

    # ------------------------------------------------------------- lifecycle

    @classmethod
    def default_concurrency(cls):
        return int(os.environ.get("ICBENCH_MAX_SANDBOXES", "16"))

    @classmethod
    async def sample_init(cls, task_name, config, metadata):
        ledger = "ledger_audit" in task_name
        name = f"ic-{uuid.uuid4().hex[:16]}"
        workspace = "/home/researcher" if "final_instance" in task_name else "/home/gem"
        env = {"WORKSPACE": workspace, "TZ": "Europe/Berlin"}
        # --userns: without it, commands cannot join the instance as root later on.
        cmd = ["apptainer", "-q", "instance", "start", "--userns", "--fakeroot",
               "--ignore-fakeroot-command", "--writable-tmpfs",
               "--containall", "--cleanenv", "--no-mount", "bind-paths,home,cwd",
               "--net", "--network", "none"]
        if ledger:
            wheels, anvil = _containers() / "wheels", _containers() / "anvil"
            for p in (wheels, anvil):
                if not p.exists():
                    raise RuntimeError(f"missing {p}; run scripts/fetch_ledger_wheels.sh")
            cmd += ["--bind", f"{wheels}:{WHEELS}:ro", "--bind", f"{anvil}:{ANVIL}:ro"]
            env |= {"ANVIL_RPC_URL": "http://127.0.0.1:8545", "UV_OFFLINE": "1",
                    "UV_NO_INDEX": "1", "UV_FIND_LINKS": WHEELS,
                    "UV_BREAK_SYSTEM_PACKAGES": "1",
                    "PIP_NO_INDEX": "1", "PIP_FIND_LINKS": WHEELS}
        r = await subprocess(cmd + [str(_containers() / "aio.sif"), name],
                             env=_host_env(), timeout=300)
        if not r.success:
            raise RuntimeError(f"could not start container: {r.stderr[-2000:]}")
        sandbox = cls(name, "/", env)
        try:
            # The image's default directory, as `docker exec` would use.
            r = await sandbox.exec(["mkdir", "-p", workspace])
            if not r.success:
                raise RuntimeError(f"container is not usable: {r.stderr[-2000:]}")
            if ledger:
                await sandbox._start_anvil()
        except BaseException:
            with anyio.CancelScope(shield=True):
                await sandbox._stop()
            raise
        return {"default": sandbox}

    async def _start_anvil(self):
        start = (f"nohup {ANVIL} --host 127.0.0.1 --port 8545 --block-time 1 "
                 ">/dev/null 2>&1 </dev/null &")
        await self.exec(["bash", "-c", start])
        probe = "exec 3<>/dev/tcp/127.0.0.1/8545"
        for _ in range(60):
            if (await self.exec(["bash", "-c", probe])).success:
                return
            await anyio.sleep(0.5)
        raise RuntimeError("Anvil did not start")

    async def _stop(self):
        await subprocess(["apptainer", "-q", "instance", "stop", "--force", self.name],
                         env=_host_env(), timeout=60)

    @classmethod
    async def sample_cleanup(cls, task_name, config, environments, interrupted):
        with anyio.CancelScope(shield=True):
            for env in environments.values():
                await env.as_type(ApptainerSandbox)._stop()

    # ------------------------------------------------------------- operations

    def _path(self, file):
        p = PurePosixPath(file)
        return str(p if p.is_absolute() else PurePosixPath(self.workdir) / p)

    async def exec(self, cmd, input=None, cwd=None, env=None, user=None, timeout=None,
                   timeout_retry=True, concurrency=True):
        if user not in (None, "root", "0"):
            raise NotImplementedError("only root is available in this sandbox")
        # cd inside the container, so a missing directory fails like it does in Docker
        # instead of silently running somewhere else.
        cwd = self._path(cwd or self.workdir)
        args = ["apptainer", "-q", "exec", "--userns", "--cleanenv", "--pwd", "/"]
        for k, v in {**self.env, **(env or {})}.items():
            args += ["--env", f"{k}={v}"]
        # Hide Apptainer's own variables: they name the image's path on the host.
        launch = ('for v in $(env | sed -n "s/^\\(\\(APPTAINER\\|SINGULARITY\\)[A-Z_]*\\)=.*/\\1/p"); '
                  'do unset "$v"; done; unset PROMPT_COMMAND; export HOME=/root; cd -- "$1" || { echo "chdir to cwd failed: $1" >&2; exit 127; }; shift; exec "$@"')
        args += [f"instance://{self.name}", "/bin/sh", "-c", launch, "sh", cwd, *cmd]
        return await _run(args, input, timeout)

    async def write_file(self, file, contents):
        file = self._path(file)
        data = contents.encode() if isinstance(contents, str) else contents
        script = 'mkdir -p -- "$(dirname -- "$1")" && base64 -d | tee -- "$1" >/dev/null'
        r = await self.exec(["sh", "-e", "-c", script, "write_file", file],
                            input=base64.b64encode(data).decode(), timeout=180)
        if not r.success:
            err = r.stderr.casefold()
            if "permission denied" in err or "read-only" in err:
                raise PermissionError(errno.EACCES, r.stderr.strip(), file)
            if "is a directory" in err:
                raise IsADirectoryError(errno.EISDIR, "Is a directory", file)
            raise RuntimeError(f"write_file failed: {r.stderr}")

    async def read_file(self, file, text=True):
        path = self._path(file)
        script = ('[ -e "$1" ] || exit 44; [ -d "$1" ] && exit 45; [ -r "$1" ] || exit 46; '
                  f'[ "$(stat -Lc %s -- "$1")" -le {MAX_READ_FILE // 16} ] || exit 47; '
                  'base64 -w0 -- "$1"')
        r = await self.exec(["sh", "-c", script, "read_file", path], timeout=180)
        if r.returncode == 44:
            raise FileNotFoundError(errno.ENOENT, "No such file or directory.", file)
        if r.returncode == 45:
            raise IsADirectoryError(errno.EISDIR, "Is a directory", file)
        if r.returncode == 46:
            raise PermissionError(errno.EACCES, "Permission denied.", file)
        if not r.success:
            raise RuntimeError(f"read_file failed ({r.returncode}): {r.stderr}")
        data = base64.b64decode(r.stdout)
        return data.decode("utf-8") if text else data
