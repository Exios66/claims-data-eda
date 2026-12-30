# The evaluation dataset

`claims-pipeline dataset` turns 400 real rows of the warehouse into plain-text benefit statements with known answers.
The [Digital Mailroom](https://github.com/LLM-Mailroom-Services/Digital-Mailroom) capstone uses documents like these to
measure how accurately language models extract fields from insurance claims.

## Rules it follows

- **Every answer is in the document.** Each scored value appears word for word in the text. Rendering fails if one is
  missing, so a model is never marked wrong for something it could not have read.
- **Every group is represented.** A stratum is claim type, service year, adjudication status and cost band. All 71
  strata that exist in the source get at least one document, and high-cost claims get at least 15% of each type.
- **Same input, same bytes.** Sampling ranks claims by a salted hash of their key, so file order and thread count
  cannot change the result. `reports/dataset.json` records the checksum of each split.
- **Every document is traceable.** `source_file` and `source_line` in each row's metadata point to the source line.

## Row format

One JSON object per line in `data/dataset/train.jsonl` and `test.jsonl`, split by a hash of the record ID (about 9 to 1).

| Field | Content |
| --- | --- |
| `filename` | `<record_id>.txt` |
| `doc_text` | The benefit statement |
| `prompt` | Empty; the evaluation harness supplies its own |
| `expected`, `expected_subclass` | `insurance_claim`, and `inpatient`, `outpatient`, `carrier` or `pde` |
| `metadata` | Record ID, year, codes, provider IDs, source file and line, and `ground_truth` |

`ground_truth` holds thirteen fields of the capstone's `InsuranceClaimExtraction` schema.

## Published versions

The dataset is
[on Hugging Face](https://huggingface.co/datasets/Lucius-Morningstar/cms-desynpuf-insurance-claims). Version 2.0 is the
output of this pipeline, byte for byte. Version 1.0 was built by the original scripts and stays available under its
tag. Pin `revision="v2.0"` or `revision="v1.0"` when loading it, because the default follows the latest version.

Rebuilding the 400 claims of version 1.0 with this pipeline showed the following:

| In version 1.0 | Rows affected | Now |
| --- | ---: | --- |
| Every claim was labelled `approved` | 4 | 3 are `partial` and 1 is `denied`, with reasons |
| A $0.00 payment was recorded as a missing amount | 10 | Recorded as `0.0` |
| The tenth diagnosis code came second | 12 | Codes follow the source order |
| Outpatient service codes were out of order | 10 | Codes follow the source order |
| Provider IDs were sorted by number | 41 | Listed in source order, performing provider first |

239 of the 400 documents are byte-for-byte the same. Physician claims now also show how each line was decided.

Version 2.0 contains different claims from version 1.0, so scores on the two are not directly comparable. After a change
that alters the splits, publish a new version and tag; do not replace the files under an existing one.

## Limits

- Inpatient, outpatient and drug files have no decision field, so those documents always say `approved`.
- `adjuster` is always empty, and every claim is health insurance.
- The text is clean and regular. It does not test scanned, handwritten or badly laid out documents.
