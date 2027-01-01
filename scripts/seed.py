"""Seed the database directly (useful for local development with SEED_DEMO_DATA=false).

Usage:
    python scripts/seed.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.database import SessionLocal, init_db  # noqa: E402
from app.seed import DEMO_PATIENTS, seed_demo_patients  # noqa: E402


def main() -> int:
    init_db()
    with SessionLocal() as db:
        added = seed_demo_patients(db)
    if added:
        print(f"Added {added} demo patients.")
        for patient in DEMO_PATIENTS:
            print(f"  - {patient['first_name']} {patient['last_name']}  {patient['phone_number']}")
    else:
        print("Patients already exist; nothing was added.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
