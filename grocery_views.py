"""Shared template values for ad-hoc and saved-plan grocery projections."""


DISPLAY_UNITS = {"mass": "g", "volume": "ml", "count": "each"}


def pantry_review_items(snapshot):
    """Group snapshot-bound recovery items without another database read."""
    grouped = {}
    if snapshot is not None:
        for record in snapshot.review_items:
            grouped.setdefault(record.ingredient_id, []).append(record.item)
    return grouped


def grocery_context(snapshot):
    """Format exact quantities without turning them into prices or purchases."""
    rows = []
    review_items = pantry_review_items(snapshot)
    if snapshot is not None:
        for line in snapshot.preview.lines:
            unit = DISPLAY_UNITS[line.required.dimension]
            rows.append({"ingredient_id": line.required.ingredient_id, "unit": unit,
                         "required": str(line.required.amount_in(unit)),
                         "available": str(line.available.amount_in(unit)) if line.available is not None else None,
                         "used": str(line.used.amount_in(unit)) if line.used is not None else None,
                         "missing": str(line.missing.amount_in(unit)) if line.missing is not None else None,
                         "conflicting_dimensions": line.conflicting_dimensions,
                         "review_items": review_items.get(line.required.ingredient_id, [])})
    # Use exact tick comparisons rather than formatted strings to decide which
    # ingredient quantities belong on a shopping checklist.
    needed = {line.required.ingredient_id for line in snapshot.preview.lines
              if line.missing is not None and line.missing.ticks > 0} if snapshot else set()
    return {"preview": snapshot.preview if snapshot else None, "rows": rows,
            "shopping_rows": [row for row in rows if row['ingredient_id'] in needed],
            "ingredient_names": {item.id: item for item in snapshot.ingredients} if snapshot else {},
            "has_shortfall": snapshot is not None and any(
                line.missing is not None and line.missing.ticks > 0 for line in snapshot.preview.lines),
            "has_conflicts": snapshot is not None and any(line.conflicting_dimensions for line in snapshot.preview.lines)}
