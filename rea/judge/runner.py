from __future__ import annotations

import math
import os
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class JudgeResult:
    case: str
    verdict: str
    elapsed_seconds: float
    memory_limit_mb: int
    message: str = ""


def _preexec_limits(memory_mb: int, time_limit: float, output_limit_mb: int):
    # Called only on POSIX, in the child immediately before exec.
    import resource

    memory = memory_mb * 1024 * 1024
    output = output_limit_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    cpu = max(1, math.ceil(time_limit))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (output, output))


def _windows_job_limit(process: subprocess.Popen, memory_mb: int):
    """Attach the process to a Windows Job Object with a per-process memory cap."""
    import ctypes
    from ctypes import wintypes

    SIZE_T = ctypes.c_size_t
    ULONG_PTR = ctypes.c_size_t
    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount"
        )]
    class BASIC_LIMIT(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", SIZE_T),
            ("MaximumWorkingSetSize", SIZE_T),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ULONG_PTR),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]
    class EXTENDED_LIMIT(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BASIC_LIMIT),
            ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", SIZE_T),
            ("JobMemoryLimit", SIZE_T),
            ("PeakProcessMemoryUsed", SIZE_T),
            ("PeakJobMemoryUsed", SIZE_T),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
    info = EXTENDED_LIMIT()
    info.BasicLimitInformation.LimitFlags = 0x00000100 | 0x00002000  # PROCESS_MEMORY, KILL_ON_JOB_CLOSE
    info.ProcessMemoryLimit = memory_mb * 1024 * 1024
    if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        error = ctypes.get_last_error()
        kernel32.CloseHandle(job)
        raise OSError(error, "SetInformationJobObject failed")
    if not kernel32.AssignProcessToJobObject(job, wintypes.HANDLE(int(process._handle))):
        error = ctypes.get_last_error()
        kernel32.CloseHandle(job)
        raise OSError(error, "AssignProcessToJobObject failed")
    return job, kernel32


def _kill_process(process: subprocess.Popen) -> None:
    if os.name == "nt":
        process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _read_output(stream, limit_mb: int) -> bytes:
    stream.flush()
    size = stream.tell()
    if size > limit_mb * 1024 * 1024:
        raise OverflowError("output limit exceeded")
    stream.seek(0)
    return stream.read()


def run_case(
    source: Path,
    input_path: Path,
    expected_path: Path,
    *,
    time_limit: float = 2.0,
    memory_limit_mb: int = 256,
    output_limit_mb: int = 16,
) -> JudgeResult:
    source = source.resolve()
    input_path = input_path.resolve()
    expected_path = expected_path.resolve()
    case = input_path.stem

    if not source.is_file() or not input_path.is_file() or not expected_path.is_file():
        return JudgeResult(case, "CONFIG_ERROR", 0.0, memory_limit_mb, "source/input/expected file missing")

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    with tempfile.TemporaryDirectory(prefix="rea-judge-") as cache_dir:
        env["PYTHONPYCACHEPREFIX"] = cache_dir
        compile_cmd = [sys.executable, "-m", "py_compile", str(source)]
        compiled = subprocess.run(compile_cmd, capture_output=True, text=True, env=env)
        if compiled.returncode != 0:
            return JudgeResult(case, "CE", 0.0, memory_limit_mb, compiled.stderr.strip()[-2000:])

        command = [sys.executable, "-I", str(source)]
        start = time.perf_counter()
        job = None
        kernel32 = None
        with tempfile.TemporaryFile() as stdout_file, tempfile.TemporaryFile() as stderr_file:
            kwargs = {}
            if os.name == "nt":
                kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
            else:
                kwargs["preexec_fn"] = _preexec_limits(memory_limit_mb, time_limit, output_limit_mb)
                kwargs["start_new_session"] = True
            try:
                process = subprocess.Popen(
                    command, stdin=subprocess.PIPE, stdout=stdout_file,
                    stderr=stderr_file, env=env, **kwargs
                )
                if os.name == "nt":
                    job, kernel32 = _windows_job_limit(process, memory_limit_mb)
                input_data = input_path.read_bytes()
                try:
                    process.communicate(input=input_data, timeout=time_limit)
                except subprocess.TimeoutExpired:
                    _kill_process(process)
                    process.wait()
                    return JudgeResult(case, "TLE", time.perf_counter() - start, memory_limit_mb)
                elapsed = time.perf_counter() - start
                try:
                    actual = _read_output(stdout_file, output_limit_mb)
                except OverflowError:
                    return JudgeResult(case, "OLE", elapsed, memory_limit_mb, "stdout exceeded configured limit")
                stderr_file.seek(0)
                error_text = stderr_file.read(2000).decode("utf-8", errors="replace")
                if process.returncode != 0:
                    if os.name != "nt" and process.returncode in (-signal.SIGKILL, -signal.SIGSEGV):
                        verdict = "MLE" if process.returncode == -signal.SIGKILL else "RE"
                    else:
                        verdict = "RE"
                    return JudgeResult(case, verdict, elapsed, memory_limit_mb, error_text.strip())
            except OSError as exc:
                return JudgeResult(case, "JUDGE_ERROR", time.perf_counter() - start, memory_limit_mb, str(exc))
            finally:
                if job and kernel32:
                    kernel32.CloseHandle(job)

    expected = expected_path.read_bytes()
    # BOJ's default checker generally treats runs of whitespace as equivalent.
    if actual.split() == expected.split():
        return JudgeResult(case, "AC", elapsed, memory_limit_mb)
    return JudgeResult(case, "WA", elapsed, memory_limit_mb, "output differs from expected output")


def run_suite(
    source: Path,
    tests_dir: Path,
    *,
    time_limit: float = 2.0,
    memory_limit_mb: int = 256,
    output_limit_mb: int = 16,
) -> list[JudgeResult]:
    inputs = sorted(tests_dir.glob("*.in"))
    if not inputs:
        raise ValueError(f"No .in test files found in {tests_dir}")
    results = []
    for input_path in inputs:
        expected_path = input_path.with_suffix(".out")
        results.append(run_case(
            source, input_path, expected_path,
            time_limit=time_limit,
            memory_limit_mb=memory_limit_mb,
            output_limit_mb=output_limit_mb,
        ))
        if results[-1].verdict not in ("AC",):
            # Keep checking remaining cases so the report shows all failures.
            continue
    return results
