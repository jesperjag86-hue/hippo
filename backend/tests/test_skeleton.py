from dummy_data.policies import policy_specs


def test_sample_data_layout(sample_data):
    pdfs = {p.relative_to(sample_data).as_posix() for p in sample_data.glob("*/*.pdf")}
    assert pdfs == {f"{s.folder}/{s.filename}" for s in policy_specs()}
    for pdf in pdfs:  # every policy has its answer file next to it
        assert (sample_data / pdf).with_suffix(".json").is_file(), pdf


def test_policies_and_secrets_are_not_tracked_by_git(repo_root):
    ignore = (repo_root / ".gitignore").read_text().splitlines()
    assert {".data/", ".env", ".run/", ".cache/", ".runs-data/"} <= set(ignore)


def hiro_invoice_lines() -> list[dict] | None:
    """The policy lines of HIRO's sample premium invoices, from the hiro project itself
    (HIRO_PROJECT_DIR, default ../hiro), or None when it is not next to this one."""
    import json
    import os
    import subprocess
    from pathlib import Path

    hiro = Path(os.environ.get("HIRO_PROJECT_DIR", Path(__file__).resolve().parents[3] / "hiro"))
    backend = hiro / "backend"  # the hiro project's Python (its hyperparams.py is in the project root)
    if not (backend / "dummy_data" / "insurance.py").is_file():
        return None
    code = ("import json; from dummy_data.insurance import insurance_specs; "
            "print(json.dumps([{**l, 'issuer': s.insurer[0], 'customer': s.policyholder[0], 'currency': s.currency} "
            "for s in insurance_specs() for l in s.expected()['lines'] if l['policy_number'] and l['cover'] "
            "not in ('discount', 'fee')]))")
    out = subprocess.run(["uv", "run", "--quiet", "--project", str(backend), "python", "-c", code],
                         cwd=backend, capture_output=True, text=True, timeout=120,
                         env={**os.environ, "PYTHONPATH": str(hiro)})
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_sample_policies_are_the_policies_on_hiros_invoices():
    """Every policy HIRO bills has its schedule here with the same insurer, policyholder,
    currency, period and premium; except the two differences HIRO's check is meant to find."""
    import pytest

    lines = hiro_invoice_lines()
    if lines is None:
        pytest.skip("the hiro project is not next to this one (HIRO_PROJECT_DIR)")
    specs = {s.expected["policy_number"]: s for s in policy_specs()}
    policies = {n: s.expected for n, s in specs.items()}
    missing, differs = [], []
    for line in lines:
        policy = policies.get(line["policy_number"])
        if policy is None:
            missing.append(line["policy_number"])
            continue
        assert (policy["insurer"], policy["policyholder"], policy["currency"]) == (
            line["issuer"], line["customer"], line["currency"]), line["policy_number"]
        assert (policy["period_start"], policy["period_end"]) == (line["period_start"], line["period_end"])
        tax = specs[line["policy_number"]].policy.tax
        if policy["premium"] != line["premium"]:
            differs.append((line["policy_number"], policy["premium"], line["premium"]))
        else:  # the tax printed on the policy is the tax the invoice bills
            assert (tax[1] if tax else 0.0) == line["tax"], line["policy_number"]
    assert missing == ["AVB-339201"]  # HIRO: not in HIPPO
    assert differs == [("CYB-55871-07", 2150.0, 2450.0)]  # HIRO: the premium differs from the policy
    assert set(policies) <= {line["policy_number"] for line in lines}  # nothing here HIRO does not bill


def test_demo_register_is_the_sample_policies():
    from dummy_data.register import demo_policies

    assert [p["policy_number"] for p in demo_policies()] == [s.expected["policy_number"] for s in policy_specs()]


def test_demo_mails_bring_every_policy_and_read_as_new_policies():
    from dummy_data.mails import demo_mails

    mails = demo_mails()
    names = [a.get_filename() for m in mails.values() for a in m.iter_attachments()]
    assert sorted(names) == sorted(s.filename for s in policy_specs())
    for m in mails.values():  # the mail handler's keyword rules: no invoice or renewal words before "policy"
        text = f"{m['Subject']} {m.get_body(('plain',)).get_content()}".lower()
        assert "polic" in text and not any(w in text for w in ("invoice", "faktura", "renewal", "compare", "?"))
