"""Optional demo data.

Two fictional patients (555 phone numbers, example.com email) so a reviewer
sees a non-empty list right after deploying. Seeding only happens when the
patients table is completely empty, so it never duplicates or overwrites
records created through the API or by callers.
"""

from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Patient
from .schemas import PatientCreate

logger = logging.getLogger("app.seed")

DEMO_PATIENTS: list[dict] = [
    {
        "first_name": "Maria",
        "last_name": "Alvarez",
        "date_of_birth": "04/12/1988",
        "sex": "Female",
        "phone_number": "2025550147",
        "email": "maria.alvarez@example.com",
        "address_line_1": "742 Evergreen Terrace",
        "address_line_2": "Apt 2",
        "city": "Springfield",
        "state": "IL",
        "zip_code": "62704",
        "insurance_provider": "Blue Cross Blue Shield",
        "insurance_member_id": "BCB123456789",
        "preferred_language": "English",
        "emergency_contact_name": "Luis Alvarez",
        "emergency_contact_phone": "2025550148",
    },
    {
        "first_name": "James",
        "last_name": "O'Brien",
        "date_of_birth": "11/03/1975",
        "sex": "Male",
        "phone_number": "2025550162",
        "address_line_1": "48 Cedar Lane",
        "city": "Austin",
        "state": "TX",
        "zip_code": "73301-0123",
        "preferred_language": "English",
    },
]


def seed_demo_patients(db: Session) -> int:
    """Insert the demo patients if the table is empty. Returns rows added."""
    existing = db.scalar(select(func.count()).select_from(Patient)) or 0
    if existing:
        return 0

    for raw in DEMO_PATIENTS:
        db.add(Patient(**PatientCreate.model_validate(raw).model_dump()))
    db.commit()
    logger.info("Seeded %d fictional demo patients", len(DEMO_PATIENTS))
    return len(DEMO_PATIENTS)
