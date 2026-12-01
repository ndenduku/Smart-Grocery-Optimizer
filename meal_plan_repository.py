"""Owner-scoped weekly-plan persistence and read-only plan/grocery review services."""
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from groceries import GroceryPreviewService, GrocerySnapshot, RequestedRecipe
from meal_plans import MealPlan, MealPlanEntry
from recipe_repository import RecipeAccessError, RecipeRepository, StoredRecipe


MAX_INTEGER = 2**63 - 1


class MealPlanAccessError(LookupError):
    """Plan is missing or belongs to another local owner."""


class MealPlanRevisionError(ValueError):
    """A newer plan revision must be reviewed before another write."""


class MealPlanRecipeChangedError(ValueError):
    """A selected recipe changed or became inaccessible; explicit review is needed."""


@dataclass(frozen=True)
class StoredMealPlan:
    plan: MealPlan
    revision: int
    created_at: str
    updated_at: str


class MealPlanRepository:
    def __init__(self, connection_factory):
        self._connection = connection_factory
        self._recipes = RecipeRepository(connection_factory)

    def _actor(self, conn, actor):
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An acting owner is required.")
        actor = actor.strip()
        if conn.execute("SELECT 1 FROM recipe_owners WHERE id = ?", (actor,)).fetchone() is None:
            raise MealPlanAccessError("Plan not found or not editable.")
        return actor

    def _validate(self, conn, plan, actor):
        if not isinstance(plan, MealPlan):
            raise ValueError("A validated MealPlan is required.")
        if plan.owner_id != actor:
            raise MealPlanAccessError("Plan not found or not editable.")
        catalog = {stored.recipe.id: stored for stored in self._recipes.list_visible(
            acting_owner_id=actor, connection=conn)}
        for entry in plan.entries:
            if max(entry.servings.numerator, entry.servings.denominator, entry.recipe_revision) > MAX_INTEGER:
                raise ValueError("Meal entry exceeds SQLite's integer capacity.")
            current = catalog.get(entry.recipe_id)
            if current is None:
                raise RecipeAccessError("Selected recipe not found.")
            if current.revision != entry.recipe_revision:
                raise MealPlanRecipeChangedError("A selected recipe changed. Reload and review the plan.")

    def _read(self, conn, row):
        entries = conn.execute("SELECT day, slot, recipe_id, servings_numerator, servings_denominator, "
                               "recipe_revision FROM meal_plan_entries WHERE plan_id = ?", (row["id"],)).fetchall()
        plan = MealPlan(row["id"], row["owner_id"], row["name"], date.fromisoformat(row["week_start"]),
                        tuple(MealPlanEntry(entry[0], entry[1], entry[2], Fraction(entry[3], entry[4]), entry[5])
                              for entry in entries))
        return StoredMealPlan(plan, row["revision"], row["created_at"], row["updated_at"])

    def _write_entries(self, conn, plan):
        conn.executemany("""INSERT INTO meal_plan_entries
            (plan_id, day, slot, recipe_id, recipe_revision, servings_numerator, servings_denominator)
            VALUES (?, ?, ?, ?, ?, ?, ?)""", [
                (plan.id, entry.day, entry.slot, entry.recipe_id, entry.recipe_revision,
                 entry.servings.numerator, entry.servings.denominator) for entry in plan.entries])

    def create(self, plan, *, acting_owner_id, connection=None):
        """Save an owned week and all entries together, validating accepted recipe revisions."""
        if connection is None:
            with self._connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                return self.create(plan, acting_owner_id=acting_owner_id, connection=conn)
        if not connection.in_transaction:
            raise ValueError("A shared connection requires an active transaction.")
        actor = self._actor(connection, acting_owner_id)
        self._validate(connection, plan, actor)
        connection.execute("INSERT INTO meal_plans (id, owner_id, name, week_start) VALUES (?, ?, ?, ?)",
                           (plan.id, actor, plan.name, plan.week_start.isoformat()))
        self._write_entries(connection, plan)
        return self._read(connection, connection.execute("SELECT * FROM meal_plans WHERE id = ?", (plan.id,)).fetchone())

    def get(self, plan_id, *, acting_owner_id, connection=None):
        """Read only an owned plan; optionally share the caller's read transaction."""
        if not isinstance(plan_id, str) or not plan_id.strip():
            raise ValueError("A plan ID is required.")
        if connection is None:
            with self._connection() as conn:
                conn.execute("BEGIN")
                return self.get(plan_id, acting_owner_id=acting_owner_id, connection=conn)
        if not connection.in_transaction:
            raise ValueError("A shared connection requires an active transaction.")
        actor = self._actor(connection, acting_owner_id)
        row = connection.execute("SELECT * FROM meal_plans WHERE id = ? AND owner_id = ?", (plan_id, actor)).fetchone()
        return self._read(connection, row) if row is not None else None

    def list_owned(self, *, acting_owner_id):
        """List this owner's weeks in newest-week order; plans have no public mode."""
        with self._connection() as conn:
            conn.execute("BEGIN")
            actor = self._actor(conn, acting_owner_id)
            rows = conn.execute("SELECT * FROM meal_plans WHERE owner_id = ? ORDER BY week_start DESC, name, id",
                                (actor,)).fetchall()
            return tuple(self._read(conn, row) for row in rows)

    def _editable(self, conn, plan_id, actor, expected_revision):
        if type(expected_revision) is not int or not 0 < expected_revision <= MAX_INTEGER:
            raise ValueError("Expected revision must be a positive supported integer.")
        row = conn.execute("SELECT * FROM meal_plans WHERE id = ? AND owner_id = ?", (plan_id, actor)).fetchone()
        if row is None:
            raise MealPlanAccessError("Plan not found or not editable.")
        if row["revision"] != expected_revision:
            raise MealPlanRevisionError("Plan changed. Reload before editing.")
        return row

    def update(self, plan, *, acting_owner_id, expected_revision):
        """Replace entries atomically after plan-owner, plan-revision and recipe checks."""
        if not isinstance(plan, MealPlan):
            raise ValueError("A validated MealPlan is required.")
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            actor = self._actor(conn, acting_owner_id)
            current = self._editable(conn, plan.id, actor, expected_revision)
            if current["revision"] == MAX_INTEGER:
                raise ValueError("Plan revision exceeds SQLite's integer capacity.")
            self._validate(conn, plan, actor)
            conn.execute("""UPDATE meal_plans SET name = ?, week_start = ?, revision = revision + 1,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ? AND owner_id = ?""",
                         (plan.name, plan.week_start.isoformat(), plan.id, actor))
            conn.execute("DELETE FROM meal_plan_entries WHERE plan_id = ?", (plan.id,))
            self._write_entries(conn, plan)
            return self._read(conn, conn.execute("SELECT * FROM meal_plans WHERE id = ?", (plan.id,)).fetchone())

    def delete(self, plan_id, *, acting_owner_id, expected_revision):
        """Delete only the owned expected revision; recipes and pantry survive."""
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            actor = self._actor(conn, acting_owner_id)
            self._editable(conn, plan_id, actor, expected_revision)
            conn.execute("DELETE FROM meal_plans WHERE id = ? AND owner_id = ?", (plan_id, actor))


