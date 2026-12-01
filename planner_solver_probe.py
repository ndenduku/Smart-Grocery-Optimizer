"""Tiny CP-SAT compatibility probe, executed only inside the guarded worker."""
from importlib.metadata import version
from dataclasses import asdict
import argparse
import importlib
import json

from planner_process import ROOT, run_isolated


def import_component(component):
    """Check a named dependency under the same process limits, never arbitrary imports."""
    from planner_worker_progress import report_stage
    modules = {'numpy': 'numpy', 'pandas': 'pandas',
        'native': 'ortools.sat.python.cp_model_helper'}
    report_stage('component_import_start')
    importlib.import_module(modules[component])
    report_stage('component_import_complete')
    return {'component': component, 'imported': True}


def tiny_solve(payload):
    from planner_worker_progress import report_stage
    report_stage('cp_sat_import_start')
    from ortools.sat.python import cp_model
    report_stage('cp_sat_import_complete')
    model = cp_model.CpModel()
    x = model.new_int_var(0, 2, 'x')
    model.add(x >= 1)
    model.minimize(x)
    validation = model.validate()
    if validation:
        raise ValueError('Native model validation failed.')
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = 0
    solver.parameters.max_time_in_seconds = 1.0
    solver.parameters.absolute_gap_limit = 0.0
    solver.parameters.relative_gap_limit = 0.0
    solver.parameters.log_search_progress = False
    report_stage('solve_start')
    status = solver.solve(model)
    report_stage('solve_complete')
    if status != cp_model.OPTIMAL:
        raise ValueError('Tiny compatibility model did not solve.')
    value = solver.value(x)
    bound = solver.response_proto.inner_objective_lower_bound
    if value != 1 or bound != 1:
        raise ValueError('Unexpected integer value or objective bound.')
    return {'version': version('ortools'), 'status': 'optimal', 'value': value,
        'integer_lower_bound': bound, 'workers': 1, 'solve_limit_seconds': 1}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--component', choices=('numpy', 'pandas', 'native'))
    args = parser.parse_args()
    result = run_isolated('planner_solver_probe', 'import_component' if args.component else 'tiny_solve', args.component,
        python_executable=ROOT / '.venv' / 'solver-spike' / 'bin' / 'python')
    print(json.dumps({'status': result.status, 'peak_sampled_rss_kib': result.peak_sampled_rss_kib,
        'elapsed_ms': result.elapsed_ms, 'stages': [asdict(stage) for stage in result.stages],
        'payload': result.payload}, indent=2))
    return 0 if result.status == 'completed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
