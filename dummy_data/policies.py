"""Sample insurance policies (policy schedules), coupled with HIRO's sample premium invoices.

HIRO (the invoice pipeline, ../hiro, dummy_data/insurance.py) has three sample premium
invoices: Tryg to Vesterhavets Byggeselskab A/S (DKK), Länsförsäkringar to Lindqvist
Logistik AB (SEK) and Aviva to Ashcombe Hotels Ltd (GBP), with 21 policies between them.
Here is the policy schedule behind every one of those invoice lines: the same insurer,
policyholder and address, policy number, cover, insured object, period and premium. So
the demo tells one story: HIPPO reads and stores the policies, HIRO checks each invoice
line against the stored policy (GET /api/records). Two differences are on purpose, so
HIRO's check has something to show:

  - Aviva's cyber policy CYB-55871-07 says a premium of GBP 2,150.00; the invoice bills
    2,450.00 (HIRO: the premium differs from the policy),
  - Länsförsäkringar's business interruption policy AVB-339201 has no schedule here, so
    it is never stored in HIPPO (HIRO: not in HIPPO).

And one for HIPPO itself: Tryg's liability policy 62-004-1129 has a non-standard clause,
which the cover step reports as an issue for the underwriter.

The insurers are real companies (as on HIRO's invoices); every other detail (addresses,
numbers, policyholders, amounts, contacts) is made up.

    uv run python -m dummy_data            # the PDFs and answer files into .data/
    uv run python -m dummy_data --mails D  # the demo mails (.eml) for the mail handler into D
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable

import pymupdf

from .answers import write_expected


# ---------------------------------------------------------------- formats

def money_dk(x: float) -> str:  # 38.450,00
    return f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def money_se(x: float) -> str:  # 64 300,00
    return f"{x:,.2f}".replace(",", " ").replace(".", ",")


def money_en(x: float) -> str:  # 18,400.00
    return f"{x:,.2f}"


@dataclass(frozen=True)
class Language:
    """The words and formats of a policy schedule in one language."""

    heading: str  # "POLICEOVERSIGT"
    number: str
    holder: str
    address: str
    broker: str
    period: str
    insured: str
    cover: str
    exclusions: str
    sums: str
    sum_insured: str
    no_sum: str  # motor: no single sum insured (market value)
    deductible: str
    premium: str
    terms: str
    clauses: str
    title: str  # "Policeoversigt {number}"
    money: Callable[[float], str]
    day: Callable[[date], str]
    currency_after: str  # " kr." / " SEK" / "" (GBP is written before the amount)
    currency_before: str = ""


DANISH = Language(
    "POLICEOVERSIGT", "Policenummer", "Forsikringstager", "Adresse", "Forsikringsmægler", "Forsikringsperiode",
    "Forsikret", "DÆKNING", "UNDTAGELSER", "SUMMER OG PRÆMIE", "Forsikringssum", "Forsikringssum: markedsværdi",
    "Selvrisiko pr. skade", "Årlig præmie ekskl. afgifter", "Forsikringsbetingelser", "SÆRLIGE VILKÅR",
    "Policeoversigt {number}", money_dk, lambda d: d.strftime("%d.%m.%Y"), " kr.",
)
SWEDISH = Language(
    "FÖRSÄKRINGSBREV", "Försäkringsnummer", "Försäkringstagare", "Adress", "Försäkringsmäklare", "Försäkringstid",
    "Försäkrat", "FÖRSÄKRINGEN OMFATTAR", "UNDANTAG", "BELOPP OCH PREMIE", "Försäkringsbelopp",
    "Försäkringsbelopp: marknadsvärde", "Självrisk", "Årspremie (exkl. skatt)", "Villkor", "SÄRSKILDA VILLKOR",
    "Försäkringsbrev {number}", money_se, lambda d: d.isoformat(), " SEK",
)
ENGLISH = Language(
    "POLICY SCHEDULE", "Policy number", "Policyholder", "Address", "Broker", "Period of insurance",
    "Insured", "COVER", "EXCLUSIONS", "LIMITS AND PREMIUM", "Sum insured / limit of indemnity",
    "Sum insured: market value of each vehicle", "Excess each claim",
    "Annual premium (excluding Insurance Premium Tax)", "Policy wording", "SPECIAL CONDITIONS",
    "Policy schedule {number}", money_en, lambda d: d.strftime("%d/%m/%Y"), "", "GBP ",
)


@dataclass(frozen=True)
class Policy:
    number: str
    description: str  # the kind of cover, as on HIRO's invoice line
    line_of_business: str  # in English (PolicyValues.line_of_business)
    insured: str  # the insured object, as on HIRO's invoice line
    premium: float  # annual, before tax: as billed on HIRO's invoice (except where noted)
    sum_insured: float | None  # None: no single sum (motor: market value)
    deductible: float
    cover: list[str]
    exclusions: list[str]
    clauses: list[str] = field(default_factory=list)  # special conditions, printed as is
    issues: list[str] = field(default_factory=list)  # what a good read reports for the underwriter


@dataclass(frozen=True)
class Insurer:
    """One insurer's policies for one policyholder: one schedule (PDF) per policy."""

    folder: str
    name: str
    address: str
    contact: str  # the mail address the schedules come from
    holder: str
    holder_address: str
    broker: str
    currency: str
    language: Language
    terms: str
    policies: list[Policy]
    period: tuple[date, date] = (date(2027, 1, 1), date(2027, 12, 31))


