"""Launch the everyday app; never initializes data or changes global environment."""
import os
from pathlib import Path
import sys


def main():
    root = Path(__file__).resolve().parent
    database = root / 'grocery-app.db'
    if not database.is_file():
        raise SystemExit('Create the starter database first: .venv/bin/python -B starter_data.py --database grocery-app.db')
    environment = os.environ.copy()
    environment.update(SMART_GROCERY_DATABASE_PATH=str(database), SMART_GROCERY_OWNER_ID='local')
    print('Open http://127.0.0.1:8000/stores — everyday app with starter recipes.', flush=True)
    # Replace this launcher with one server process; no reload watcher or child worker.
    os.execve(sys.executable, [sys.executable, '-B', '-m', 'uvicorn', 'main:app',
                             '--app-dir', str(root), '--host', '127.0.0.1', '--port', '8000'], environment)


if __name__ == '__main__':
    main()
