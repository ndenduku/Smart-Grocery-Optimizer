"""Backend-neutral solve jobs and independent incumbent certification.

No backend is selected or invoked here. Job fingerprints bind model, backend
identity and requested limits; feasibility auditing does not prove optimality.
"""
from dataclasses import asdict, dataclass
from fractions import Fraction
from hashlib import sha256
import json
from typing import Protocol

from planner_audit import audit_plan
from planner_compiler import CompiledModel, check_integer_values, compile_snapshot
from planner_model_export import model_fingerprint
from planner_models import PlannerRankKey, PlannerRecipeRef, PlannerSelection
from planner_snapshot import PlannerSnapshot


ADAPTER_VERSION = 'grocery-solve-contract-v1'


def _integer(value, minimum, field):
    if type(value) is not int or value < minimum:
        raise ValueError(f'{field} must be an integer at least {minimum}.')


@dataclass(frozen=True)
class SolveLimits:
    """Explicit requested settings; a seed alone promises no reproducibility."""
    time_limit_ms: int
    work_limit: int | None = None
    workers: int = 1
    seed: int = 0

    def __post_init__(self):
        _integer(self.time_limit_ms, 1, 'Time limit')
        if self.work_limit is not None:
            _integer(self.work_limit, 1, 'Work limit')
        _integer(self.workers, 1, 'Workers')
        _integer(self.seed, 0, 'Seed')


@dataclass(frozen=True)
class BackendCapabilities:
    """Declared adapter capabilities; a real adapter must validate its own model."""
    name: str
    version: str
    integer_limit: int
    supports_work_limit: bool = False

    def __post_init__(self):
        if any(not isinstance(value, str) or not value.strip() for value in (self.name, self.version)):
            raise ValueError('Backend name and version are required.')
        _integer(self.integer_limit, 1, 'Backend integer limit')
        if type(self.supports_work_limit) is not bool:
            raise ValueError('Work-limit capability must be explicit.')


@dataclass(frozen=True)
class SolveJob:
    model: CompiledModel
    backend: BackendCapabilities
    limits: SolveLimits

    @property
    def fingerprint(self):
        payload = {'schema': ADAPTER_VERSION, 'model_fingerprint': model_fingerprint(self.model),
            'backend': asdict(self.backend), 'limits': asdict(self.limits)}
        return sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


@dataclass(frozen=True)
class SolvePreparation:
    status: str
    job: SolveJob | None
    issues: tuple[str, ...]


@dataclass(frozen=True)
class BackendResult:
    """Untrusted response: exact values or no incumbent, plus optional exact bound.

    Status vocabulary: optimal, feasible_limit, no_solution_limit, infeasible,
    cancelled, unsupported, error. Elapsed time is observational metadata only.
    """
    job_fingerprint: str
    status: str
    values: tuple[int, ...] | None = None
    objective_cents: int | None = None
    lower_bound_cents: Fraction | int | None = None
    elapsed_ms: int = 0


class SolverBackend(Protocol):
    """Future synchronous adapter API; validate/load limits before starting search.

    An implementation must reject unsupported settings explicitly, honor limits
    using backend facilities, and map termination states without inventing proofs.
    """
    def solve(self, job: SolveJob) -> BackendResult: ...


@dataclass(frozen=True)
class DecodedMeal:
    day: int
    slot: str
    recipe: PlannerRecipeRef
    servings: Fraction
    locked: bool


@dataclass(frozen=True)
class Certification:
    status: str
    backend_status: str
    meals: tuple[DecodedMeal, ...] = ()
    total_cents: int | None = None
    backend_claims_optimal: bool = False
    issues: tuple[str, ...] = ()


