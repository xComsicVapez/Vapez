"""Target abstractions: the things osprobe exercises with inputs.

Three concrete kinds are supported, all built on the same :class:`ExecResult`
contract so the fuzzer and agent treat them uniformly:

* :class:`CommandTarget` — runs a program, feeding the input over stdin or via a
  file whose path replaces an ``@@`` placeholder in the argv. This covers a
  parser, a userland binary, or a QEMU command line that boots your kernel with
  the input attached (see :func:`qemu_kernel_target`).
* :class:`NetworkTarget` — opens a TCP connection, sends the input, and judges
  liveness with a follow-up health probe so a service that dies is detected.
* :class:`SourceTarget` — a source tree to review rather than execute; it does
  not run inputs and is consumed by the review/analysis path.

Crash detection combines process signals, non-zero/known-bad exit codes, output
markers (kernel panics, sanitizer reports, segfaults), and timeouts (hangs).
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Output substrings that strongly indicate a crash even when the exit code lies.
CRASH_MARKERS = [
    re.compile(rb"kernel panic", re.IGNORECASE),
    re.compile(rb"\bpanic\b", re.IGNORECASE),
    re.compile(rb"general protection fault", re.IGNORECASE),
    re.compile(rb"segmentation fault", re.IGNORECASE),
    re.compile(rb"stack smashing detected", re.IGNORECASE),
    re.compile(rb"AddressSanitizer", re.IGNORECASE),
    re.compile(rb"UndefinedBehaviorSanitizer", re.IGNORECASE),
    re.compile(rb"double free or corruption", re.IGNORECASE),
    re.compile(rb"Unable to handle kernel", re.IGNORECASE),
    re.compile(rb"Oops:", re.IGNORECASE),
    # Apple-style systems: Mach exceptions, crash-report headers, Swift traps,
    # uncaught Objective-C exceptions, and kernel traps.
    re.compile(rb"\bEXC_(?:BAD_ACCESS|BAD_INSTRUCTION|BREAKPOINT|CRASH|ARITHMETIC|GUARD)\b"),
    re.compile(rb"Thread \d+ Crashed"),
    re.compile(rb"Terminating app due to uncaught exception", re.IGNORECASE),
    re.compile(rb"Fatal error:.*\bline \d+"),
    re.compile(rb"Kernel trap at", re.IGNORECASE),
    re.compile(rb"Illegal instruction: \d+"),
]

DEFAULT_SOURCE_GLOBS = [
    "**/*.c", "**/*.h", "**/*.cc", "**/*.cpp", "**/*.hpp", "**/*.m", "**/*.mm",
    "**/*.swift", "**/*.rs", "**/*.S", "**/*.s", "**/*.asm",
]

STATUS_OK = "ok"
STATUS_CRASH = "crash"
STATUS_HANG = "hang"
STATUS_ERROR = "error"


@dataclass
class ExecResult:
    """Outcome of exercising a target with a single input."""

    status: str
    returncode: int | None = None
    signal: str | None = None
    duration: float = 0.0
    output: bytes = b""
    detail: str = ""

    @property
    def is_crash(self) -> bool:
        return self.status in (STATUS_CRASH, STATUS_HANG)

    def output_text(self, limit: int = 4000) -> str:
        return self.output[:limit].decode("utf-8", "replace")


def _signal_name(returncode: int) -> str | None:
    if returncode is None or returncode >= 0:
        return None
    try:
        import signal

        return signal.Signals(-returncode).name
    except (ValueError, ImportError):
        return f"SIG{-returncode}"


def _scan_markers(output: bytes) -> str | None:
    for pat in CRASH_MARKERS:
        if pat.search(output):
            return pat.pattern.decode("utf-8", "replace")
    return None


@dataclass
class Target:
    """Base class. Subclasses implement :meth:`exercise`."""

    name: str

    kind: str = field(default="base", init=False)

    def exercise(self, data: bytes) -> ExecResult:  # pragma: no cover - abstract
        raise NotImplementedError

    def spec(self) -> dict[str, Any]:  # pragma: no cover - abstract
        raise NotImplementedError

    @classmethod
    def from_spec(cls, name: str, kind: str, spec: dict[str, Any]) -> "Target":
        if kind == CommandTarget.kind:
            return CommandTarget(name=name, **spec)
        if kind == NetworkTarget.kind:
            return NetworkTarget(name=name, **spec)
        if kind == SourceTarget.kind:
            return SourceTarget(name=name, **spec)
        raise ValueError(f"unknown target kind: {kind}")


@dataclass
class CommandTarget(Target):
    """Run a command, delivering the fuzz input over stdin or a file.

    ``argv`` is the command to run. Any occurrence of the placeholder ``@@``
    (including inside a larger argument such as ``file=@@,format=raw``) is
    replaced with the path of a temporary file holding the input; otherwise
    the input is written to the process's stdin. Crash/hang detection uses the
    exit signal, the configured ``crash_exit_codes``, output markers, and the
    ``timeout``.
    """

    argv: list[str] = field(default_factory=list)
    timeout: float = 5.0
    crash_exit_codes: list[int] = field(default_factory=list)
    cwd: str | None = None
    env: dict[str, str] | None = None
    kind: str = field(default="command", init=False)

    FILE_PLACEHOLDER = "@@"

    def spec(self) -> dict[str, Any]:
        return {
            "argv": self.argv,
            "timeout": self.timeout,
            "crash_exit_codes": self.crash_exit_codes,
            "cwd": self.cwd,
            "env": self.env,
        }

    def exercise(self, data: bytes) -> ExecResult:
        uses_file = any(self.FILE_PLACEHOLDER in a for a in self.argv)
        tmp_path: str | None = None
        start = time.monotonic()
        try:
            if uses_file:
                fd, tmp_path = tempfile.mkstemp(prefix="osprobe-", suffix=".input")
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                argv = [a.replace(self.FILE_PLACEHOLDER, tmp_path) for a in self.argv]
                stdin_data: bytes | None = None
            else:
                argv = list(self.argv)
                stdin_data = data

            run_env = {**os.environ, **self.env} if self.env else None
            try:
                proc = subprocess.run(
                    argv,
                    input=stdin_data,
                    capture_output=True,
                    timeout=self.timeout,
                    cwd=self.cwd,
                    env=run_env,
                )
            except subprocess.TimeoutExpired as exc:
                output = (exc.stdout or b"") + (exc.stderr or b"")
                return ExecResult(
                    status=STATUS_HANG,
                    duration=time.monotonic() - start,
                    output=output,
                    detail=f"timed out after {self.timeout}s",
                )
            except FileNotFoundError as exc:
                return ExecResult(status=STATUS_ERROR, detail=str(exc))

            duration = time.monotonic() - start
            output = proc.stdout + proc.stderr
            marker = _scan_markers(output)
            sig = _signal_name(proc.returncode)
            if sig is not None:
                return ExecResult(STATUS_CRASH, proc.returncode, sig, duration, output,
                                  f"terminated by signal {sig}")
            if marker is not None:
                return ExecResult(STATUS_CRASH, proc.returncode, None, duration, output,
                                  f"crash marker in output: {marker}")
            if proc.returncode in self.crash_exit_codes:
                return ExecResult(STATUS_CRASH, proc.returncode, None, duration, output,
                                  f"exit code {proc.returncode} flagged as crash")
            return ExecResult(STATUS_OK, proc.returncode, None, duration, output)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)


@dataclass
class NetworkTarget(Target):
    """Send the input to a TCP service and verify it is still alive afterward."""

    host: str = "127.0.0.1"
    port: int = 0
    connect_timeout: float = 3.0
    read_timeout: float = 2.0
    send_prefix_hex: str = ""
    kind: str = field(default="network", init=False)

    def spec(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "port": self.port,
            "connect_timeout": self.connect_timeout,
            "read_timeout": self.read_timeout,
            "send_prefix_hex": self.send_prefix_hex,
        }

    def _health_ok(self) -> bool:
        try:
            with socket.create_connection((self.host, self.port), timeout=self.connect_timeout):
                return True
        except OSError:
            return False

    def exercise(self, data: bytes) -> ExecResult:
        start = time.monotonic()
        prefix = bytes.fromhex(self.send_prefix_hex) if self.send_prefix_hex else b""
        payload = prefix + data
        output = b""
        try:
            with socket.create_connection((self.host, self.port), timeout=self.connect_timeout) as sock:
                sock.settimeout(self.read_timeout)
                sock.sendall(payload)
                try:
                    output = sock.recv(8192)
                except socket.timeout:
                    output = b""
        except ConnectionRefusedError:
            return ExecResult(STATUS_ERROR, duration=time.monotonic() - start,
                              detail="connection refused (is the service running?)")
        except OSError as exc:
            # A reset or broken pipe mid-exchange is a strong crash signal.
            if not self._health_ok():
                return ExecResult(STATUS_CRASH, duration=time.monotonic() - start,
                                  detail=f"service died during exchange: {exc}")
            return ExecResult(STATUS_OK, duration=time.monotonic() - start,
                              detail=f"transient socket error: {exc}")

        duration = time.monotonic() - start
        if not self._health_ok():
            return ExecResult(STATUS_CRASH, duration=duration, output=output,
                              detail="service stopped accepting connections after input")
        return ExecResult(STATUS_OK, duration=duration, output=output)


@dataclass
class SourceTarget(Target):
    """A source tree to review. Not executed; consumed by the review path."""

    path: str = "."
    include_globs: list[str] = field(default_factory=lambda: list(DEFAULT_SOURCE_GLOBS))
    kind: str = field(default="source", init=False)

    def spec(self) -> dict[str, Any]:
        return {"path": self.path, "include_globs": self.include_globs}

    def exercise(self, data: bytes) -> ExecResult:
        raise TypeError("source targets are reviewed, not executed")

    def iter_files(self):
        root = Path(self.path)
        seen: set[Path] = set()
        for pattern in self.include_globs:
            for p in root.glob(pattern):
                if p.is_file() and p not in seen:
                    seen.add(p)
                    yield p


def qemu_kernel_target(
    name: str,
    kernel: str,
    *,
    qemu: str = "qemu-system-x86_64",
    extra_args: list[str] | None = None,
    timeout: float = 10.0,
) -> CommandTarget:
    """Build a :class:`CommandTarget` that boots a kernel in QEMU with the input.

    The input is written to a file and passed as a raw drive (``-drive``) so the
    kernel can read it; serial output is routed to stdout so panic markers are
    visible to crash detection. ``-no-reboot`` turns a triple fault into an exit
    instead of a reboot loop. Tune ``extra_args`` for your kernel's boot needs.
    """
    argv = [
        qemu,
        "-kernel", kernel,
        "-drive", f"file={CommandTarget.FILE_PLACEHOLDER},format=raw,if=ide",
        "-serial", "stdio",
        "-display", "none",
        "-no-reboot",
        *(extra_args or []),
    ]
    return CommandTarget(name=name, argv=argv, timeout=timeout)
