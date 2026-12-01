"""Internal trusted-task bootstrap: apply restrictions before importing task code."""
import importlib
import json
import os
import resource
import sys


def main():
    try:
        request = json.loads(sys.stdin.buffer.read(4097))
        cpu = request['cpu_seconds']
        if type(cpu) is not int or not 1 <= cpu <= 10:
            return 2
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
        os.nice(10)
        from planner_worker_progress import report_stage
        report_stage('restrictions_applied')
        # Never treat an OS restriction failure as permission to run unrestricted.
        report_stage('task_import_start')
        function = getattr(importlib.import_module(sys.argv[1]), sys.argv[2])
        report_stage('task_import_complete')
        report_stage('task_start')
        payload = function(request['payload'])
        report_stage('task_complete')
        print(json.dumps({'status': 'ok', 'payload': payload}, allow_nan=False), flush=True)
        return 0
    except Exception:
        # Do not echo arbitrary task exceptions or inputs into application output.
        print(json.dumps({'status': 'worker_error'}), flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
