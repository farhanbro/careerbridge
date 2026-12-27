"""Standardized BRAC University CV PDF generator using fpdf2."""

from datetime import datetime, timezone
from fpdf import FPDF

from app.database import Record, parse_json_list


def _safe_text(value: object) -> str:
    """Sanitize text for core PDF Helvetica encoding (latin-1 safe)."""
    text = str(value or "").strip()
    replacements = {
        "\u2013": "-",
        "\u2014": "--",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "*",
        "\u2026": "...",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text.encode("latin-1", errors="replace").decode("latin-1")


class BracResumePDF(FPDF):
    """Branded BRAC University / CareerBridge CV layout."""

    def footer(self) -> None:
        self.set_y(-14)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(100, 116, 139)
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        self.cell(
            0,
            8,
            f"Generated via CareerBridge BRAC | BRAC University Talent Portal | {timestamp}",
            align="C",
        )


def _section_heading(pdf: BracResumePDF, title: str) -> None:
    """Draw a navy BRAC-themed section header with bottom accent line."""
    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(11, 45, 92)  # BRAC Navy
    pdf.cell(0, 7, title.upper(), ln=True)
    y = pdf.get_y()
    pdf.set_draw_color(37, 99, 235)  # BRAC Accent Blue
    pdf.set_line_width(0.5)
    pdf.line(15, y, 195, y)
    pdf.ln(3)


def generate_student_resume_pdf(student: Record) -> bytes:
    """Render a clean standardized BRAC CV PDF and return raw bytes."""
    pdf = BracResumePDF(orientation="P", unit="mm", format="A4")
    pdf.set_margins(15, 14, 15)
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    # Header Banner
    pdf.set_fill_color(11, 45, 92)  # BRAC Deep Navy
    pdf.rect(0, 0, 210, 38, style="F")

    pdf.set_xy(15, 10)
    pdf.set_font("Helvetica", "B", 20)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(0, 9, _safe_text(student.full_name), ln=True)

    pdf.set_x(15)
    pdf.set_font("Helvetica", "", 10.5)
    pdf.set_text_color(191, 219, 254)
    subtitle = (
        f"BRAC University | Department of {_safe_text(student.department)} | "
        f"ID: {_safe_text(student.brac_id)}"
    )
    pdf.cell(0, 6, subtitle, ln=True)

    email = student.user.email if student.user else "N/A"
    phone = student.phone or "Not provided"
    pdf.set_x(15)
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_text_color(226, 232, 240)
    pdf.cell(0, 6, _safe_text(f"Email: {email}   |   Phone: {phone}"), ln=True)

    pdf.set_y(44)

    # Academic & Experience Snapshot Box
    pdf.set_fill_color(241, 245, 249)
    pdf.set_draw_color(203, 213, 225)
    pdf.rect(15, 44, 180, 16, style="DF")

    pdf.set_xy(20, 48)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(60, 8, f"CGPA: {float(student.cgpa):.2f} / 4.00", border=0)
    pdf.cell(60, 8, f"Experience: {float(student.experience_years):.1f} Years", border=0)
    pdf.cell(50, 8, f"Dept: {_safe_text(student.department)}", border=0, ln=True)

    pdf.set_y(65)

    # Career Summary / Bio
    _section_heading(pdf, "Profile Summary")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(30, 41, 59)
    bio_text = _safe_text(
        student.bio
        or "Motivated BRAC University student seeking impactful internship and full-time software, analytics, or business opportunities."
    )
    pdf.multi_cell(0, 5.5, bio_text)

    # Education
    _section_heading(pdf, "Education")
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 6, "BRAC University, Dhaka, Bangladesh", ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(51, 65, 85)
    pdf.cell(
        0,
        5.5,
        _safe_text(
            f"B.Sc. / Undergraduate Program in {student.department} | Student ID: {student.brac_id} | Current CGPA: {float(student.cgpa):.2f}"
        ),
        ln=True,
    )

    # Technical & Core Skills
    _section_heading(pdf, "Technical & Professional Skills")
    skills = [s.strip() for s in parse_json_list(student.get("skills")) if s.strip()]
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(30, 41, 59)
    if skills:
        skill_lines = "   |   ".join(_safe_text(s) for s in skills)
        pdf.multi_cell(0, 6, skill_lines)
    else:
        pdf.cell(0, 6, "No skills listed yet.", ln=True)

    # Experience Summary
    _section_heading(pdf, "Experience & Readiness")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(30, 41, 59)
    exp_yrs = float(student.experience_years or 0.0)
    if exp_yrs > 0:
        pdf.multi_cell(
            0,
            5.5,
            f"Verified {exp_yrs:.1f} year(s) of practical academic project, internship, or industry experience recorded in CareerBridge BRAC.",
        )
    else:
        pdf.multi_cell(
            0,
            5.5,
            "Entry-level candidate prepared for structured university internships, trainee roles, and academic research assistantships.",
        )

    return bytes(pdf.output())
