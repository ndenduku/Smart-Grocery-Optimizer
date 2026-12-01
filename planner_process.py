"""POSIX supervisor for trusted internal optimization tasks, not a security sandbox.

Memory is a sampled resident-set stop threshold, not a hard allocation ceiling.
The worker must not launch subprocesses; RSS monitoring covers its PID/threads.
"""
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import threading
import time


ROOT = Path(__file__).resolve().parent
_ACTIVE = threading.Lock()


@dataclass(frozen=True)
class ProcessLimits:
    wall_ms: int = 5000
    cpu_seconds: int = 3
    memory_mib: int = 256
    poll_ms: int = 50
    output_bytes: int = 262144

    def __post_init__(self):
        bounds = {'wall_ms': (100, 30000), 'cpu_seconds': (1, 10),
            'memory_mib': (32, 512), 'poll_ms': (10, 250), 'output_bytes': (256, 1048576)}
        for name, (lower, upper) in bounds.items():
            value = getattr(self, name)
            if type(value) is not int or not lower <= value <= upper:
                raise ValueError(f'{name} must be an integer from {lower} to {upper}.')


@dataclass(frozen=True)
class WorkerStage:
    name: str
    elapsed_ms: int
    cpu_ms: int


def _progress(data):
    """Extract complete safe timing frames, retaining progress after termination."""
    stages = []
    for line in data.splitlines():
        try:
            frame = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            continue
        if (isinstance(frame, dict) and frame.get('status') == 'progress'
                and isinstance(frame.get('stage'), str) and frame['stage'].isidentifier()
                and len(frame['stage']) <= 80 and type(frame.get('elapsed_ms')) is int
                and frame['elapsed_ms'] >= 0 and type(frame.get('cpu_ms')) is int and frame['cpu_ms'] >= 0):
            stages.append(WorkerStage(frame['stage'], frame['elapsed_ms'], frame['cpu_ms']))
    return tuple(stages)


@dataclass(frozen=True)
class ProcessOutcome:
    status: str
    payload: object = None
    peak_sampled_rss_kib: int = 0
    elapsed_ms: int = 0
    stages: tuple[WorkerStage, ...] = ()


def _rss_kib(pid):
    """Read current RSS using the macOS/Linux ps interface; fail closed on error."""
    query = subprocess.run(['/bin/ps', '-o', 'rss=', '-p', str(pid)],
        capture_output=True, text=True, timeout=0.25, check=False)
    value = query.stdout.strip()
    if query.returncode or not value.isdigit():
        raise OSError('Process memory monitoring unavailable.')
    return int(value)


def _kill_group(process):
    # A new session confines cleanup to the launched worker's process group.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=2)


def run_isolated(module, function, payload, *, limits=None, python_executable=None):
    """Run one trusted importable JSON task under external process supervision.

    Callers choose internal module/function names, never browser-provided code.
    A separate interpreter can be supplied for the optional solver test venv.
    Across threads/processes using this module, only one project job may run.
    """
    limits = ProcessLimits() if limits is None else limits
    if not isinstance(limits, ProcessLimits):
        raise ValueError('Explicit ProcessLimits are required.')
    if (not isinstance(module, str) or not module or not all(part.isidentifier() for part in module.split('.'))
            or not isinstance(function, str) or not function.isidentifier() or function.startswith('_')):
        raise ValueError('Choose a trusted importable module and public task function.')
    request = json.dumps({'payload': payload, 'cpu_seconds': limits.cpu_seconds}, allow_nan=False).encode()
    if len(request) > 4096:
        raise ValueError('Worker input exceeds the 4096-byte diagnostic input limit.')
    if not _ACTIVE.acquire(blocking=False):
        return ProcessOutcome('busy')
    started = time.monotonic()
    try:
        with (ROOT / '.venv' / 'planner-worker.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return ProcessOutcome('busy')
            return _supervise(module, function, request, limits, python_executable or sys.executable, started)
    finally:
        _ACTIVE.release()


def _supervise(module, function, request, limits, interpreter, started):
    environment = os.environ.copy()
    # Best-effort native-library thread settings, not a generic CPU percentage cap.
    # A future CP-SAT task must also explicitly set num_search_workers=1.
    for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
                 'VECLIB_MAXIMUM_THREADS', 'NUMEXPR_NUM_THREADS'):
        environment[name] = '1'
    environment['PYTHONDONTWRITEBYTECODE'] = '1'
    process = None
    peak, data = 0, bytearray()

    def outcome(status, payload=None):
        return ProcessOutcome(status, payload, peak, int((time.monotonic() - started) * 1000), _progress(data))

    try:
        process = subprocess.Popen([str(interpreter), '-B', str(ROOT / 'planner_process_child.py'), module, function],
            cwd=ROOT, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, start_new_session=True)
        try:
            process.stdin.write(request)
            process.stdin.close()
        except BrokenPipeError:
            return outcome('worker_error')
        deadline = started + limits.wall_ms / 1000
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                if time.monotonic() >= deadline:
                    return outcome('wall_limit')
                if process.poll() is None:
                    try:
                        peak = max(peak, _rss_kib(process.pid))
                    except (OSError, subprocess.TimeoutExpired):
                        if process.poll() is None:
                            return outcome('monitor_unavailable')
                    if peak > limits.memory_mib * 1024:
                        return outcome('memory_limit')
                events = selector.select(min(limits.poll_ms / 1000, max(0, deadline - time.monotonic())))
                for key, _ in events:
                    chunk = os.read(key.fd, min(8192, limits.output_bytes + 1 - len(data)))
                    if not chunk:
                        if process.poll() is not None:
                            if process.returncode != 0:
                                return outcome('cpu_limit' if process.returncode == -signal.SIGXCPU else 'worker_error')
                            try:
                                frames = [json.loads(line) for line in data.splitlines()]
                                response = frames[-1]
                                if any(not isinstance(frame, dict) or frame.get('status') != 'progress' for frame in frames[:-1]):
                                    return outcome('invalid_output')
                            except (ValueError, UnicodeDecodeError, IndexError):
                                return outcome('invalid_output')
                            if not isinstance(response, dict) or response.get('status') != 'ok':
                                return outcome('worker_error')
                            return outcome('completed', response.get('payload'))
                    else:
                        data.extend(chunk)
                        if len(data) > limits.output_bytes:
                            return outcome('output_limit')
    except OSError:
        return outcome('launch_error')
    finally:
        if process is not None:
            _kill_group(process)
            if process.stdin is not None:
                process.stdin.close()
            process.stdout.close()
