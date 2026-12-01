"""Seed a demo organization with users and the synthetic sample documents.

Usage (from the project root, with the virtualenv active and migrations applied):

    python database/seeds/seed_demo.py                 # passwords from DEMO_PASSWORD or generated
    python database/seeds/seed_demo.py --reset         # delete and recreate the demo organization

No passwords are hardcoded. If DEMO_PASSWORD is not set, a random password is
generated and printed once. The documents are indexed synchronously.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.document_processing.pipeline import process_document  # noqa: E402
from app.document_processing.validation import ALLOWED_EXTENSIONS  # noqa: E402
from app.integrations.storage import get_storage, make_storage_key  # noqa: E402
from app.models import (  # noqa: E402
    Collection,
    CollectionDocument,
    Document,
    Membership,
    Organization,
    User,
)
from app.models.base import utcnow  # noqa: E402
from app.security.passwords import hash_password  # noqa: E402
from app.security.permissions import RoleName  # noqa: E402
from app.services.auth import get_role  # noqa: E402

ORG_SLUG = "novacrest-demo"
SAMPLES = ROOT / "sample_documents"

USERS = [
    ("admin@novacrest-demo.example.com", "Morgan Admin", RoleName.company_admin, "Executive", "Chief Operating Officer"),
    ("hr@novacrest-demo.example.com", "Harper Reyes", RoleName.hr_manager, "People & Culture", "HR Manager"),
    ("employee@novacrest-demo.example.com", "Eli Novak", RoleName.employee, "Engineering", "Software Engineer"),
    ("sales@novacrest-demo.example.com", "Sam Okafor", RoleName.employee, "Sales & Customer Success", "Account Executive"),
]

DOCUMENTS = [
    ("hr/Employee_Handbook.pdf", "Employee Handbook 2026", "HR", ["handbook", "onboarding", "conduct"],
     "Company-wide employee handbook: employment basics, pay, conduct, growth.", "HR Policies"),
    ("hr/Leave_Policy.md", "Leave Policy", "HR", ["leave", "vacation", "sick-leave"],
     "Annual, sick, parental and other leave entitlements.", "HR Policies"),
    ("hr/Employee_Benefits.docx", "Employee Benefits Guide 2026", "HR", ["benefits", "insurance", "wellbeing"],
     "Health insurance, retirement, wellbeing and other benefits.", "HR Policies"),
    ("hr/Public_Holidays_2026.csv", "Public Holidays 2026", "HR", ["holidays", "calendar"],
     "Office closures per location for 2026.", "HR Policies"),
    ("policies/Work_From_Home_Policy.md", "Work From Home Policy", "Policies", ["remote", "hybrid", "wfh"],
     "Hybrid working model, stipends and remote security requirements.", "HR Policies"),
    ("policies/Information_Security_Policy.pdf", "Information Security Policy", "Security",
     ["security", "passwords", "mfa"], "Passwords, MFA, data classification and incident reporting.",
     "IT & Security"),
    ("technical/IT_Acceptable_Use_Policy.md", "IT Acceptable Use Policy", "IT", ["it", "software", "devices"],
     "Acceptable use of company IT resources and AI tools.", "IT & Security"),
    ("public/Company_Overview.md", "Company Overview", "Company", ["company", "about"],
     "Mission, values, key facts and departments.", None),
]

COLLECTIONS = {
    "HR Policies": ("Leave, benefits, handbook and hybrid-work policies.", "#6366f1"),
    "IT & Security": ("Security and acceptable-use policies.", "#0ea5e9"),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="delete the existing demo organization first")
    args = parser.parse_args()

    password = os.environ.get("DEMO_PASSWORD")
    generated = password is None
    if generated:
        password = secrets.token_urlsafe(9) + "A1"
    # Optional separate password for the Company Admin and HR Manager accounts, so a
    # publicly shared employee demo login does not also unlock the privileged accounts.
    admin_password = os.environ.get("DEMO_ADMIN_PASSWORD") or password
    privileged = {RoleName.company_admin, RoleName.hr_manager}

    db = SessionLocal()
    try:
        org = db.scalar(select(Organization).where(Organization.slug == ORG_SLUG))
        if org and not args.reset:
            print(f"Demo organization '{ORG_SLUG}' already exists. Use --reset to recreate it.")
            return
        if org:
            for key in db.scalars(select(Document.storage_key).where(Document.organization_id == org.id)):
                get_storage().delete(key)
            db.delete(org)
            for email, *_ in USERS:
                user = db.scalar(select(User).where(User.email == email))
                if user:
                    db.delete(user)
            db.commit()

        org = Organization(name="Novacrest Systems (Demo)", slug=ORG_SLUG, industry="Software",
                           description="Fictional demo organization with synthetic documents.", settings={})
        db.add(org)
        db.flush()
        users: dict[RoleName, User] = {}
        for email, name, role, dept, title in USERS:
            user_password = admin_password if role in privileged else password
            user = User(email=email, full_name=name, password_hash=hash_password(user_password),
                        email_verified_at=utcnow())
            db.add(user)
            db.flush()
            db.add(Membership(user_id=user.id, organization_id=org.id, role_id=get_role(db, role).id,
                              department=dept, job_title=title))
            users.setdefault(role, user)
        cols = {}
        for name, (desc, color) in COLLECTIONS.items():
            cols[name] = Collection(organization_id=org.id, name=name, description=desc, color=color,
                                    created_by_id=users[RoleName.company_admin].id)
            db.add(cols[name])
        db.commit()

        uploader = users[RoleName.hr_manager]
        for rel, title, category, tags, description, collection in DOCUMENTS:
            path = SAMPLES / rel
            if not path.exists():
                print(f"  ! missing {path} - run scripts/generate_sample_documents.py")
                continue
            data = path.read_bytes()
            ext = path.suffix.lower()
            key = make_storage_key(org.id, ext)
            get_storage().save(key, data)
            doc = Document(organization_id=org.id, uploaded_by_id=uploader.id, title=title,
                           original_filename=path.name, file_extension=ext, content_type=ALLOWED_EXTENSIONS[ext],
                           size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), storage_key=key,
                           category=category, tags=tags, description=description, allowed_roles=[])
            db.add(doc)
            db.commit()
            if collection:
                db.add(CollectionDocument(collection_id=cols[collection].id, document_id=doc.id))
                db.commit()
            doc = process_document(db, doc.id)
            print(f"  - {title:<32} {doc.status.value:<8} {doc.chunk_count} chunks")

        print("\nDemo organization ready: Novacrest Systems (Demo)")
        for email, name, role, *_ in USERS:
            print(f"  {role.value:<14} {email}")
        separate = admin_password != password
        if generated:
            print(f"\nGenerated password for the demo users (shown once): {password}")
            print("Set DEMO_PASSWORD before seeding to choose your own.")
        else:
            print("\nEmployee passwords: the value of DEMO_PASSWORD.")
        if separate:
            print("Company Admin / HR Manager passwords: the value of DEMO_ADMIN_PASSWORD.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
