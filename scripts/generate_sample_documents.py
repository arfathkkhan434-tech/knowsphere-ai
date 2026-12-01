"""Generate the synthetic PDF/DOCX sample documents in sample_documents/.

All content describes the fictional company "Novacrest Systems" and exists only
to demonstrate KnowSphere AI. Run:  python scripts/generate_sample_documents.py
"""
from __future__ import annotations

from pathlib import Path

import docx
import pymupdf

ROOT = Path(__file__).resolve().parents[1] / "sample_documents"
DISCLAIMER = (
    "SYNTHETIC DEMONSTRATION DOCUMENT - Novacrest Systems is a fictional company. "
    "This document was generated for testing KnowSphere AI and is not real policy or advice."
)

HANDBOOK_PAGES = [
    (
        "Novacrest Systems - Employee Handbook (2026 Edition)",
        f"{DISCLAIMER}\n\n"
        "Welcome to Novacrest Systems. This handbook summarises how we work, what you can expect "
        "from us, and what we expect from you. Detailed rules are found in the individual policies "
        "(Leave Policy, Work From Home Policy, Information Security Policy, IT Acceptable Use Policy "
        "and Employee Benefits Guide). Where this handbook and a specific policy differ, the specific "
        "policy applies.\n\n"
        "Contents: 1. Employment basics  2. Working hours and pay  3. Conduct  4. Performance and "
        "growth  5. Leaving Novacrest",
    ),
    (
        "1. Employment Basics",
        "Probation period: All new permanent employees complete a probation period of 3 months. "
        "During probation the notice period is 1 week for either party. After probation, the notice "
        "period is 1 month for individual contributors and 2 months for managers.\n\n"
        "Onboarding: New starters receive their laptop on day one and complete mandatory security "
        "awareness training and the code of conduct course within their first 10 working days.\n\n"
        "Employee ID badges: Badges must be worn visibly in all offices. Lost badges must be reported "
        "to facilities@novacrest.example on the same day. A replacement badge costs nothing for the "
        "first loss and 15 USD for subsequent losses.",
    ),
    (
        "2. Working Hours and Pay",
        "Standard working hours are 40 hours per week, Monday to Friday. Flexible start times between "
        "07:30 and 10:00 are allowed, as long as employees are available during core collaboration "
        "hours (10:00-15:00).\n\n"
        "Overtime: Employees in non-exempt roles are paid overtime at 1.5 times the hourly rate for "
        "hours worked beyond 40 per week, when approved in advance by their manager.\n\n"
        "Pay day: Salaries are paid monthly on the 25th of each month. If the 25th falls on a weekend "
        "or public holiday, salaries are paid on the previous working day.\n\n"
        "Expenses: Business expenses must be submitted in the Expensify tool within 30 days with "
        "itemised receipts. Business meals while travelling are reimbursed up to 60 USD per day.",
    ),
    (
        "3. Code of Conduct",
        "We expect all employees to act with integrity and respect. Harassment, discrimination and "
        "bullying are not tolerated. Concerns can be reported to your manager, to the People & Culture "
        "Team, or anonymously through the EthicsLine at ethics.novacrest.example.\n\n"
        "Gifts: Employees may accept gifts or hospitality from suppliers or customers worth up to "
        "100 USD per year from the same source. Anything above this value must be declared in the "
        "gift register and approved by Finance.\n\n"
        "Conflicts of interest: Outside employment or business interests that could conflict with "
        "your role must be disclosed to your manager and the People & Culture Team.\n\n"
        "Dress code: Smart casual. Client-facing staff dress appropriately for customer meetings.",
    ),
    (
        "4. Performance and Growth",
        "Performance reviews take place twice a year, in June and December. Each review includes a "
        "self-assessment, manager feedback and goal setting for the next cycle.\n\n"
        "Salary reviews take place once a year in January, based on performance, market data and "
        "role level.\n\n"
        "Learning budget: Every employee has an annual learning and development budget of 1,500 USD "
        "for courses, certifications, books and conferences. Unused budget does not roll over.\n\n"
        "Internal mobility: Employees may apply for internal roles after 12 months in their current "
        "role. Managers cannot block an internal transfer but may agree a handover period of up to "
        "6 weeks.",
    ),
    (
        "5. Leaving Novacrest",
        "Resignation must be submitted in writing to your manager, respecting your notice period. "
        "All company equipment, including laptops, badges and monitors, must be returned on or "
        "before your last working day. Accrued but unused annual leave is paid out in your final "
        "salary. Exit interviews are offered to every leaver and are optional.\n\n"
        "Questions about this handbook: people@novacrest.example",
    ),
]