@dataclass(frozen=True)
class PolicySpec:
    """One sample policy: where its PDF goes, its text, and the correct answer."""

    folder: str
    filename: str
    title: str  # the PDF's title (document properties)
    author: str
    lines: list[str]  # the text, top to bottom; "## ..." is a section heading
    expected: dict  # the answer file: the correct values (scalars only: list wording varies)
    cover: dict  # coverage_lines, exclusions, issues: what a good read finds


def insurers() -> list[Insurer]:
    """The policies behind HIRO's three sample premium invoices."""
    return [
        Insurer(
            "tryg_forsikring", "Tryg Forsikring A/S", "Strandvejen 210, 2900 Hellerup  ·  CVR 41 22 83 90",
            "erhverv@tryg.example", "Vesterhavets Byggeselskab A/S", "Havnegade 12, 6700 Esbjerg",
            "Nordvind Assurance Partners A/S", "DKK", DANISH, "Tryg Erhverv 2027, standardbetingelser",
            [
                Policy("40-118-0233", "Bygningsforsikring, erhverv", "commercial property: building",
                       "Havnegade 12, 6700 Esbjerg (lager og kontor, 1.850 m²)", 38450.0, 42_000_000.0, 10_000.0,
                       ["Brand, lynnedslag og eksplosion", "Storm og skypumpe", "Vandskade fra rør og installationer",
                        "Indbrud og hærværk", "Glas og sanitet"],
                       ["Krig, terror og atomskade", "Slid og gradvis forringelse", "Oversvømmelse fra hav og vandløb"]),
                Policy("40-118-0234", "Løsøreforsikring", "commercial property: contents",
                       "Driftsinventar og varelager, Havnegade 12", 12980.0, 9_500_000.0, 10_000.0,
                       ["Brand", "Tyveri og indbrud", "Vandskade", "Elskade på maskiner"],
                       ["Svind og manko", "Penge og værdipapirer"]),
                Policy("51-220-7781", "Motorkøretøj, varebil", "motor: van",
                       "Ford Transit, reg. AB 12 345", 9640.0, None, 5_000.0,
                       ["Lovpligtig ansvarsforsikring", "Kasko", "Vejhjælp"],
                       ["Kørsel under påvirkning", "Motorløb og væddeløb"]),
                Policy("51-220-7782", "Motorkøretøj, varebil", "motor: van",
                       "Mercedes Sprinter, reg. CD 67 890", 10215.0, None, 5_000.0,
                       ["Lovpligtig ansvarsforsikring", "Kasko", "Vejhjælp"],
                       ["Kørsel under påvirkning", "Motorløb og væddeløb"]),
                Policy("51-220-7783", "Motorkøretøj, personbil", "motor: car",
                       "Toyota Corolla, reg. EF 24 680", 6380.0, None, 3_000.0,
                       ["Lovpligtig ansvarsforsikring", "Kasko"],
                       ["Kørsel under påvirkning", "Udlejning"]),
                Policy("62-004-1129", "Erhvervs- og produktansvar", "liability",
                       "Bygge- og anlægsvirksomhed, omsætning 48 mio. kr.", 21700.0, 10_000_000.0, 5_000.0,
                       ["Erhvervsansvar", "Produktansvar"],
                       ["Skade på ting under arbejde", "Bøder og erstatning af pønal karakter"],
                       clauses=["Klausul 14: Kontraktuelt ansvar ud over dansk rets almindelige regler er dækket",
                                "op til 2.000.000,00 kr. pr. skade."],
                       issues=["Klausul 14 (kontraktuelt ansvar) is not a standard clause"]),
                Policy("70-310-0045", "Arbejdsskadeforsikring", "workers' compensation",
                       "42 ansatte, bygge og anlæg", 31920.0, None, 0.0,
                       ["Lovpligtig arbejdsskadeforsikring", "Erhvervssygdomme"],
                       ["Skader forvoldt med forsæt"]),
            ],
        ),
        Insurer(
            "lansforsakringar", "Länsförsäkringar AB", "Kungsgatan 44, 111 35 Stockholm  ·  Org.nr 516406-9921",
            "foretag@lansforsakringar.example", "Lindqvist Logistik AB", "Hamnvägen 7, 417 64 Göteborg",
            "Nordvind Assurance Partners AB", "SEK", SWEDISH, "Företagsvillkor 2027",
            [
                Policy("FAS-339201", "Fastighetsförsäkring", "commercial property: building",
                       "Terminalbyggnad, Hamnvägen 7, Göteborg", 64300.0, 85_000_000.0, 25_000.0,
                       ["Brand", "Storm", "Vattenskada", "Inbrott och skadegörelse"],
                       ["Krig och terrorism", "Förslitning"]),
                Policy("FOR-118450", "Fordonsförsäkring, lastbil", "motor: truck",
                       "Volvo FH 500, ABC 123", 28750.0, None, 10_000.0,
                       ["Trafikförsäkring", "Vagnskada", "Stöld"], ["Rattfylleri", "Tävling"]),
                Policy("FOR-118451", "Fordonsförsäkring, lastbil", "motor: truck",
                       "Scania R 450, DEF 456", 27980.0, None, 10_000.0,
                       ["Trafikförsäkring", "Vagnskada", "Stöld"], ["Rattfylleri", "Tävling"]),
                Policy("FOR-118452", "Fordonsförsäkring, personbil", "motor: car",
                       "Volvo XC60, GHI 789", 8420.0, None, 5_000.0,
                       ["Trafikförsäkring", "Vagnskada"], ["Rattfylleri"]),
                Policy("TRA-002214", "Transportförsäkring, gods", "cargo",
                       "Varor under transport, max 2 MSEK per transport", 19600.0, 2_000_000.0, 15_000.0,
                       ["Allriskförsäkring för gods", "Stöld av gods ur låst fordon", "Trafikolycka"],
                       ["Bristfällig förpackning", "Försening"]),
                Policy("ANS-774410", "Verksamhets- och produktansvar", "liability",
                       "Logistik och lagerhållning", 14250.0, 20_000_000.0, 15_000.0,
                       ["Verksamhetsansvar", "Produktansvar"], ["Avtalsansvar", "Ren förmögenhetsskada"]),
                # AVB-339201 (business interruption) is billed by HIRO's invoice but has no
                # schedule here: it is never stored in HIPPO.
            ],
        ),
        Insurer(
            "aviva_insurance", "Aviva Insurance Limited",
            "88 Fenwick Street, London EC3M 5DD  ·  Registered in England No. 09441872",
            "commercial@aviva.example", "Ashcombe Hotels Ltd", "The Old Maltings, Bath BA1 2QF",
            "Nordvind Assurance Partners Ltd", "GBP", ENGLISH, "Aviva Commercial Combined 2027",
            [
                Policy("PRP-55871-01", "Property: Buildings", "commercial property: building",
                       "The Old Maltings Hotel, Bath BA1 2QF", 18400.0, 14_500_000.0, 2_500.0,
                       ["Fire, lightning and explosion", "Storm and flood", "Escape of water", "Theft"],
                       ["Wear and tear", "Subsidence (first 1,000)"]),
                Policy("PRP-55871-02", "Property: Buildings", "commercial property: building",
                       "Ashcombe Lodge, Wells BA5 1TB", 9850.0, 6_200_000.0, 2_500.0,
                       ["Fire, lightning and explosion", "Storm and flood", "Escape of water", "Theft"],
                       ["Wear and tear", "Unoccupied buildings after 60 days"]),
                Policy("PRP-55871-03", "Contents and Stock", "commercial property: contents",
                       "Both sites: furniture, linen, bar stock", 6120.0, 1_800_000.0, 1_000.0,
                       ["Fire and theft", "Accidental damage", "Deterioration of stock"],
                       ["Money and valuables", "Gradual deterioration"]),
                Policy("BIN-55871-04", "Business Interruption", "business interruption",
                       "Gross profit, 24-month indemnity period", 7300.0, 4_000_000.0, 0.0,
                       ["Loss of gross profit", "Increased cost of working"], ["Disease and pandemic"]),
                Policy("LIA-55871-05", "Employers' and Public Liability", "liability",
                       "EL 10m / PL 5m, 64 employees", 5980.0, 10_000_000.0, 250.0,
                       ["Employers' liability", "Public liability", "Products liability"],
                       ["Professional advice", "Pollution (gradual)"]),
                Policy("MOT-55871-06", "Motor Fleet", "motor fleet",
                       "3 vehicles: minibus and 2 vans", 8640.0, None, 500.0,
                       ["Comprehensive", "Windscreen", "Breakdown"], ["Racing", "Unlicensed drivers"]),
                Policy("CYB-55871-07", "Cyber Liability", "cyber",
                       "Booking systems and guest data, limit 1m", 2150.0,  # the invoice bills 2,450.00
                       1_000_000.0, 2_500.0,
                       ["Data breach response costs", "Business interruption following a cyber event",
                        "Cyber extortion", "Third-party privacy liability"],
                       ["Infrastructure failure", "Unencrypted portable devices"]),
            ],
        ),
    ]


