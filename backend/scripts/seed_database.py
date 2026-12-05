import json
from pathlib import Path
import sys

# Ensure backend/ is on sys.path when invoked from project root or backend/
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database.mongodb import test_connection  # noqa: E402
from app.services.seed_service import seed_database  # noqa: E402


def main() -> int:
    test_connection()
    summary = seed_database()
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
