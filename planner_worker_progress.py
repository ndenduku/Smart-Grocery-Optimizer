"""Small JSON progress frames for trusted workers; no task inputs or secrets."""
import json
import resource
import time


_STARTED = time.monotonic()


def report_stage(name):
    """Report timing only; the parent's existing output budget bounds all frames."""
    if not isinstance(name, str) or not name.isidentifier() or len(name) > 80:
        raise ValueError('Use a short static identifier for a worker stage.')
    usage = resource.getrusage(resource.RUSAGE_SELF)
    print(json.dumps({'status': 'progress', 'stage': name,
        'elapsed_ms': int((time.monotonic() - _STARTED) * 1000),
        'cpu_ms': int((usage.ru_utime + usage.ru_stime) * 1000)}), flush=True)
