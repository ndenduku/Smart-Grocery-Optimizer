"""Immutable weekly selections; no stock reservation or calendar-timezone assumptions."""
from dataclasses import dataclass
from datetime import date

from recipes import ServingAmount, parse_servings


DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MEAL_SLOTS = ("breakfast", "lunch", "dinner", "snack")


@dataclass(frozen=True)
class MealPlanEntry:
    """One day/slot selection with exact servings and an explicitly accepted recipe revision."""

    day: int
    slot: str
    recipe_id: str
    servings: ServingAmount
    recipe_revision: int

    def __post_init__(self):
        if type(self.day) is not int or not 0 <= self.day <= 6:
            raise ValueError("Meal day must be Monday through Sunday.")
        if self.slot not in MEAL_SLOTS:
            raise ValueError("Choose breakfast, lunch, dinner, or snack.")
        if not isinstance(self.recipe_id, str) or not self.recipe_id.strip():
            raise ValueError("A recipe ID is required.")
        if type(self.recipe_revision) is not int or self.recipe_revision <= 0:
            raise ValueError("A positive recipe revision is required.")
        object.__setattr__(self, "servings", parse_servings(self.servings))


@dataclass(frozen=True)
class MealPlan:
    """An owned Monday-start week with up to one recipe in each day/slot."""

    id: str
    owner_id: str
    name: str
    week_start: date
    entries: tuple[MealPlanEntry, ...]

    def __post_init__(self):
        for field in ("id", "owner_id", "name"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be nonempty text.")
            object.__setattr__(self, field, value.strip())
        # A date is a calendar choice, not a timestamp inferred from the host timezone.
        if type(self.week_start) is not date or self.week_start.weekday() != 0:
            raise ValueError("Choose a Monday for the start of the plan week.")
        if not isinstance(self.entries, tuple) or not 1 <= len(self.entries) <= 28:
            raise ValueError("A weekly plan needs between 1 and 28 meal entries.")
        if not all(isinstance(entry, MealPlanEntry) for entry in self.entries):
            raise ValueError("Every entry must be a MealPlanEntry.")
        if len({(entry.day, entry.slot) for entry in self.entries}) != len(self.entries):
            raise ValueError("Each day and meal slot can contain only one recipe.")
        object.__setattr__(self, "entries", tuple(sorted(
            self.entries, key=lambda entry: (entry.day, MEAL_SLOTS.index(entry.slot)))))
