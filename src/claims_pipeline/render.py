"""Render a claim as a plain-text benefit statement with matching ground truth.

A pure function of its input: the same claim always gives the same bytes. Every
scalar ground-truth value appears word for word in the document, so an
extraction model can be scored without fuzzy matching. `render` enforces that.

Names are pseudonyms derived from the synthetic beneficiary ID. The corpus
contains no real people.
"""

from __future__ import annotations

import hashlib

INSURER = "CMS Medicare"
SOURCE_DATASET = "cms-de-synpuf-2008-2010-sample1"
RULE = "=" * 74

CONDITIONS = {
    "cc_alzheimers": "Alzheimer's/dementia", "cc_heart_failure": "congestive heart failure",
    "cc_kidney_disease": "chronic kidney disease", "cc_cancer": "cancer", "cc_copd": "COPD",
    "cc_depression": "depression", "cc_diabetes": "diabetes", "cc_ischemic_heart": "ischemic heart disease",
    "cc_osteoporosis": "osteoporosis", "cc_arthritis": "arthritis", "cc_stroke": "stroke/TIA",
}
OUTCOMES = {
    "approved": "APPROVED - this claim has been adjudicated and paid.",
    "partial": "PARTIAL - some service lines were not covered and were not paid.",
    "denied": "DENIED - no service line on this claim was covered or paid.",
}

_GIVEN = """JAMES MARY ROBERT PATRICIA JOHN JENNIFER MICHAEL LINDA DAVID ELIZABETH WILLIAM BARBARA RICHARD SUSAN
JOSEPH JESSICA THOMAS SARAH CHARLES KAREN CHRISTOPHER NANCY DANIEL LISA MATTHEW BETTY ANTHONY MARGARET MARK SANDRA
DONALD ASHLEY STEVEN KIMBERLY PAUL EMILY ANDREW DONNA JOSHUA MICHELLE""".split()
_FAMILY = """SMITH JOHNSON WILLIAMS BROWN JONES GARCIA MILLER DAVIS RODRIGUEZ MARTINEZ HERNANDEZ LOPEZ GONZALEZ WILSON
ANDERSON THOMAS TAYLOR MOORE JACKSON MARTIN LEE PEREZ THOMPSON WHITE HARRIS SANCHEZ CLARK RAMIREZ LEWIS ROBINSON
WALKER YOUNG ALLEN KING WRIGHT SCOTT TORRES NGUYEN HILL FLORES""".split()


def pseudonym(bene_id: str) -> str:
    digest = hashlib.sha256(bene_id.encode()).digest()
    return f"{_FAMILY[digest[0] % len(_FAMILY)]}, {_GIVEN[digest[1] % len(_GIVEN)]}"


def money(value: float | None) -> str:
    return "N/A" if value is None else f"${value:,.2f}"


def _or_na(value: object) -> object:
    return "N/A" if value is None else value


def _codes(values: list[str] | None, empty: str) -> str:
    return ", ".join(values or []) or empty


def _head(title: str, reference: str, claim: dict, insurer: str = INSURER) -> list[str]:
    flagged = [label for key, label in CONDITIONS.items() if claim.get(key)]
    lines = [
        RULE, title, reference, RULE, "",
        f"Insurer:                  {insurer}",
        "Line of business:         health",
        "",
        "BENEFICIARY / INSURED",
        f"  Insured party:            {pseudonym(claim['bene_id'])}",
        f"  Policy number:            {claim['bene_id']}",
        f"  Age:                      {_or_na(claim.get('age'))}",
        f"  Sex:                      {_or_na(claim.get('sex'))}",
        f"  State/County (SSA):       {_or_na(claim.get('state_code'))} / {_or_na(claim.get('county_code'))}",
    ]
    if flagged:
        lines.append(f"  Flagged chronic cond.:    {', '.join(flagged)}")
    return [*lines, "", ""]


def _outcome(text: str, value: str, payment: float | None = None) -> list[str]:
    if value == "approved" and payment is not None and payment <= 0:
        text = "APPROVED - this claim has been adjudicated; no Medicare payment was due."
    return ["", f"COVERAGE DETERMINATION: {text}", f"  Stated outcome (verbatim): {value}", ""]