def prepare_solve(snapshot, *, backend, limits):
    """Compile at the declared backend numeric ceiling; do not invoke a backend."""
    if not isinstance(backend, BackendCapabilities) or not isinstance(limits, SolveLimits):
        raise ValueError('Explicit backend capabilities and solve limits are required.')
    if limits.work_limit is not None and not backend.supports_work_limit:
        return SolvePreparation('unsupported_settings', None, ('Requested work limit is unsupported.',))
    compiled = compile_snapshot(snapshot, numeric_limit=backend.integer_limit)
    if compiled.model is None:
        return SolvePreparation(compiled.status, None, compiled.issues)
    return SolvePreparation('ready', SolveJob(compiled.model, backend, limits), ())


def certify_result(snapshot, job, result):
    """Bind inputs, check integer rows/cost, decode, then independently audit.

    No-solution and infeasibility backend claims remain unverified here. An
    accepted incumbent certifies its exact frozen-input feasibility only; save
    integration will still require authorization and fresh evidence checks.
    """
    if not isinstance(snapshot, PlannerSnapshot) or not isinstance(job, SolveJob) or not isinstance(result, BackendResult):
        raise ValueError('Snapshot, solve job and backend response are required.')

    def rejected(detail):
        return Certification('rejected', result.status, issues=(detail,))

    if not isinstance(result.status, str) or result.status not in {'optimal', 'feasible_limit', 'no_solution_limit', 'infeasible', 'cancelled', 'unsupported', 'error'}:
        return rejected('Unknown backend status.')
    if type(result.elapsed_ms) is not int or result.elapsed_ms < 0:
        return rejected('Invalid elapsed time metadata.')
    prepared = prepare_solve(snapshot, backend=job.backend, limits=job.limits)
    if prepared.job is None or prepared.job.model != job.model:
        return rejected('Model does not match freshly compiled frozen inputs and settings.')
    if result.job_fingerprint != job.fingerprint:
        return rejected('Response belongs to another model, backend or limit configuration.')
    bound = result.lower_bound_cents
    if bound is not None and (isinstance(bound, bool) or not isinstance(bound, (int, Fraction))):
        return rejected('Objective bound must be exact.')
    if result.values is None:
        if result.status in {'optimal', 'feasible_limit'} or result.objective_cents is not None:
            return rejected('Backend reported a solution without integer values.')
        return Certification('no_candidate', result.status)
    if result.status not in {'optimal', 'feasible_limit', 'cancelled'}:
        return rejected('Backend status cannot carry a candidate assignment.')
    try:
        violations = check_integer_values(job.model, result.values)
    except ValueError:
        return rejected('Backend must return one exact integer per variable.')
    if violations:
        return rejected('Backend values violate compiled domains or rows: ' + ', '.join(violations))
    cost = sum(result.values[index] * cents for index, cents in job.model.objective)
    if type(result.objective_cents) is not int or result.objective_cents != cost:
        return rejected('Reported objective disagrees with integer purchase cost.')
    if bound is not None and bound > cost:
        return rejected('Lower objective bound exceeds incumbent cost.')
    if result.status == 'optimal' and bound != cost:
        return rejected('Optimal status requires an exact matching objective bound.')
    slots = {(slot.day, slot.slot): slot for slot in snapshot.request.slots}
    meals = tuple(DecodedMeal(choice.day, choice.slot, choice.recipe,
        slots[choice.day, choice.slot].servings, slots[choice.day, choice.slot].locked is not None)
        for choice in job.model.choices if result.values[choice.variable] == 1)
    # Rank placeholders satisfy the existing auditor input contract. They have
    # no meaning for backend choices and are not returned as ranking evidence.
    selections = tuple(PlannerSelection(meal.day, meal.slot, meal.recipe, meal.servings, meal.locked,
        None if meal.locked else PlannerRankKey(0, 0, 0, meal.recipe.recipe_id)) for meal in meals)
    audited = audit_plan(snapshot, selections)
    if not audited.audit.passed or audited.total is None or audited.total.amount_cents != cost:
        return rejected('Independent domain audit rejected the assignment or its cost.')
    return Certification('audited_feasible', result.status, meals, cost, result.status == 'optimal')