def _amount(lang: Language, x: float) -> str:
    return f"{lang.currency_before}{lang.money(x)}{lang.currency_after}"


def spec_for(ins: Insurer, p: Policy) -> PolicySpec:
    lang = ins.language
    start, end = ins.period
    lines = [
        ins.name,
        ins.address,
        "",
        f"## {lang.heading} - {p.description.upper()}",
        f"{lang.number}: {p.number}",
        f"{lang.holder}: {ins.holder}",
        f"{lang.address}: {ins.holder_address}",
        f"{lang.broker}: {ins.broker}",
        f"{lang.period}: {lang.day(start)} - {lang.day(end)}",
        f"{lang.insured}: {p.insured}",
        "",
        f"## {lang.cover}",
        *p.cover,
        "",
        f"## {lang.exclusions}",
        *p.exclusions,
        "",
        f"## {lang.sums}",
        f"{lang.sum_insured}: {_amount(lang, p.sum_insured)}" if p.sum_insured is not None else lang.no_sum,
        f"{lang.deductible}: {_amount(lang, p.deductible)}",
        f"{lang.premium}: {_amount(lang, p.premium)}",
        "",
        f"{lang.terms}: {ins.terms}.",
    ]
    if p.clauses:
        lines += ["", f"## {lang.clauses}", *p.clauses]
    return PolicySpec(
        folder=ins.folder,
        filename=f"policy_{p.number}.pdf",
        title=lang.title.format(number=p.number),
        author=ins.name,
        lines=lines,
        expected={
            "insurer": ins.name, "policyholder": ins.holder, "policy_number": p.number,
            "line_of_business": p.line_of_business, "period_start": start.isoformat(),
            "period_end": end.isoformat(), "currency": ins.currency, "sum_insured": p.sum_insured,
            "deductible": p.deductible, "premium": p.premium, "complete": True,
        },
        cover={"coverage_lines": list(p.cover), "exclusions": list(p.exclusions), "issues": list(p.issues)},
    )