def _inpatient(c: dict) -> list[str]:
    return [
        *_head("MEDICARE SUMMARY NOTICE -- INPATIENT STAY (Part A)", f"Notice ID: {c['claim_id']}", c),
        "STAY DETAILS",
        f"  Claim period start:       {_or_na(c.get('from_date'))}",
        f"  Claim period end:         {_or_na(c.get('thru_date'))}",
        f"  Admission date:           {_or_na(c.get('admission_date'))}",
        f"  Discharge date:           {_or_na(c.get('discharge_date'))}",
        f"  Covered days:             {_or_na(c.get('covered_days'))}",
        f"  Facility provider number: {_or_na(c.get('provider_number'))}",
        f"  Attending/treating NPIs:  {_codes(c.get('provider_npis'), 'not reported')}",
        f"  MS-DRG:                   {_or_na(c.get('drg_code'))}",
        "", "DIAGNOSES (ICD-9-CM)",
        f"  Principal & secondary:    {_codes(c.get('diagnosis_codes'), 'not reported')}",
        "", "PROCEDURES (ICD-9-CM)",
        f"  Performed:                {_codes(c.get('procedure_codes'), 'none reported')}",
        "", "ADJUDICATION SUMMARY",
        f"  Claim total paid by Medicare: {money(c.get('payment_amt'))}",
        f"  Beneficiary deductible:       {money(c.get('deductible_amt'))}",
        f"  Beneficiary coinsurance:      {money(c.get('coinsurance_amt'))}",
        f"  Blood deductible:             {money(c.get('blood_deductible_amt'))}",
        f"  Primary payer paid:           {money(c.get('primary_payer_amt'))}",
        *_outcome(OUTCOMES["approved"], "approved", c.get("payment_amt")),
    ]


def _outpatient(c: dict) -> list[str]:
    return [
        *_head("MEDICARE SUMMARY NOTICE -- OUTPATIENT SERVICES (Part B)", f"Notice ID: {c['claim_id']}", c),
        "SERVICE DETAILS",
        f"  Service start date:       {_or_na(c.get('from_date'))}",
        f"  Service end date:         {_or_na(c.get('thru_date'))}",
        f"  Facility provider number: {_or_na(c.get('provider_number'))}",
        f"  Treating NPIs:            {_codes(c.get('provider_npis'), 'not reported')}",
        "", "BILLING CODES",
        f"  Diagnoses (ICD-9):        {_codes(c.get('diagnosis_codes'), 'not reported')}",
        f"  Procedures (ICD-9):       {_codes(c.get('procedure_codes'), 'none reported')}",
        f"  Services (HCPCS):         {_codes(c.get('hcpcs_codes'), 'none reported')}",
        "", "ADJUDICATION SUMMARY",
        f"  Claim total paid by Medicare: {money(c.get('payment_amt'))}",
        f"  Part B deductible:            {money(c.get('deductible_amt'))}",
        f"  Part B coinsurance:           {money(c.get('coinsurance_amt'))}",
        f"  Primary payer paid:           {money(c.get('primary_payer_amt'))}",
        *_outcome(OUTCOMES["approved"], "approved", c.get("payment_amt")),
    ]


def _carrier(c: dict) -> list[str]:
    lines = c.get("lines") or []
    rows = [
        f"  {i:>2}. HCPCS {line.get('hcpcs_code') or '----'}   "
        f"allowed {money(line.get('allowed_amt'))}   paid {money(line.get('payment_amt'))}   "
        f"(coins {money(line.get('coinsurance_amt'))}, ded {money(line.get('deductible_amt'))})   "
        f"[{line.get('adjudication_label') or 'status not reported'}]"
        for i, line in enumerate(lines, 1)
    ]
    status = c["adjudication_status"]
    return [
        *_head("MEDICARE SUMMARY NOTICE -- PHYSICIAN/SUPPLIER CLAIM (Part B)", f"Notice ID: {c['claim_id']}", c),
        "SERVICE DETAILS",
        f"  Service start date:       {_or_na(c.get('from_date'))}",
        f"  Service end date:         {_or_na(c.get('thru_date'))}",
        f"  Performing physician NPI: {(c.get('provider_npis') or ['not reported'])[0]}",
        "", "DIAGNOSES (ICD-9-CM)",
        f"  Reported:                 {_codes(c.get('diagnosis_codes'), 'not reported')}",
        "", f"ITEMIZED SERVICE LINES ({len(lines)})",
        *(rows or ["  (no itemized lines reported)"]),
        "", "ADJUDICATION SUMMARY",
        f"  Claim total paid by Medicare: {money(c.get('payment_amt'))}",
        *_outcome(OUTCOMES[status], status, c.get("payment_amt")),
    ]


def _pde(c: dict) -> list[str]:
    return [
        *_head("MEDICARE PRESCRIPTION DRUG BENEFIT -- PHARMACY STATEMENT (Part D)",
               f"Fill Reference: {c['claim_id']}", c, insurer=f"{INSURER} Part D"),
        "PRESCRIPTION DETAILS",
        f"  Date of service:          {_or_na(c.get('from_date'))}",
        f"  Drug product (NDC):       {_or_na(c.get('ndc'))}",
        f"  Quantity dispensed:       {_or_na(c.get('quantity'))}",
        f"  Days supply:              {_or_na(c.get('days_supply'))}",
        "", "COST SHARE",
        f"  Total drug cost:          {money(c.get('payment_amt'))}",
        f"  Patient pay amount:       {money(c.get('patient_pay_amt'))}",
        *_outcome("APPROVED - this fill was covered under the plan.", "approved"),
    ]


