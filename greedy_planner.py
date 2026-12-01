"""Deterministic locked-first greedy recipe selection over frozen evidence only."""
from dataclasses import dataclass, replace

from planner_audit import PlanAuditResult, audit_plan
from planner_models import (PlannerAudit, PlannerIssue, PlannerRankKey, PlannerRecipeRef,
    PlannerRejection, PlannerResult, PlannerSelection)
from planner_snapshot import PlannerSnapshot
from planner_trials import PlannerTrialMeal, TrialEvaluation, evaluate_trial
from products import Money


@dataclass(frozen=True)
class GreedyStep:
    day: int
    slot: str
    chosen: PlannerRecipeRef | None
    admissible_ranks: tuple[PlannerRankKey, ...]


@dataclass(frozen=True)
class GreedyPlan:
    """Retain reproducible evidence, report, last trial and independent final audit."""

    snapshot: PlannerSnapshot
    result: PlannerResult
    evaluation: TrialEvaluation
    final_audit: PlanAuditResult | None
    steps: tuple[GreedyStep, ...]


def run_greedy_plan(snapshot: PlannerSnapshot) -> GreedyPlan:
    """Choose admissible trials by marginal package cost and documented tie-breaks.

    No backtracking, silent constraint relaxation, new package selection, database
    access, stock mutation, or general infeasibility/optimality claim is made.
    """
    if not isinstance(snapshot, PlannerSnapshot):
        raise ValueError('An explicit frozen PlannerSnapshot is required.')
    request, fingerprint = snapshot.request, snapshot.fingerprint
    selections = [PlannerSelection(slot.day, slot.slot, slot.locked, slot.servings, True)
                  for slot in request.slots if slot.locked is not None]
    meals = tuple(PlannerTrialMeal(item.day, item.slot, item.recipe) for item in selections)
    incumbent = evaluate_trial(snapshot, meals)
    rejections, steps = [], []

    def report(status, issues=(), audit=None):
        subtotal = audit.known_subtotal if audit is not None else incumbent.shopping.known_subtotal if incumbent.shopping is not None else Money(0)
        total = audit.total if audit is not None else incumbent.shopping.total if incumbent.shopping is not None else None
        if status == 'blocked_inputs':
            total = None
        result = PlannerResult(request, fingerprint, status, tuple(selections), subtotal, total,
            tuple(rejections), tuple(issues), audit.audit if audit is not None else None)
        return GreedyPlan(snapshot, result, incumbent, audit, tuple(steps))

    def complete_report():
        # Rebuild hard constraints without evaluate_trial or cached decisions.
        audited = audit_plan(snapshot, tuple(selections))
        if audited.audit.passed and (incumbent.shopping is None or audited.total != incumbent.shopping.total):
            mismatch = PlannerIssue('final_audit_failed', 'Independent final cost disagrees with the selection trace.')
            audited = replace(audited, audit=PlannerAudit(False, (mismatch,)))
        if audited.audit.passed and not incumbent.admissible:
            mismatch = PlannerIssue('final_audit_failed', 'Independent audit and trial admissibility disagree.')
            audited = replace(audited, audit=PlannerAudit(False, (mismatch,)))
        return report('feasible' if audited.audit.passed else 'incomplete', audited.audit.issues, audited)

    if incumbent.blocked_inputs:
        return report('blocked_inputs', incumbent.issues)
    if not incumbent.admissible:
        if len(selections) == len(request.slots):
            return complete_report()
        locked_issue = PlannerIssue('locked_assignment_invalid', 'Fixed assignments violate a constraint or lack required evidence.')
        return report('incomplete', (*incumbent.issues, locked_issue))

    for slot in request.slots:
        if slot.locked is not None:
            continue
        admissible = []
        for candidate in slot.candidates:
            trial_meal = PlannerTrialMeal(slot.day, slot.slot, candidate)
            trial = evaluate_trial(snapshot, (*incumbent.meals, trial_meal))
            if not trial.admissible:
                reasons = trial.issues or (PlannerIssue('final_audit_failed', 'Trial has no complete cost despite no reported issues.'),)
                rejections.append(PlannerRejection(slot.day, slot.slot, candidate, reasons))
                continue
            delta = trial.shopping.total.amount_cents - incumbent.shopping.total.amount_cents
            if delta < 0:
                raise ValueError('Adding food unexpectedly reduced frozen fixed-package cost.')
            avoided = preferred = 0
            if snapshot.profile is not None:
                index = next(index for index, item in enumerate(trial.meals) if (item.day, item.slot) == (slot.day, slot.slot))
                assessment = trial.dietary[index]
                avoided, preferred = len(assessment.matched_avoided_ids), len(assessment.matched_preferred_ids)
            rank = PlannerRankKey(delta, avoided, preferred, candidate.recipe_id)
            admissible.append((rank, candidate, trial))
        if not admissible:
            steps.append(GreedyStep(slot.day, slot.slot, None, ()))
            reason = PlannerIssue('no_admissible_candidate', f'No allowed candidate can fill requested day {slot.day} {slot.slot} on this greedy path.')
            return report('incomplete', (reason,))
        admissible.sort(key=lambda item: item[0].key)
        rank, candidate, incumbent = admissible[0]
        selections.append(PlannerSelection(slot.day, slot.slot, candidate, slot.servings, False, rank))
        steps.append(GreedyStep(slot.day, slot.slot, candidate, tuple(item[0] for item in admissible)))
    return complete_report()
