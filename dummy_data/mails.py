"""Demo mails for Horizon's mail handler: each insurer sends the broker the policy schedules
behind HIRO's sample premium invoice, one PDF per policy (dummy_data/policies.py).

    uv run python -m dummy_data --mails ../mailhandler/data/demo_mails     (make demo-mails)

The mail handler sorts them as "New policy" (the subject says "policy schedules"; nothing
in subject or body says invoice or renewal) and hands every PDF to HIPPO as its own run.
"""

from __future__ import annotations

from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from datetime import datetime, timezone
from pathlib import Path

from .policies import insurers, pdf_bytes, spec_for


def demo_mails() -> dict[str, EmailMessage]:
    """File name -> mail, one per insurer."""
    out = {}
    sent = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
    for ins in insurers():
        msg = EmailMessage()
        user, domain = ins.contact.split("@")
        msg["From"] = Address(ins.name, user, domain)
        msg["To"] = "policies@company.test"
        msg["Subject"] = f"New policy schedules 2027: {ins.holder}"
        msg["Date"] = format_datetime(sent)
        msg["Message-ID"] = make_msgid(domain=domain)
        msg.set_content(
            f"Hello,\n\nAttached are the policy schedules for {ins.holder} for 2027, "
            f"{len(ins.policies)} policies, one document each. Please register them.\n\n"
            f"Kind regards\n{ins.name}\n")
        for p in ins.policies:
            s = spec_for(ins, p)
            msg.add_attachment(pdf_bytes(s.title, s.lines, s.author), maintype="application", subtype="pdf",
                               filename=s.filename)
        out[f"policies_{ins.folder}.eml"] = msg
    return out


def write_demo_mails(folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for name, msg in demo_mails().items():
        path = folder / name
        path.write_bytes(bytes(msg))
        written.append(path)
    return written
