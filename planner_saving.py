"""Explicit proposal confirmation, short-lived handles, and atomic plan creation.

Previewing and GET confirmation remain read-only. Only the explicit save service
writes entries, preserving the exact proposal instead of running selection again.
"""
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from threading import RLock
from uuid import uuid4

from greedy_planner import GreedyPlan
from meal_plans import MealPlan, MealPlanEntry
from meal_plan_repository import MealPlanRepository
from planner_audit import audit_plan
from planner_service import PlannerAccessError, PlannerService, PlannerStaleInputError
from planner_snapshot import PlannerSnapshot, _utc


class ProposalUnavailableError(ValueError):
    """Handle expired, was consumed/evicted, belongs elsewhere, or was lost on restart."""


class ProposalSaveConflictError(ValueError):
    """The new plan identity already exists; never overwrite it."""


@dataclass(frozen=True)
class PendingProposal:
    id: str
    owner_id: str
    run: GreedyPlan
    created_at: datetime
    expires_at: datetime


class PendingProposals:
    """Bounded process-local, one-use proposal handles; no database write on preview.

    A claim holds the lock through save/consume so concurrent requests cannot save
    the same handle twice, even if separate signed confirmation forms were loaded.
    """
    def __init__(self, *, lifetime=timedelta(minutes=15), capacity=32):
        if not isinstance(lifetime, timedelta) or lifetime <= timedelta(0) or type(capacity) is not int or capacity < 1:
            raise ValueError('Proposal lifetime and capacity must be positive.')
        self.lifetime, self.capacity = lifetime, capacity
        self._pending, self._lock = {}, RLock()

    def _prune(self, now):
        for identity in tuple(self._pending):
            if self._pending[identity].expires_at <= now:
                del self._pending[identity]

    def remember(self, run, *, acting_owner_id, now):
        now = _utc(now)
        if not isinstance(run, GreedyPlan) or run.result.status != 'feasible':
            raise ValueError('Only a feasible proposal can be offered for saving.')
        if acting_owner_id != run.snapshot.request.owner_id or now < run.snapshot.request.as_of:
            raise PlannerAccessError('Proposal not found.')
        with self._lock:
            self._prune(now)
            while len(self._pending) >= self.capacity:
                del self._pending[next(iter(self._pending))]
            identity = uuid4().hex
            pending = PendingProposal(identity, acting_owner_id, run, now, now + self.lifetime)
            self._pending[identity] = pending
            return pending

    @contextmanager
    def claim(self, identity, *, acting_owner_id, now):
        now = _utc(now)
        with self._lock:
            self._prune(now)
            pending = self._pending.get(identity)
            if pending is None or pending.owner_id != acting_owner_id or now < pending.created_at:
                raise ProposalUnavailableError('Proposal expired or is unavailable. Preview again before saving.')
            yield pending

    def consume(self, identity):
        with self._lock:
            self._pending.pop(identity, None)


class PlannerSaveService:
    def __init__(self, connection_factory):
        self._connection = connection_factory

    def inspect(self, run, *, acting_owner_id, as_of, connection=None) -> PlannerSnapshot:
        """Reload current evidence, normalize only the cutoff, and audit fixed meals.

        Time may advance, but evidence, eligibility states and chosen meals may not
        change. Replacing the cutoff revalidates original-time eligibility before
        comparing fingerprints, so newly available sources cannot be hidden.
        """
        as_of = _utc(as_of)
        if not isinstance(run, GreedyPlan) or run.result.status != 'feasible' or run.result.audit is None or not run.result.audit.passed:
            raise ValueError('Only a complete feasible proposal can be saved.')
        original = run.snapshot
        if acting_owner_id != original.request.owner_id:
            raise PlannerAccessError('Proposal not found.')
        if (run.result.request != original.request or run.result.input_fingerprint != original.fingerprint
                or run.final_audit is None or not run.final_audit.audit.passed):
            raise ValueError('Proposal evidence does not match its completed report.')
        if as_of < original.request.as_of:
            raise PlannerStaleInputError('Server time moved before this proposal. Preview again.')
        current = PlannerService(self._connection).load(replace(original.request, as_of=as_of),
            acting_owner_id=acting_owner_id, connection=connection)
        try:
            normalized = replace(current, request=original.request)
        except ValueError:
            raise PlannerStaleInputError('Planning evidence changed or aged. Preview again before saving.') from None
        if normalized.fingerprint != original.fingerprint:
            raise PlannerStaleInputError('Planning evidence changed. Preview again before saving.')
        audited = audit_plan(current, run.result.selections)
        if not audited.audit.passed or audited.total != run.result.total:
            raise PlannerStaleInputError('The fixed proposal no longer passes its current audit. Preview again.')
        return current

    def save(self, run, *, plan_id, name, acting_owner_id, as_of):
        """Revalidate and save exact accepted entries in one BEGIN IMMEDIATE unit."""
        if not isinstance(run, GreedyPlan):
            raise ValueError('An explicitly reviewed proposal is required.')
        plan = MealPlan(plan_id, acting_owner_id, name, run.snapshot.request.week_start,
            tuple(MealPlanEntry(item.day, item.slot, item.recipe.recipe_id, item.servings, item.recipe.revision)
                  for item in run.result.selections))
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            self.inspect(run, acting_owner_id=acting_owner_id, as_of=as_of, connection=conn)
            if conn.execute('SELECT 1 FROM meal_plans WHERE id = ?', (plan.id,)).fetchone() is not None:
                raise ProposalSaveConflictError('This plan identity already exists. No plan was overwritten.')
            return MealPlanRepository(self._connection).create(plan, acting_owner_id=acting_owner_id, connection=conn)
