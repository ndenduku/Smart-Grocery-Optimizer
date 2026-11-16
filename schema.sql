BEGIN;
CREATE TABLE categories (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0)
);
CREATE TABLE pantry_items (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
    quantity REAL NOT NULL CHECK (quantity >= 0 AND quantity <= 1000000),
    unit TEXT NOT NULL CHECK (length(trim(unit)) > 0),
    unit_price_cents INTEGER NOT NULL CHECK (
        typeof(unit_price_cents) = 'integer' AND unit_price_cents BETWEEN 0 AND 100000000)
);
INSERT INTO categories (id, name) VALUES
    (1, 'Grains'), (2, 'Canned Goods'), (3, 'Dairy'), (4, 'Produce');
INSERT INTO pantry_items (name, category_id, quantity, unit, unit_price_cents) VALUES
    ('Brown rice', 1, 2, '1 lb bag', 179),
    ('Pasta', 1, 3, '16 oz box', 129),
    ('Black beans', 2, 4, '15 oz can', 89),
    ('Diced tomatoes', 2, 2, '14.5 oz can', 119),
    ('Milk', 3, 1, 'gallon', 349),
    ('Apples', 4, 1.5, 'lb', 199);
COMMIT;
