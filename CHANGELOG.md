# Changelog

This project follows [Semantic Versioning](https://semver.org). Before 1.0, minor releases may break the API.

## 0.1.2 - 2026-12-24

- Package metadata: added links to the repository, issues and changelog. No code changes.

## 0.1.1 - 2026-12-22

### Fixed

- `min_key_match_rate` no longer passes a candidate that repeats record keys: a key that is
  unique in the baseline and duplicated by the candidate now counts as unmatched for the
  threshold. The reported `keyed.key_match_rate` is unchanged.

## 0.1.0 - 2026-12-22

- Initial release: `compare`, `Thresholds` and `ComparisonReport` for field fill rates,
  record counts, parser errors and keyed record differences.
