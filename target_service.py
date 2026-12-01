"""Permission-checked target/plan comparisons within one read snapshot."""
from dataclasses import dataclass
from datetime import datetime

from nutrition_service import MealPlanNutritionService, MealPlanNutritionSnapshot
from nutrition_targets import PlanTargetComparison, compare_plan_nutrition
from target_repository import StoredTargetSet, TargetAccessError, TargetRepository


@dataclass(frozen=True)
class TargetComparisonSnapshot:
    nutrition: MealPlanNutritionSnapshot
    target_set: StoredTargetSet
    comparison: PlanTargetComparison
    as_of: datetime


class TargetComparisonService:
    def __init__(self, connection_factory):
        self._connection = connection_factory

    def preview(self, plan_id, target_set_id, *, acting_owner_id, as_of):
        """Resolve explicit owned targets and accepted recipes together, with no writes."""
        with self._connection() as conn:
            conn.execute('BEGIN')
            targets = TargetRepository(self._connection).get(
                target_set_id, acting_owner_id=acting_owner_id, connection=conn)
            if targets is None:
                raise TargetAccessError('Target set not found.')
            nutrition = MealPlanNutritionService(self._connection).preview(
                plan_id, acting_owner_id=acting_owner_id, as_of=as_of, connection=conn)
            return TargetComparisonSnapshot(nutrition, targets,
                compare_plan_nutrition(nutrition, targets.targets), as_of)
