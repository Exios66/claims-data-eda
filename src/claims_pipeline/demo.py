"""Generate a small made-up corpus with the CMS file layout.

It exists so the whole pipeline can run in seconds, in CI or on a laptop,
without the 356 MB download. It plants the quirks the real files have: ten
diagnosis slots, multi-segment claims, denied lines, negative payments,
diagnosis codes in procedure slots, and deaths.
"""

from __future__ import annotations

import csv
import json
import random
import zipfile
from datetime import date, timedelta
from pathlib import Path

from claims_pipeline.acquire import sha256_file
from claims_pipeline.config import CONTRACTS, Workspace, expected_columns, reference

DIAGNOSES = ["4019", "25000", "2724", "41401", "4280", "42731", "5990", "53081", "2449", "496", "V5869", "2859"]
PROCEDURES = ["9904", "8154", "3893", "0066", "3995", "4516", "3722", "9671"]
HCPCS = ["99213", "99214", "36415", "85025", "80053", "93010", "71020", "97110", "A4657", "J2501"]


def _ymd(day: date | None) -> str:
    return day.strftime("%Y%m%d") if day else ""


def _fill(row: dict, prefix: str, values: list[str]) -> None:
    for i, value in enumerate(values, 1):
        row[f"{prefix}{i}"] = value


