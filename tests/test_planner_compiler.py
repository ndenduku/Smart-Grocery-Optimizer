"""Compiled integer rows versus independent auditing on frozen synthetic inputs."""
from dataclasses import FrozenInstanceError, replace
from fractions import Fraction
from itertools import islice, product
import unittest
from unittest.mock import patch

from planner_audit import audit_plan
from planner_benchmarks import benchmark_cases
from planner_compiler import (assignment_values, check_integer_values, compile_snapshot,
                              scale_integer_row)
from planner_models import PlannerRankKey, PlannerSelection
from products import Money


class PlannerCompilerTests(unittest.TestCase):
    def setUp(self):
        guard = patch('sqlite3.connect', side_effect=AssertionError('Compiler must not open databases'))
        guard.start()
        self.addCleanup(guard.stop)
        self.cases = {case.id: case.snapshot for case in benchmark_cases()}

    def compiled_assignment(self, snapshot, refs):
        model = compile_snapshot(snapshot).model
        ids = tuple(next(choice.variable for choice in model.choices if
            (choice.day, choice.slot, choice.recipe) == (slot.day, slot.slot, ref))
            for slot, ref in zip(snapshot.request.slots, refs))
        values = assignment_values(model, ids)
        return model, values, check_integer_values(model, values)

    def test_compiled_rows_match_independent_audit_across_fixture_assignments(self):
        for name, snapshot in self.cases.items():
            compilation = compile_snapshot(snapshot)
            if name == 'unknown-stock':
                self.assertEqual(compilation.status, 'blocked_inputs')
                continue
            self.assertEqual(compilation.status, 'ready', (name, compilation.issues))
            choices = tuple((slot.locked,) if slot.locked else slot.candidates for slot in snapshot.request.slots)
            for refs in islice(product(*choices), 128):
                with self.subTest(case=name, refs=refs):
                    model, values, failed = self.compiled_assignment(snapshot, refs)
                    selections = tuple(PlannerSelection(slot.day, slot.slot, ref, slot.servings,
                        slot.locked is not None, None if slot.locked else PlannerRankKey(0, 0, 0, ref.recipe_id))
                        for slot, ref in zip(snapshot.request.slots, refs))
                    audited = audit_plan(snapshot, selections)
                    self.assertEqual(not failed, audited.audit.passed, failed)
                    if not failed:
                        self.assertEqual(sum(values[index] * cost for index, cost in model.objective), audited.total.amount_cents)

    def test_rows_clear_rational_denominators_and_reduce_whole_row(self):
        row = scale_integer_row('exact', ((0, Fraction(2, 3)), (1, Fraction(-4, 3))), Fraction(2, 3), 2)
        self.assertEqual(row.terms, ((0, 1), (1, -2)))
        self.assertEqual((row.lower, row.upper), (1, 3))
        row = scale_integer_row('merge', ((0, Fraction(1, 3)), (0, Fraction(2, 3))), 1, 1)
        self.assertEqual(row.terms, ((0, 1),))

    def test_combined_fractional_ticks_are_not_pruned_per_meal(self):
        snapshot = self.cases['sub-tick-precision']
        refs = tuple(slot.candidates[0] for slot in snapshot.request.slots)
        self.assertTrue(self.compiled_assignment(snapshot, refs)[2])
        slots = (*snapshot.request.slots, replace(snapshot.request.slots[0], day=2))
        snapshot = replace(snapshot, request=replace(snapshot.request, slots=slots))
        self.assertFalse(self.compiled_assignment(snapshot, tuple(slot.candidates[0] for slot in slots))[2])

    def test_no_usable_quote_still_allows_pantry_only_food(self):
        snapshot = self.cases['zero-purchase']
        model, values, failed = self.compiled_assignment(snapshot, tuple(slot.candidates[0] for slot in snapshot.request.slots))
        self.assertFalse(failed)
        self.assertEqual(model.objective, ())
        self.assertEqual(values[model.ingredients[0].packages], 0)

    def test_free_packages_cannot_be_overbought(self):
        snapshot = self.cases['shared-package']
        record = snapshot.products[0]
        snapshot = replace(snapshot, products=(replace(record, observation=replace(record.observation, price=Money(0))),))
        # Make the maximum demand larger than selected demand, so n=2 stays in
        # domain but must fail the exact ceiling rows rather than a domain check.
        recipe = snapshot.recipes[0].recipe
        extra = replace(recipe, id='large', ingredients=tuple(replace(line,
            quantity=replace(line.quantity, ticks=1000000)) for line in recipe.ingredients))
        from planner_snapshot import PlannerRecipeEvidence
        from planner_models import PlannerRecipeRef
        snapshot = replace(snapshot, recipes=(*snapshot.recipes, PlannerRecipeEvidence(extra, 1)),
            request=replace(snapshot.request, slots=tuple(replace(slot,
                candidates=(*slot.candidates, PlannerRecipeRef('large', 1))) for slot in snapshot.request.slots)))
        refs = tuple(next(ref for ref in slot.candidates if ref.recipe_id != 'large') for slot in snapshot.request.slots)
        model, values, failed = self.compiled_assignment(snapshot, refs)
        self.assertFalse(failed)
        altered = list(values)
        altered[model.ingredients[0].packages] = 2
        self.assertTrue(any('package-ceiling' in name for name in check_integer_values(model, tuple(altered))))

    def test_numeric_overflow_returns_no_partial_model(self):
        snapshot = self.cases['shared-package']
        result = compile_snapshot(snapshot, numeric_limit=100)
        self.assertEqual(result.status, 'unsupported_coefficients')
        self.assertIsNone(result.model)
        self.assertTrue(result.issues)
        # Activity can overflow even when each coefficient and variable fits.
        result = compile_snapshot(snapshot, numeric_limit=300000)
        self.assertEqual(result.status, 'unsupported_coefficients')
        self.assertIn('activity', result.issues[0])

    def test_blocked_stock_has_no_model(self):
        result = compile_snapshot(self.cases['unknown-stock'])
        self.assertEqual(result.issues, ('pantry_unmapped',))
        self.assertIsNone(result.model)

    def test_lock_slot_and_repeat_rows_reject_wrong_choices(self):
        snapshot = self.cases['week-27-locked']
        model = compile_snapshot(snapshot).model
        # Selecting every candidate violates one-choice and locks.
        values = assignment_values(model, tuple(choice.variable for choice in model.choices))
        self.assertTrue(check_integer_values(model, values))
        self.assertTrue(any(choice.forbidden_codes for choice in model.choices))

    def test_empty_candidates_compile_as_explicit_contradiction(self):
        snapshot = self.cases['shared-package']
        snapshot = replace(snapshot, request=replace(snapshot.request,
            slots=(replace(snapshot.request.slots[0], candidates=()), snapshot.request.slots[1])))
        model = compile_snapshot(snapshot).model
        self.assertEqual(check_integer_values(model, assignment_values(model, (model.choices[0].variable,))), ("slot:(0, 'dinner')",))

    def test_compilation_is_immutable_and_order_invariant(self):
        snapshot = self.cases['preferred-breaks-tie']
        model = compile_snapshot(snapshot).model
        changed = replace(snapshot, recipes=tuple(reversed(snapshot.recipes)), products=tuple(reversed(snapshot.products)))
        self.assertEqual(model, compile_snapshot(changed).model)
        self.assertEqual(model.input_fingerprint, snapshot.fingerprint)
        with self.assertRaises(FrozenInstanceError):
            model.version = 'changed'

    def test_compiler_and_checker_do_not_call_auditor_or_trial(self):
        with patch('planner_audit.audit_plan', side_effect=AssertionError('No audit delegation')), patch(
                'planner_trials.evaluate_trial', side_effect=AssertionError('No trial delegation')):
            snapshot = self.cases['shared-package']
            self.assertFalse(self.compiled_assignment(snapshot, tuple(slot.candidates[0] for slot in snapshot.request.slots))[2])

    def test_invalid_api_inputs_are_rejected(self):
        for limit in (True, 0, -1, 1.5):
            with self.assertRaises(ValueError):
                compile_snapshot(self.cases['shared-package'], numeric_limit=limit)
        with self.assertRaises(ValueError):
            compile_snapshot(None)
        model = compile_snapshot(self.cases['shared-package']).model
        with self.assertRaises(ValueError):
            assignment_values(model, (True,))
        with self.assertRaises(ValueError):
            check_integer_values(model, ())

    def test_shortfall_and_ceiling_rows_hold_for_all_tiny_integer_values(self):
        from ingredients import PantryProjection
        from quantities import Quantity
        snapshot = self.cases['shared-package']
        recipe = snapshot.recipes[0]
        recipe = replace(recipe, recipe=replace(recipe.recipe, ingredients=(replace(recipe.recipe.ingredients[0],
            quantity=Quantity('rice', 'mass', 3)),)))
        record = snapshot.products[0]
        package = replace(record.product, contents=Quantity('rice', 'mass', 2))
        record = replace(record, product=package, observation=replace(record.observation,
            package_contents=package.contents, price=Money(0)))
        snapshot = replace(snapshot, recipes=(recipe,), products=(record,), pantry=PantryProjection((Quantity('rice', 'mass', 1),), ()),
            request=replace(snapshot.request, slots=(snapshot.request.slots[0],)))
        model = compile_snapshot(snapshot).model
        accepted = []
        # Enumerate all auxiliaries, not just values supplied by our helper, so
        # a permissive translation cannot hide behind a correct helper result.
        for values in product(*(range(var.upper + 1) for var in model.variables)):
            if not check_integer_values(model, values):
                item = model.ingredients[0]
                accepted.append((values[item.demand], values[item.shortfall], values[item.packages]))
        self.assertTrue(accepted)
        self.assertEqual(set(accepted), {(3, 2, 1)})

    def test_incompatible_candidate_dimensions_do_not_remove_valid_alternative(self):
        from planner_snapshot import PlannerRecipeEvidence
        from planner_models import PlannerRecipeRef
        from quantities import Quantity
        snapshot = self.cases['shared-package']
        original = snapshot.recipes[0].recipe
        alternate = replace(original, id='volume', ingredients=(replace(original.ingredients[0],
            quantity=Quantity.from_amount('rice', 100, 'ml')),))
        ref = PlannerRecipeRef(alternate.id, 1)
        snapshot = replace(snapshot, recipes=(*snapshot.recipes, PlannerRecipeEvidence(alternate, 1)),
            request=replace(snapshot.request, slots=tuple(replace(slot, candidates=(*slot.candidates, ref)) for slot in snapshot.request.slots)))
        mass_refs = tuple(next(item for item in slot.candidates if item != ref) for slot in snapshot.request.slots)
        self.assertFalse(self.compiled_assignment(snapshot, mass_refs)[2])
        self.assertTrue(self.compiled_assignment(snapshot, (mass_refs[0], ref))[2])

    def test_row_scaling_rejects_float_bounds_and_excessive_denominators(self):
        with self.assertRaises(ValueError):
            scale_integer_row('bad', ((0, 1),), upper=0.5)
        with self.assertRaises(ValueError):
            scale_integer_row('large-scale', ((0, Fraction(1, 101)),), numeric_limit=100)