def policy_specs() -> list[PolicySpec]:
    return [spec_for(ins, p) for ins in insurers() for p in ins.policies]


def pdf_bytes(title: str, lines: list[str], author: str = "") -> bytes:
    """One page: '## ...' lines as bold headings, the rest as plain text."""
    doc = pymupdf.open()
    page = doc.new_page()
    y = 64
    for line in lines:
        if line.startswith("## "):
            y += 6
            page.insert_text((60, y), line[3:], fontsize=11, fontname="helvetica-bold")
            y += 18
        elif line:
            page.insert_text((60, y), line, fontsize=10)
            y += 15
        else:
            y += 8
    doc.set_metadata({"title": title, "author": author, "creator": "Policy administration",
                      "producer": "Policy administration"})
    data = doc.tobytes(garbage=4, deflate=True)
    doc.close()
    return data


def write_policy_pdf(path: Path, title: str, lines: list[str], author: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pdf_bytes(title, lines, author))
    return path


def make_policies(data_dir: Path, specs: list[PolicySpec] | None = None, json_only: bool = False) -> list[Path]:
    """The sample policies plus their answer files. ``json_only``: write only the answer
    files (keeps existing PDFs, and so their cache keys)."""
    written = []
    for s in specs or policy_specs():
        pdf = data_dir / s.folder / s.filename
        if not json_only:
            written.append(write_policy_pdf(pdf, s.title, s.lines, author=s.author))
        written.append(write_expected(pdf, s.expected))
    return written


