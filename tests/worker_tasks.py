"""Tiny trusted subprocess fixtures; never allocate large memory or burn CPU."""
import os
import resource
import signal
import time


def inspect(payload):
    return {'pid': os.getpid(), 'priority': os.getpriority(os.PRIO_PROCESS, 0),
        'cpu': resource.getrlimit(resource.RLIMIT_CPU), 'core': resource.getrlimit(resource.RLIMIT_CORE),
        'threads': os.environ.get('OMP_NUM_THREADS'), 'echo': payload}


def pause(payload):
    time.sleep(0.5)
    return 'finished'


def fail(payload):
    raise RuntimeError('This exception should not be exposed to the parent.')


def flood(payload):
    print('x' * 8192, flush=True)
    return None


def cpu_signal(payload):
    os.kill(os.getpid(), signal.SIGXCPU)


def staged_pause(payload):
    from planner_worker_progress import report_stage
    report_stage('before_pause')
    time.sleep(0.5)


def invalid_output(payload):
    print('unexpected non-JSON output', flush=True)
    return 'done'
