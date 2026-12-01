"""Create (or promote) a platform Super Admin.

    python scripts/create_superadmin.py --email you@company.com
        -> prompts for a password (not echoed)

Non-interactive (e.g. Docker): set BOOTSTRAP_SUPERADMIN_EMAIL and
BOOTSTRAP_SUPERADMIN_PASSWORD and run with --from-env.
"""
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from pydantic import ValidationError  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.models import User  # noqa: E402
from app.models.base import utcnow  # noqa: E402
from app.schemas.common import validate_password_strength  # noqa: E402
from app.security.passwords import hash_password  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--email")
    parser.add_argument("--name", default="Platform Administrator")
    parser.add_argument("--from-env", action="store_true")
    args = parser.parse_args()

    s = get_settings()
    if args.from_env:
        email, password = s.bootstrap_superadmin_email, s.bootstrap_superadmin_password
        if not email or not password:
            print("BOOTSTRAP_SUPERADMIN_EMAIL / BOOTSTRAP_SUPERADMIN_PASSWORD not set - skipping.")
            return 0
    else:
        email = args.email or input("Super Admin email: ").strip()
        password = None

    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
        if user and user.is_super_admin:
            print(f"{email} is already a Super Admin.")
            return 0
        if user:
            user.is_super_admin = True
            db.commit()
            print(f"Promoted existing user {email} to Super Admin.")
            return 0
        if password is None:
            password = getpass.getpass("Password (min 10 chars, upper/lower/digit): ")
            if password != getpass.getpass("Repeat password: "):
                print("Passwords do not match.")
                return 1
        try:
            validate_password_strength(password)
        except (ValueError, ValidationError) as exc:
            print(f"Password rejected: {exc}")
            return 1
        db.add(User(email=email.lower(), full_name=args.name, password_hash=hash_password(password),
                    is_super_admin=True, email_verified_at=utcnow()))
        db.commit()
        print(f"Created Super Admin {email}.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