@dataclass(frozen=True)
class PlanEntryReview:
    entry: MealPlanEntry
    current_recipe: StoredRecipe | None

    @property
    def needs_review(self):
        return self.current_recipe is None or self.entry.recipe_revision != self.current_recipe.revision


@dataclass(frozen=True)
class MealPlanReview:
    stored: StoredMealPlan
    entries: tuple[PlanEntryReview, ...]

    @property
    def needs_review(self):
        return any(entry.needs_review for entry in self.entries)


@dataclass(frozen=True)
class PlanGroceryPreview:
    review: MealPlanReview
    groceries: GrocerySnapshot


class MealPlanService:
    def __init__(self, connection_factory):
        self._connection = connection_factory
        self._plans = MealPlanRepository(connection_factory)
        self._recipes = RecipeRepository(connection_factory)
        self._groceries = GroceryPreviewService(connection_factory)

    def review(self, plan_id, *, acting_owner_id, connection=None):
        """Read an owned plan with only currently visible recipe details."""
        if connection is None:
            with self._connection() as conn:
                conn.execute("BEGIN")
                return self.review(plan_id, acting_owner_id=acting_owner_id, connection=conn)
        stored = self._plans.get(plan_id, acting_owner_id=acting_owner_id, connection=connection)
        if stored is None:
            raise MealPlanAccessError("Plan not found or not editable.")
        recipes = {recipe.recipe.id: recipe for recipe in self._recipes.list_visible(
            acting_owner_id=acting_owner_id, connection=connection)}
        return MealPlanReview(stored, tuple(PlanEntryReview(entry, recipes.get(entry.recipe_id))
                                           for entry in stored.plan.entries))

    def preview(self, plan_id, *, acting_owner_id, connection=None):
        """Project the accepted plan and current stock in one snapshot, with no writes."""
        if connection is None:
            with self._connection() as conn:
                conn.execute("BEGIN")
                return self.preview(plan_id, acting_owner_id=acting_owner_id, connection=conn)
        if not connection.in_transaction:
            raise ValueError("A shared connection requires an active transaction.")
        review = self.review(plan_id, acting_owner_id=acting_owner_id, connection=connection)
        if review.needs_review:
            raise MealPlanRecipeChangedError("A recipe changed or is unavailable. Edit and review the plan before previewing groceries.")
        requests = tuple(RequestedRecipe(entry.recipe_id, entry.servings) for entry in review.stored.plan.entries)
        groceries = self._groceries.preview(requests, acting_owner_id=acting_owner_id, connection=connection)
        return PlanGroceryPreview(review, groceries)
