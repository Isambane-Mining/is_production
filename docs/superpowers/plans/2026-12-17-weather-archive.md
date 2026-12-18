# Saved Weather Planning implementation plan

Goal: Use permanent LAB weather records for planning, preserving record identities, permissions, configuration and schedules.

Design: Extend the existing archive adapter and pure archive calculations. LAB report requests never collect weather or fall back to simulated data. Keep non-LAB behavior unchanged. List titles and derived snapshot display fields do not change archive keys. Incomplete five-year comparisons remain null; MTD ends yesterday.

- [x] Add regression tests for sparse history, zero versus missing, complete same-period seasonality, stale and incomplete snapshots and site boundaries.
- [x] Extend weather_archive_data.py with nullable rainfall normalization, inclusive history coverage, strict five-year seasonal comparisons and snapshot inspection.
- [x] Route LAB report history, seasonality and forecast exclusively through saved site/coordinate-scoped records; retain Production and Location checks.
- [x] Improve the two DocType lists and snapshot form. Add idempotent LAB-only display backfill, targeted reload only, with record identity checks.
- [x] Update report UI for gaps, coverage, stale snapshots and seasonal availability; retain hourly views and colors.
- [x] Run Weather Python and DOM-stub tests, targeted schema reload and real record comparisons for Roodepoort and another site. Check jobs without invoking collection.
- [x] Document actual checks, bounded quota-aware backfill proposal and remaining browser verification. No commit, push, merge, bulk history import, broad migration or restart.

Remaining verification limits: authenticated LAB browser, a real ordinary Production user, running HTTP worker module refresh, and a subsequent unattended collection. These are not claimed complete.
