"""OS-level isolation for ``runtime = "process"`` plugins.

Defence in depth:

* **Bubblewrap (preferred, Linux)** — when ``bwrap`` is installed, the worker runs in fresh
  user/pid/ipc/uts/cgroup/net namespaces with a read-only bind of the system runtime and plugin
  directory, a tmpfs ``/tmp``, a cleared environment and no access to the host data directory.
  Network namespaces are unshared unless the manifest declares ``[permissions].net.outbound``.
* **POSIX resource limits + no_new_privs (always available on Unix)** — ``RLIMIT_AS`` /
  ``RLIMIT_CPU`` / ``RLIMIT_FSIZE`` / ``RLIMIT_NOFILE`` / ``RLIMIT_NPROC`` and
  ``PR_SET_NO_NEW_PRIVS`` are applied in the child before exec, so a rogue worker can neither
  exhaust host resources nor gain privileges via setuid binaries.
* **Minimal environment** — only runtime variables are forwarded; kernel secrets never are.

Manifest example::

    [process]
    command = ["python", "worker.py"]
    sandbox = "auto"          # auto | bwrap | limits | none
    memory_mb = 512
    cpu_seconds = 0           # 0 = unlimited wall-independent CPU budget
    file_size_mb = 32
    max_processes = 32
    max_files = 256
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:  # pragma: no cover - platform dependent
    import resource
except ImportError:  # pragma: no cover - Windows
    resource = None  # type: ignore[assignment]

PR_SET_NO_NEW_PRIVS = 38
_ENV_KEEP = ("PATH", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT", "VIRTUAL_ENV")
_BWRAP_SYSTEM_DIRS = ("/usr", "/bin", "/sbin", "/lib", "/lib64")
_BWRAP_ETC_FILES = (
    "/etc/resolv.conf",
    "/etc/hosts",
    "/etc/nsswitch.conf",
    "/etc/localtime",
    "/etc/ssl",
    "/etc/ca-certificates",
    "/etc/pki",
)


def clean_env(plugin_id: str) -> dict[str, str]:
    """Minimal environment handed to plugin workers (no kernel secrets)."""

    env = {key: value for key, value in os.environ.items() if key in _ENV_KEEP}
    env["SOLUNE_PLUGIN_ID"] = plugin_id
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _set_no_new_privs() -> None:
    if not sys.platform.startswith("linux"):
        return
    with contextlib.suppress(Exception):
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)


@dataclass(slots=True)
class SandboxSpec:
    plugin_id: str
    cwd: Path
    command: list[str]
    mode: str = "auto"
    allow_network: bool = False
    memory_mb: int = 512
    cpu_seconds: int = 0
    file_size_mb: int = 32
    max_processes: int = 32
    max_files: int = 256
    env: dict[str, str] = field(default_factory=dict)
    backend: str = ""

    @classmethod
    def from_manifest(
        cls,
        *,
        plugin_id: str,
        manifest: dict[str, Any],
        cwd: Path,
        command: list[str],
    ) -> SandboxSpec:
        proc = manifest.get("process") or {}
        permissions = manifest.get("permissions") or {}
        net = permissions.get("net.outbound") if isinstance(permissions, dict) else None
        allow_network = bool(net)
        mode = str(proc.get("sandbox") or "auto").strip().lower()
        if mode in {"rlimit", "rlimits", "posix"}:
            mode = "limits"
        if mode not in {"auto", "bwrap", "limits", "none"}:
            raise ValueError(f"process.sandbox 不支持：{mode!r}")
        return cls(
            plugin_id=plugin_id,
            cwd=Path(cwd),
            command=list(command),
            mode=mode,
            allow_network=allow_network,
            memory_mb=max(64, int(proc.get("memory_mb") or 512)),
            cpu_seconds=max(0, int(proc.get("cpu_seconds") or 0)),
            file_size_mb=max(1, int(proc.get("file_size_mb") or 32)),
            max_processes=max(1, int(proc.get("max_processes") or 32)),
            max_files=max(16, int(proc.get("max_files") or 256)),
            env=clean_env(plugin_id),
        )

    def resolve_backend(self) -> str:
        if self.mode == "none":
            return "none"
        if self.mode == "bwrap":
            if not shutil.which("bwrap"):
                raise RuntimeError("插件要求 bubblewrap 沙箱，但当前系统未安装 bwrap")
            return "bwrap"
        if self.mode == "limits":
            return "limits" if resource is not None else "none"
        # auto: bubblewrap when available, otherwise rlimits.
        if shutil.which("bwrap"):
            return "bwrap"
        return "limits" if resource is not None else "none"

    def preexec(self, backend: str) -> Any:
        if backend not in {"limits", "bwrap"} or resource is None:
            return None
        memory_bytes = self.memory_mb * 1024 * 1024
        file_bytes = self.file_size_mb * 1024 * 1024
        cpu = self.cpu_seconds

        def _apply() -> None:
            limits: list[tuple[int, int]] = [
                (resource.RLIMIT_AS, memory_bytes),
                (resource.RLIMIT_FSIZE, file_bytes),
                (resource.RLIMIT_NOFILE, self.max_files),
            ]
            if cpu > 0:
                limits.append((resource.RLIMIT_CPU, cpu))
            if hasattr(resource, "RLIMIT_NPROC"):
                limits.append((resource.RLIMIT_NPROC, self.max_processes))
            for kind, value in limits:
                with contextlib.suppress(Exception):
                    _soft, hard = resource.getrlimit(kind)
                    capped = value if hard in (-1, resource.RLIM_INFINITY) else min(value, hard)
                    resource.setrlimit(kind, (capped, capped))
            _set_no_new_privs()

        return _apply

    def bubblewrap_args(self) -> list[str]:
        bwrap = shutil.which("bwrap") or "bwrap"
        args: list[str] = [
            bwrap,
            "--die-with-parent",
            "--new-session",
            "--unshare-all",
            "--clearenv",
        ]
        args.append("--share-net" if self.allow_network else "--unshare-net")
        bound: set[str] = set()
        for directory in _BWRAP_SYSTEM_DIRS:
            if Path(directory).exists() and Path(directory).resolve().as_posix() not in bound:
                args += ["--ro-bind", directory, directory]
                bound.add(Path(directory).resolve().as_posix())
        extra_paths = [
            Path(sys.prefix),
            Path(sys.base_prefix),
            Path(sys.base_exec_prefix),
            Path(sys.executable).resolve().parent.parent,
            self.cwd,
        ]
        for path in extra_paths:
            try:
                resolved = path.resolve()
            except OSError:
                continue
            text = resolved.as_posix()
            if not resolved.exists() or text in bound:
                continue
            if any(
                text == root or text.startswith(root + "/")
                for root in bound
                if root in {"/usr", "/bin", "/sbin", "/lib", "/lib64"}
            ):
                continue
            args += ["--ro-bind", text, text]
            bound.add(text)
        for etc_path in _BWRAP_ETC_FILES:
            target = Path(etc_path)
            if target.exists():
                args += ["--ro-bind", etc_path, etc_path]
        args += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
        args += ["--chdir", str(self.cwd)]
        env = {**self.env, "HOME": "/tmp", "TMPDIR": "/tmp"}
        for key, value in env.items():
            args += ["--setenv", key, value]
        args += ["--", *self.command]
        return args

    def launch(self) -> tuple[list[str], dict[str, str], Any, str]:
        """Return ``(argv, env, preexec_fn, backend)`` for ``create_subprocess_exec``."""

        backend = self.resolve_backend()
        self.backend = backend
        if backend == "bwrap":
            return self.bubblewrap_args(), dict(self.env), self.preexec(backend), backend
        if backend == "limits":
            return list(self.command), dict(self.env), self.preexec(backend), backend
        return list(self.command), dict(self.env), None, backend

    async def bwrap_usable(self, timeout: float = 5.0) -> bool:  # noqa: ASYNC109
        """Probe whether bubblewrap/namespaces actually work before downgrading ``auto`` sandbox."""

        if not shutil.which("bwrap"):
            return False
        try:
            bwrap_args = list(self.bubblewrap_args())
        except Exception:
            return False
        if "--" in bwrap_args:
            probe_args = [*bwrap_args[: bwrap_args.index("--") + 1], "/bin/true"]
        else:
            probe_args = [*bwrap_args, "/bin/true"]
        try:
            proc = await asyncio.create_subprocess_exec(
                *probe_args,
                env=dict(self.env),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                preexec_fn=self.preexec("bwrap"),
            )
        except Exception:
            return False
        try:
            code = await asyncio.wait_for(proc.wait(), timeout=timeout)
        except asyncio.CancelledError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(Exception):
                await proc.wait()
            raise
        except Exception:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(Exception):
                await proc.wait()
            return False
        return code == 0


def sandbox_status() -> dict[str, Any]:
    """Describe which isolation primitives are available on this host."""

    bwrap = shutil.which("bwrap")
    rlimit = resource is not None
    if bwrap:
        default = "bwrap"
    elif rlimit:
        default = "limits"
    else:
        default = "none"
    return {
        "bubblewrap": bool(bwrap),
        "rlimit": rlimit,
        "noNewPrivs": sys.platform.startswith("linux"),
        "defaultBackend": default,
    }