def generate(root: Path, *, beneficiaries: int = 300, seed: int = 7) -> Workspace:
    """Write archives, CSVs and a matching contract under root; return its workspace."""
    rng = random.Random(seed)
    states = [r["code"] for r in reference("state")]
    people, rows = [], {k: [] for k in ("inpatient", "outpatient", "carrier_a", "carrier_b", "prescription")}
    yearly = {2008: [], 2009: [], 2010: []}
    npis = [f"{rng.randrange(10**9, 10**10)}" for _ in range(60)]
    start = date(2008, 1, 1)

    for _ in range(beneficiaries):
        bene = f"{rng.randrange(16**16):016X}"
        birth = date(rng.randint(1915, 1960), rng.randint(1, 12), 1)
        death = date(rng.randint(2008, 2010), rng.randint(1, 12), 1) if rng.random() < 0.06 else None
        people.append((bene, death))
        fixed = {
            "DESYNPUF_ID": bene, "BENE_BIRTH_DT": _ymd(birth), "BENE_SEX_IDENT_CD": rng.choice("12"),
            "BENE_RACE_CD": rng.choices("1235", (83, 11, 4, 2))[0], "BENE_ESRD_IND": rng.choices("0Y", (93, 7))[0],
            "SP_STATE_CODE": rng.choice(states), "BENE_COUNTY_CD": f"{rng.randrange(0, 990, 10):03d}",
        }
        for year, out in yearly.items():
            if death and death.year < year:
                continue
            row = dict.fromkeys(expected_columns("raw_beneficiary"), "")
            row.update(fixed, BENE_DEATH_DT=_ymd(death) if death and death.year == year else "")
            for column in row:
                if column.endswith("_MONS") or column == "PLAN_CVRG_MOS_NUM":
                    row[column] = "12"
                elif column.startswith("SP_") and column != "SP_STATE_CODE":
                    row[column] = "1" if rng.random() < 0.25 else "2"
                elif column.startswith(("MEDREIMB", "BENRES", "PPPYMT")):
                    row[column] = f"{rng.randrange(0, 5000, 10)}.00"
            out.append(row)

    def service_day(death: date | None) -> date:
        last = min(date(2010, 12, 20), death or date.max)
        return start + timedelta(days=rng.randrange(max((last - start).days, 1)))

    for bene, death in people:
        for _ in range(rng.choices((0, 1, 2), (70, 25, 5))[0]):
            day, stay = service_day(death), rng.randint(1, 9)
            claim = f"19{rng.randrange(10**12, 10**13)}"
            for segment in (("1", "2") if rng.random() < 0.1 else ("1",)):
                row = dict.fromkeys(expected_columns("raw_inpatient"), "")
                row.update(
                    DESYNPUF_ID=bene, CLM_ID=claim, SEGMENT=segment,
                    CLM_FROM_DT=_ymd(day), CLM_THRU_DT=_ymd(day + timedelta(days=stay)),
                    CLM_ADMSN_DT=_ymd(day), NCH_BENE_DSCHRG_DT=_ymd(day + timedelta(days=stay)),
                    PRVDR_NUM=f"{rng.randrange(1000, 9999)}GD", AT_PHYSN_NPI=rng.choice(npis),
                    CLM_PMT_AMT=f"{rng.choice((0, 3000, 7000, 11000, 57000))}.00",
                    NCH_PRMRY_PYR_CLM_PD_AMT="0.00", NCH_BENE_IP_DDCTBL_AMT="1100.00",
                    NCH_BENE_PTA_COINSRNC_LBLTY_AM="0.00", NCH_BENE_BLOOD_DDCTBL_LBLTY_AM="0.00",
                    CLM_UTLZTN_DAY_CNT=str(stay), CLM_DRG_CD=f"{rng.randrange(100, 990)}",
                    ADMTNG_ICD9_DGNS_CD=rng.choice(DIAGNOSES),
                )
                _fill(row, "ICD9_DGNS_CD_", rng.sample(DIAGNOSES, rng.choice((3, 6, 10))))
                # The real generator leaks diagnosis codes into procedure slots.
                _fill(row, "ICD9_PRCDR_CD_", rng.sample([*PROCEDURES, "25000", "41401"], rng.randint(0, 3)))
                rows["inpatient"].append(row)
        for _ in range(rng.randint(0, 6)):
            day = service_day(death)
            row = dict.fromkeys(expected_columns("raw_outpatient"), "")
            row.update(
                DESYNPUF_ID=bene, CLM_ID=f"54{rng.randrange(10**12, 10**13)}", SEGMENT="1",
                CLM_FROM_DT=_ymd(day), CLM_THRU_DT=_ymd(day), PRVDR_NUM=f"{rng.randrange(1000, 9999)}RA",
                CLM_PMT_AMT=f"{rng.choice((0, 20, 50, 80, 200, 800, 3300))}.00", NCH_PRMRY_PYR_CLM_PD_AMT="0.00",
                AT_PHYSN_NPI=rng.choice(npis), NCH_BENE_BLOOD_DDCTBL_LBLTY_AM="0.00",
                NCH_BENE_PTB_DDCTBL_AMT="0.00", NCH_BENE_PTB_COINSRNC_AMT="10.00",
            )
            _fill(row, "ICD9_DGNS_CD_", rng.sample(DIAGNOSES, rng.randint(1, 4)))
            _fill(row, "HCPCS_CD_", [rng.choice(HCPCS) for _ in range(rng.choice((1, 3, 12)))])
            rows["outpatient"].append(row)
        for _ in range(rng.randint(0, 12)):
            day = service_day(death)
            row = dict.fromkeys(expected_columns("raw_carrier"), "")
            row.update(DESYNPUF_ID=bene, CLM_ID=f"88{rng.randrange(10**12, 10**13)}",
                       CLM_FROM_DT=_ymd(day), CLM_THRU_DT=_ymd(day))
            _fill(row, "ICD9_DGNS_CD_", rng.sample(DIAGNOSES, rng.randint(1, 3)))
            all_denied = rng.random() < 0.05
            for i in range(1, 14):
                for prefix in ("LINE_NCH_PMT_AMT_", "LINE_BENE_PTB_DDCTBL_AMT_", "LINE_BENE_PRMRY_PYR_PD_AMT_",
                               "LINE_COINSRNC_AMT_", "LINE_ALOWD_CHRG_AMT_"):
                    row[f"{prefix}{i}"] = "0.00"
            for i in range(1, rng.choice((1, 1, 2, 3, 13)) + 1):
                code = rng.choice("CN") if all_denied else rng.choices("ACOMS", (85, 6, 5, 2, 2))[0]
                paid = 0 if code in "CN" else rng.choice((10, 40, 60, 100, 340))
                row.update({
                    f"HCPCS_CD_{i}": rng.choice(HCPCS), f"PRF_PHYSN_NPI_{i}": rng.choice(npis),
                    f"TAX_NUM_{i}": f"{rng.randrange(10**8, 10**9)}", f"LINE_PRCSG_IND_CD_{i}": code,
                    f"LINE_NCH_PMT_AMT_{i}": f"{paid}.00", f"LINE_ALOWD_CHRG_AMT_{i}": f"{paid * 5 // 4}.00",
                    f"LINE_COINSRNC_AMT_{i}": f"{paid // 4}.00", f"LINE_ICD9_DGNS_CD_{i}": rng.choice(DIAGNOSES),
                })
            rows[rng.choice(("carrier_a", "carrier_b"))].append(row)
        for _ in range(rng.randint(0, 14)):
            cost = rng.choice((0, 10, 20, 90, 170, 570))
            rows["prescription"].append({
                "DESYNPUF_ID": bene, "PDE_ID": f"23{rng.randrange(10**12, 10**13)}",
                "SRVC_DT": _ymd(service_day(death)), "PROD_SRVC_ID": f"{rng.randrange(10**11):011d}",
                "QTY_DSPNSD_NUM": f"{rng.choice((30, 60, 90))}.000", "DAYS_SUPLY_NUM": rng.choice(("30", "90")),
                "PTNT_PAY_AMT": f"{cost // 4}.00", "TOT_RX_CST_AMT": f"{cost}.00",
            })

    # One reversal, so the "known issue" path runs without breaking its ceiling.
    rows["inpatient"][0]["CLM_PMT_AMT"] = "-500.00"

    contract = json.loads((CONTRACTS / "sources.json").read_text(encoding="utf-8"))
    contract["generated"] = True
    contract["dataset"] = f"Generated demo corpus (seed {seed}); not CMS data"
    raw = root / "data" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    for source in contract["sources"]:
        records = yearly[int(source["id"][-4:])] if source["id"].startswith("bene") else rows[source["id"]]
        source["archive"] = source["archive"].replace("DE1_0_", "DEMO_")
        source["member"] = source["member"].replace("DE1_0_", "DEMO_")
        with (raw / source["member"]).open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, expected_columns(source["table"]), quoting=csv.QUOTE_MINIMAL)
            writer.writeheader()
            writer.writerows(records)
        archive = raw / source["archive"]
        # A fixed timestamp keeps the archive, and so its checksum, reproducible.
        entry = zipfile.ZipInfo(source["member"], (2008, 1, 1, 0, 0, 0))
        entry.compress_type = zipfile.ZIP_DEFLATED
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr(entry, (raw / source["member"]).read_bytes())
        source.update(rows=len(records), archive_bytes=archive.stat().st_size,
                      archive_sha256=sha256_file(archive), urls=[])
    contract_path = root / "contract.json"
    contract_path.write_text(json.dumps(contract, indent=2) + "\n", encoding="utf-8")
    return Workspace(data=root / "data", reports=root / "reports", contract_path=contract_path)