SECURITY_PAGES = [
    (
        "Novacrest Systems - Information Security Policy",
        f"{DISCLAIMER}\n\n"
        "Policy owner: Chief Information Security Officer. Version 5.0, effective 1 February 2026.\n\n"
        "Purpose: Protect the confidentiality, integrity and availability of Novacrest and customer "
        "information. This policy applies to all employees, contractors and third parties with access "
        "to Novacrest systems.",
    ),
    (
        "1. Passwords and Authentication",
        "Passwords must be at least 14 characters long. Use a passphrase and the company password "
        "manager (1Password). Passwords must never be reused across systems.\n\n"
        "Multi-factor authentication (MFA) is mandatory for email, VPN, the HR portal, source code "
        "repositories and all cloud consoles. Hardware security keys are required for administrators.\n\n"
        "Accounts are locked after 10 failed login attempts. Contact the IT Service Desk to unlock.",
    ),
    (
        "2. Data Classification",
        "All information is classified into four levels:\n"
        "- Public: approved for public release (marketing website, press releases).\n"
        "- Internal: for employees only (policies, org charts).\n"
        "- Confidential: limited to people with a business need (customer data, financials, contracts).\n"
        "- Restricted: highest sensitivity (security keys, salary data, M&A plans). Restricted data must "
        "be encrypted at rest and in transit, and access must be approved by the data owner.\n\n"
        "Confidential and Restricted data must never be sent to personal email or stored on personal "
        "devices.",
    ),
    (
        "3. Incident Reporting",
        "Report any suspected security incident immediately - and at most within 1 hour - to "
        "security@novacrest.example or by calling the 24/7 security hotline on extension 7000.\n\n"
        "Examples of incidents: lost or stolen laptops or phones, phishing emails you clicked, "
        "malware alerts, data sent to the wrong recipient, or suspicious account activity.\n\n"
        "Do not try to investigate incidents yourself and do not delete evidence.",
    ),
    (
        "4. Clean Desk, Travel and Training",
        "Lock your screen (Windows key + L) whenever you leave your device. Confidential documents "
        "must be locked away at the end of the day.\n\n"
        "When travelling, keep devices with you and use a privacy screen in public places. Crossing "
        "borders with Restricted data requires approval from the security team.\n\n"
        "Security awareness training is mandatory for all staff every year. Phishing simulations are "
        "run quarterly. Employees who fail two simulations in a row complete additional training.",
    ),
]

BENEFITS = [
    ("heading", "Novacrest Systems - Employee Benefits Guide 2026"),
    ("para", DISCLAIMER),
    ("heading2", "Health Insurance"),
    ("para", "Novacrest covers 100% of the health insurance premium for employees and 75% for "
             "dependants (spouse/partner and children). Coverage starts on the first day of employment."),
    ("para", "The standard plan includes medical, dental and vision coverage. Dental coverage includes "
             "two check-ups per year. Vision coverage includes one eye exam per year and up to 200 USD "
             "for glasses or contact lenses every two years."),
    ("heading2", "Retirement Plan"),
    ("para", "Employees can contribute to the company retirement plan. Novacrest matches 100% of "
             "employee contributions up to 5% of base salary. Matching contributions vest after 2 years "
             "of service."),
    ("heading2", "Wellbeing"),
    ("para", "Every employee receives a wellbeing allowance of 75 USD per month that can be used for gym "
             "memberships, fitness classes, meditation apps or sports equipment."),
    ("para", "The Employee Assistance Programme (EAP) offers 8 free confidential counselling sessions "
             "per year for employees and their immediate family members."),
    ("heading2", "Other Benefits"),
    ("table", [
        ("Benefit", "Details"),
        ("Life insurance", "3x annual base salary"),
        ("Learning budget", "1,500 USD per year"),
        ("Home office stipend", "500 USD one-time"),
        ("Internet allowance", "40 USD per month for hybrid workers"),
        ("Employee referral bonus", "2,000 USD per successful hire, paid after the new hire's probation"),
        ("Bike-to-work scheme", "Tax-efficient bicycle lease up to 2,500 USD"),
    ]),
    ("heading2", "Enrolment"),
    ("para", "Benefits enrolment is completed in PeopleHub within 30 days of joining. Changes can be "
             "made during the annual open enrolment window in November or after a qualifying life event "
             "such as marriage or the birth of a child."),
]


def write_pdf(path: Path, pages: list[tuple[str, str]]) -> None:
    pdf = pymupdf.open()
    for title, body in pages:
        page = pdf.new_page(width=595, height=842)  # A4
        page.insert_textbox(pymupdf.Rect(56, 56, 539, 100), title, fontsize=16, fontname="helv")
        rc = page.insert_textbox(pymupdf.Rect(56, 104, 539, 800), body, fontsize=11, fontname="helv")
        if rc < 0:
            raise RuntimeError(f"Text overflow on page '{title}'")
    pdf.set_metadata({"title": pages[0][0], "author": "KnowSphere AI sample generator"})
    pdf.save(path)
    pdf.close()


def write_docx(path: Path) -> None:
    d = docx.Document()
    for kind, content in BENEFITS:
        if kind == "heading":
            d.add_heading(content, level=1)
        elif kind == "heading2":
            d.add_heading(content, level=2)
        elif kind == "para":
            d.add_paragraph(content)
        elif kind == "table":
            t = d.add_table(rows=len(content), cols=2)
            t.style = "Light Grid Accent 1"
            for r, (a, b) in enumerate(content):
                t.cell(r, 0).text, t.cell(r, 1).text = a, b
    d.save(path)


def main() -> None:
    (ROOT / "hr").mkdir(parents=True, exist_ok=True)
    (ROOT / "policies").mkdir(parents=True, exist_ok=True)
    write_pdf(ROOT / "hr" / "Employee_Handbook.pdf", HANDBOOK_PAGES)
    write_pdf(ROOT / "policies" / "Information_Security_Policy.pdf", SECURITY_PAGES)
    write_docx(ROOT / "hr" / "Employee_Benefits.docx")
    print(f"Sample documents written to {ROOT}")


if __name__ == "__main__":
    main()