RENDERERS = {"inpatient": _inpatient, "outpatient": _outpatient, "carrier": _carrier, "pde": _pde}


def _description(c: dict) -> str:
    start, end = c.get("from_date"), c.get("thru_date")
    diagnoses = _codes((c.get("diagnosis_codes") or [])[:5], "unspecified")
    match c["claim_type"]:
        case "pde":
            return (f"Pharmacy fill of prescription drug product NDC {c.get('ndc')} ({c.get('quantity')} units, "
                    f"{c.get('days_supply')}-day supply) on {start}.")
        case "inpatient":
            days = "?" if c.get("covered_days") is None else c["covered_days"]
            return (f"Inpatient hospital stay from {start} to {end} ({days} covered days), "
                    f"MS-DRG {c.get('drg_code')}. Principal diagnoses (ICD-9): {diagnoses}.")
        case "outpatient":
            return (f"Outpatient facility services on {start}; diagnoses (ICD-9): {diagnoses}; "
                    f"services (HCPCS): {_codes((c.get('hcpcs_codes') or [])[:6], 'none')}.")
    return (f"Physician/supplier professional services {start} to {end}; diagnoses (ICD-9): {diagnoses}; "
            f"{len(c.get('lines') or [])} billed service lines.")


def ground_truth(c: dict) -> dict:
    """Fields of the Digital Mailroom `InsuranceClaimExtraction` schema."""
    kind, status = c["claim_type"], c.get("adjudication_status")
    supporting = [f"facility provider {c['provider_number']}"] if c.get("provider_number") else []
    supporting += [f"provider NPI {npi}" for npi in (c.get("provider_npis") or [])[:2]]
    if kind == "pde":
        supporting.append(f"NDC {c.get('ndc')}")
    elif c.get("hcpcs_codes"):
        supporting.append(f"HCPCS detail ({len(c['hcpcs_codes'])} codes)")
    reasons = [line["adjudication_label"] for line in c.get("lines") or []
               if line["adjudication_category"] == "denied" and line["payment_amt"] == 0]
    return {
        "claim_number": c["claim_id"],
        "policy_number": c["bene_id"],
        "insurer": INSURER,
        "insured_party": pseudonym(c["bene_id"]),
        "claim_type": "health",
        "date_of_loss": c.get("from_date"),
        "date_filed": c.get("thru_date") or c.get("from_date"),
        "claimed_amount": c.get("payment_amt"),
        "adjuster": None,
        "damages_description": _description(c),
        "coverage_determination": status if status in OUTCOMES else "approved",
        "denial_reasons": list(dict.fromkeys(reasons)),
        "supporting_documents": supporting,
    }


def missing_values(document: str, truth: dict) -> list[str]:
    """Ground-truth fields whose value is not in the document word for word."""
    expected = {k: truth[k] for k in ("claim_number", "policy_number", "insurer", "insured_party", "claim_type",
                                      "date_of_loss", "date_filed", "coverage_determination") if truth[k]}
    if truth["claimed_amount"] is not None:
        expected["claimed_amount"] = money(truth["claimed_amount"])
    missing = [field for field, value in expected.items() if value not in document]
    return missing + [f"denial_reasons: {r}" for r in truth["denial_reasons"] if r not in document]


def render(claim: dict) -> tuple[str, dict]:
    """Return (document, ground_truth); raise if the word-for-word contract breaks."""
    document = "\n".join(RENDERERS[claim["claim_type"]](claim))
    truth = ground_truth(claim)
    if missing := missing_values(document, truth):
        raise ValueError(f"{claim['claim_key']}: ground truth not in document: {', '.join(missing)}")
    return document, truth


def dataset_row(claim: dict) -> dict:
    """The JSONL row shape the Digital Mailroom evaluation tools read."""
    document, truth = render(claim)
    metadata = {
        "record_id": claim["claim_key"],
        "claim_subtype": claim["claim_type"],
        "year": claim["service_year"],
        "provider_npis": claim.get("provider_npis"),
        "prvdr_num": claim.get("provider_number"),
        "diagnosis_codes": claim.get("diagnosis_codes"),
        "hcpcs_codes": claim.get("hcpcs_codes"),
        "procedure_codes": claim.get("procedure_codes"),
        "source_dataset": SOURCE_DATASET,
        "source_file": claim["source_file"],
        "source_line": claim["source_line"],
    }
    if claim["claim_type"] == "pde":
        metadata |= {"ndc": claim["ndc"], "days_supply": claim["days_supply"], "qty_dispensed": claim["quantity"]}
    return {
        "filename": f"{claim['claim_key']}.txt",
        "doc_text": document,
        "prompt": "",
        "expected": "insurance_claim",
        "expected_subclass": claim["claim_type"],
        "metadata": {**metadata, "ground_truth": truth},
    }