def make_bulk(data_dir: Path, n: int, company: str = "bulk_co") -> list[Path]:
    """n distinct policies (distinct bytes, so distinct cache keys), with answer files."""
    paths = []
    for i in range(n):
        premium = 1000.0 + i * 10
        lines = [
            "Bulk Insurance Ltd",
            f"## POLICY SCHEDULE {i:04d}",
            f"Policy number: B-{i:04d}",
            f"Policyholder: {company.replace('_', ' ').title()} Ltd",
            f"Period of insurance: 2027-{1 + i % 12:02d}-01 to 2028-{1 + i % 12:02d}-01",
            "Limit of indemnity: EUR 1,000,000.00",
            "Excess: EUR 1,000.00",
            f"Annual premium: EUR {premium:,.2f}",
        ]
        pdf = write_policy_pdf(data_dir / company / f"policy_{i:04d}.pdf", f"Policy schedule {i:04d}", lines)
        write_expected(pdf, {
            "insurer": "Bulk Insurance Ltd", "policyholder": f"{company.replace('_', ' ').title()} Ltd",
            "policy_number": f"B-{i:04d}", "line_of_business": "liability",
            "period_start": f"2027-{1 + i % 12:02d}-01", "period_end": f"2028-{1 + i % 12:02d}-01",
            "currency": "EUR", "sum_insured": 1000000.0, "deductible": 1000.0, "premium": premium, "complete": True,
        })
        paths.append(pdf)
    return paths
