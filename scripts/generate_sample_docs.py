"""Generate realistic multi-page synthetic HR & IT policy PDFs for RAG ingestion."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer


def _write_pdf(output_path: Path, title: str, metadata_line: str, pages: list[list[tuple[str, str]]]) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "DocTitle",
        parent=styles["Title"],
        fontSize=18,
        spaceAfter=10,
    )
    heading_style = ParagraphStyle(
        "SectionHeading",
        parent=styles["Heading2"],
        fontSize=13,
        spaceBefore=12,
        spaceAfter=6,
    )
    body_style = ParagraphStyle(
        "Body",
        parent=styles["BodyText"],
        fontSize=10.5,
        leading=15,
        spaceAfter=8,
    )
    meta_style = ParagraphStyle(
        "Meta",
        parent=styles["Italic"],
        fontSize=9.5,
        spaceAfter=14,
    )

    story = []
    for p_idx, sections in enumerate(pages):
        if p_idx == 0:
            story.append(Paragraph(title, title_style))
            story.append(Paragraph(metadata_line, meta_style))
        for heading, text in sections:
            story.append(Paragraph(heading, heading_style))
            for para in text.strip().split("\n\n"):
                story.append(Paragraph(para.replace("\n", "<br/>"), body_style))
            story.append(Spacer(1, 0.1 * inch))
        if p_idx < len(pages) - 1:
            story.append(PageBreak())

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=LETTER,
        leftMargin=0.8 * inch,
        rightMargin=0.8 * inch,
        topMargin=0.8 * inch,
        bottomMargin=0.8 * inch,
        title=title,
    )
    doc.build(story)


def generate_all(base_dir: Path) -> list[Path]:
    created: list[Path] = []

    # 1. HR Employee Leave Policy (3 pages)
    p = base_dir / "hr" / "Employee_Leave_Policy.pdf"
    _write_pdf(
        p,
        "Acme Corp Employee Leave Policy",
        "Department: Human Resources | Version: 2.1 | Effective Date: 2026-01-01 | Audience: All Employees",
        [
            [
                (
                    "1. Purpose and Scope",
                    "This policy establishes the paid and unpaid leave entitlements for all full-time employees at Acme Corp across India offices (Hyderabad and Bengaluru). Part-time and contract workers are governed by their individual service agreements.\n\n"
                    "All leave requests must be submitted through the HR portal prior to the leave start date, except in emergencies where notification must be sent to the reporting manager within 24 hours.",
                ),
                (
                    "2. Annual Leave Entitlement",
                    "Full-time employees are entitled to 24 working days of paid annual leave per calendar year (accrued at 2 days per month of completed service).\n\n"
                    "2.1 Carry Forward Rules: Employees may carry forward up to 5 unused annual leave days into the next calendar year. Any balance above 5 days lapses automatically on December 31 unless approved by the Head of People Operations.\n\n"
                    "2.2 Minimum Notice: Planned annual leave of 1 to 2 days requires 2 business days advance notice. Leave of 3 or more consecutive days requires at least 10 business days advance notice and manager approval.",
                ),
            ],
            [
                (
                    "3. Sick and Medical Leave",
                    "Employees receive 12 paid sick leave days per calendar year. Sick leave does not carry forward to the following year and is not eligible for cash encashment.\n\n"
                    "3.1 Medical Certificate Requirement: A registered medical practitioner certificate is mandatory for sick leave extending beyond 3 consecutive working days. Employees should upload the certificate via the HR portal within 3 days of returning to work.\n\n"
                    "3.2 Emergency Notification: Notify your reporting manager before 10:00 AM on the first day of unexpected illness via Teams or email.",
                ),
                (
                    "4. Casual Leave",
                    "Full-time employees receive 6 paid casual leave days per calendar year for urgent personal matters. Casual leave cannot exceed 2 consecutive days at a time and cannot be carried forward.",
                ),
            ],
            [
                (
                    "5. Parental Leave (Maternity and Paternity)",
                    "5.1 Maternity Leave: Eligible female employees with at least 80 days of service in the preceding 12 months receive 26 weeks of paid maternity leave for the first two surviving children (12 weeks for subsequent births).\n\n"
                    "5.2 Paternity Leave: Eligible employees receive 10 consecutive working days of paid paternity leave, which must be taken within 60 days of the child's birth or adoption.",
                ),
                (
                    "6. Applying for Leave and Support Contacts",
                    "To apply for annual, sick, or casual leave: (1) Open the HR Portal, (2) Navigate to Time Off -> New Request, (3) Select the leave type and date range, (4) Add a brief reason for manager context, and (5) Submit for approval.\n\n"
                    "For policy exceptions or clarifications, contact hr-helpdesk@acme-corp.test or post in #hr-helpdesk.",
                ),
            ],
        ],
    )
    created.append(p)

    # 2. HR Work From Home Policy (2 pages)
    p = base_dir / "hr" / "Work_From_Home_Policy.pdf"
    _write_pdf(
        p,
        "Acme Corp Work From Home Policy",
        "Department: Human Resources | Version: 1.4 | Effective Date: 2026-01-15 | Audience: All Employees",
        [
            [
                (
                    "1. Hybrid Work Eligibility",
                    "Acme Corp operates a hybrid workplace model. All permanent employees who have completed their 90-day probation period are eligible to work from home (WFH) up to 2 days per week, subject to departmental approval.\n\n"
                    "Core in-office collaboration days are Tuesday and Wednesday. Roles requiring physical presence (facilities, hardware lab, front desk) may have adjusted schedules determined by the department head.",
                ),
                (
                    "2. Remote Work Approval Process",
                    "Regular hybrid WFH days are scheduled quarterly with the reporting manager. Ad-hoc WFH requests (up to 5 consecutive business days for family or health needs) must be submitted at least 2 business days in advance through the HR portal.\n\n"
                    "Extended temporary remote work exceeding 2 weeks requires written approval from both the VP of the department and Human Resources.",
                ),
            ],
            [
                (
                    "3. Equipment and Security Expectations",
                    "Employees working remotely must use company-issued laptops with full-disk encryption enabled, connect via the corporate VPN for all internal resources, and maintain a reliable broadband connection of at least 25 Mbps.\n\n"
                    "Public Wi-Fi networks must never be used for accessing confidential employee or customer systems without the corporate VPN active.",
                ),
                (
                    "4. Working Hours and Availability",
                    "Employees working from home are expected to maintain core collaboration hours from 10:00 AM to 4:00 PM IST, remain reachable on Teams/Slack, and attend scheduled video meetings with camera optional unless specified.\n\n"
                    "For WFH ergonomics or policy questions, email hr-helpdesk@acme-corp.test.",
                ),
            ],
        ],
    )
    created.append(p)

    # 3. IT Password Reset & Account Security Guide (2 pages)
    p = base_dir / "it" / "Password_Reset_and_Security_Guide.pdf"
    _write_pdf(
        p,
        "IT Password Reset and Account Security Guide",
        "Department: IT | Version: 3.0 | Effective Date: 2026-02-01 | Audience: All Employees",
        [
            [
                (
                    "1. Self-Service Password Reset",
                    "Employees can reset a forgotten corporate SSO password using the self-service portal at https://sso.acme-corp.test/reset without contacting IT.\n\n"
                    "Step 1: Enter your corporate email address (e.g., firstname.lastname@acme-corp.test).\n"
                    "Step 2: Complete Multi-Factor Authentication (MFA) approval using the Authenticator app push notification.\n"
                    "Step 3: Set a new password meeting the complexity requirements below.\n"
                    "Step 4: Wait 2 minutes for synchronization across email, Teams, and VPN.",
                ),
                (
                    "2. Password Complexity Requirements",
                    "Passwords must be at least 14 characters long and include uppercase letters, lowercase letters, numbers, and at least one special character. Reusing any of the previous 10 passwords is prohibited.\n\n"
                    "Passwords do not expire periodically unless compromised, in which case IT Security enforces an immediate reset.",
                ),
            ],
            [
                (
                    "3. Account Lockouts and MFA Reset",
                    "Five consecutive failed login attempts lock an account automatically for 15 minutes. If you remain locked out or lost your MFA device, raise an IT support ticket via the Helpdesk Agent or email it-helpdesk@acme-corp.test for identity verification.",
                ),
                (
                    "4. Reporting Phishing and Security Incidents",
                    "Never share passwords or MFA codes with anyone, including IT staff. Report suspicious emails immediately to security@acme-corp.test or use the Report Phish button in Outlook.",
                ),
            ],
        ],
    )
    created.append(p)

    # 4. IT VPN Configuration & Troubleshooting Manual (3 pages)
    p = base_dir / "it" / "VPN_and_Laptop_Troubleshooting_Manual.pdf"
    _write_pdf(
        p,
        "IT VPN Configuration and Laptop Troubleshooting Manual",
        "Department: IT | Version: 2.3 | Effective Date: 2026-02-10 | Audience: All Employees",
        [
            [
                (
                    "1. Requesting and Configuring Corporate VPN",
                    "Corporate VPN (WireGuard Enterprise) is required whenever accessing internal engineering tools, staging databases, or HR systems outside the office network.\n\n"
                    "1.1 Requesting Access: Full-time employees receive standard VPN access automatically on day 1. Contractors or employees needing elevated engineering VLAN access must submit an IT ticket specifying the target environment and manager approval.\n\n"
                    "1.2 Configuration Steps: Open the Company Portal / Software Center, install 'Acme VPN Client', sign in with your corporate SSO account, approve MFA, and select the 'India-Auto' gateway profile.",
                ),
            ],
            [
                (
                    "2. Laptop Wi-Fi Connectivity Troubleshooting",
                    "If your laptop cannot connect to corporate Wi-Fi (Acme-Corp-5G) or home Wi-Fi:\n\n"
                    "Step 1: Toggle Wi-Fi off for 15 seconds and back on, or disable Airplane Mode.\n"
                    "Step 2: Forget the Wi-Fi network in OS network settings and reconnect using your current corporate SSO password (after a password reset, cached credentials often fail).\n"
                    "Step 3: Restart the wireless adapter or reboot the laptop.\n"
                    "Step 4: Run a quick check on whether other devices can access the same network to isolate router vs. laptop issues.\n"
                    "Step 5: On corporate Windows/macOS laptops, ensure the system clock is synced accurately — certificate auth fails if clock drift exceeds 5 minutes.\n\n"
                    "If the issue persists after these steps, please open an IT support ticket under category IT / Hardware or Network.",
                ),
            ],
            [
                (
                    "3. Laptop Hardware Issues (Keyboard, Display, Battery)",
                    "For a malfunctioning laptop keyboard: (1) Test an external USB keyboard if available, (2) Restart the laptop and check if the keys work in BIOS/login screen, (3) Check Sticky Keys / Filter Keys accessibility settings, (4) Ensure no debris is stuck under keys.\n\n"
                    "For persistent hardware defects, IT provides loaner laptops from the Hyderabad (Floor 3 IT Desk) and Bengaluru (Floor 2 IT Desk) stockrooms. Contact it-helpdesk@acme-corp.test or create a ticket through this assistant.",
                ),
                (
                    "4. VPN Connection Failures",
                    "If VPN hangs at 'Authenticating': verify internet access without VPN, quit and relaunch the Acme VPN Client, verify your MFA app time is synced, and switch from 'India-Auto' to 'India-Backup'. If error code WG-403 appears, your VPN certificate may have expired — raise an IT ticket to reprovision.",
                ),
            ],
        ],
    )
    created.append(p)

    # 5. HR Admin Internal Guidelines (audience = hr_admin, tests RBAC metadata filtering!)
    p = base_dir / "hr" / "HR_Admin_Internal_Procedure.pdf"
    _write_pdf(
        p,
        "HR Admin Internal Audit Procedure",
        "Department: Human Resources | Version: 1.0 | Effective Date: 2026-01-01 | Audience: HR Admin Only",
        [
            [
                (
                    "1. Restricted HR Admin Leave Exception Procedure",
                    "CONFIDENTIAL — HR ADMIN ONLY. HR Administrators reviewing compassionate or extended medical leave exceptions beyond 30 days must record the exception code HR-EXC-2026 in the quarterly compliance ledger and obtain VP People sign-off.",
                ),
            ],
        ],
    )
    created.append(p)

    return created


if __name__ == "__main__":
    out_dir = Path("documents")
    paths = generate_all(out_dir)
    for path in paths:
        print(f"Generated: {path}")
