# Changelog

## 1.0.0

Rebuilt as an installable package with one command, `claims-pipeline`.

### Added
- DuckDB warehouse of six tables with Parquet export, replacing the JSONL index.
- Committed source contract: URLs, checksums, row counts and column lists for all eight CMS files.
- 30 data-quality checks that stop the build, with a recorded limit and reason for each known source defect.
- `claims-pipeline trace`, which shows the source line behind any claim.
- Line-level adjudication: allowed, denied and secondary-payer lines, and partial or denied claims.
- A generated corpus, so `make check` runs the whole pipeline without a download.
- MIT license, `make check` as the gate for changes, and `make publish-site` for the report site.

### Fixed
- State labels were wrong for SSA codes 40 and up. Texas appeared as Utah.
- Race labels were missing from the charts.
- Chronic-condition rates divided every year by the 2008 population, and the report wrongly called them flat.
- Codes in slot 10 and later were placed after slot 1.
- The physician shown on a claim was the lowest provider number, not the one on the first line.
- Provider concentration counted claims but was described as counting lines.
- A $0.00 payment on a physician claim was treated as missing.
- The sampler's coverage check looked at four claim types, not at every stratum.
- A verified archive was not extracted again after its CSV was deleted.
- An edited source CSV of the same size was reused. It is now compared with its verified archive.
- A download that was cut off started again from zero. It now resumes.
- Documentation said the source has no denied claims. Physician lines do carry denial codes.
- Documentation said some files survive only in the Internet Archive. All eight are available from CMS.

### Removed
- The original scripts, replaced by the package, and the Hugging Face publisher, which depended on a package that is
  not in this repository.
