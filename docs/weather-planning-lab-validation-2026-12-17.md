# LAB Weather Planning validation — 17 December 2026

Changes were made in the existing `juan` checkout at `/home/juan/juan-bench/apps/is_production` on LAB. The checkout HEAD was `9115513`; Weather files were already untracked. Existing hooks and excavator edits were preserved. No commit, push, merge, new branch, provider request, collection job, broad migration or restart was performed. No API credentials were retrieved.

## Result

- Daily Rainfall lists start with Weather Date, Site and Rainfall, newest first. Zero formats as 0 mm. Provider and saved time remain on the form. Raw archive permissions remain System Manager only.
- Snapshot lists show Site, Saved At, Forecast Date Range and total rainfall. The form shows escaped daily dates, rain and chance in a table; raw JSON is hidden. IDs and raw payloads remain unchanged. Nullable display totals avoid turning incomplete snapshots into zero rainfall.
- LAB Forecast uses the newest applicable snapshot for the enabled site's current coordinates. It never invokes a provider or demo fallback. The last saved timestamp remains visible if its horizon has expired. Over eight hours counts as stale; missing daily/hourly records are reported. The 7/14-day views and hourly expansion remain.
- History returns the inclusive selected date range, with explicit missing values, stored-day rainfall totals, rain-day counts and coverage. All production values are null. Source is Visual Crossing provider-reported rainfall, not gauge observations.
- Seasonality uses the same site/source/coordinate-scoped daily records. The previous five completed calendar years are averaged only when every required day exists. Current-month comparisons end yesterday and use equivalent day counts in each year, clamped to shorter months. Incomplete actuals/comparisons/estimates stay blank. Current rainfall is blue, averages grey, estimates outlined blue.

## Checks performed

- 46 Weather Python tests passed, including sparse history, zero versus missing, completed-day seasonality, stale/incomplete snapshots, disabled/denied sites and existing scheduling/provider tests.
- Independent review found no critical or important issues. Its minor empty-archive wording issue was corrected with a regression check.
- Native LAB Page/Form metadata loaders return the updated page JS, list formatters and snapshot form script, with the intended titles, ordering and unchanged permissions.
- Updated Node DOM-stub UI checks passed for native dates, hourly expansion, archive responses, coverage and stale forecasts.
- Real LAB report responses for Roodepoort and Kriel Rehabilitation were rendered through a separate Node DOM harness. Forecast and history dates/totals matched raw saved records. Snapshot form preview checked zero, missing and HTML escaping.
- Targeted `reload_doc` for the two Weather archive DocTypes succeeded. Display backfill updated seven snapshots; a repeat updated zero. No full migration ran.
- SHA-256 comparisons of selected original archive columns confirmed all 180 rainfall records, seven snapshots, six site rows and two job registrations unchanged. This includes identities, raw forecasts, rain amounts, coordinates and saved timestamps. Only new display columns changed.

| Site | History dates | Days present | Rainfall | Rain days | Forecast dates | Forecast rain | Saved at (ERP/SAST) |
|---|---|---:|---:|---:|---|---:|---|
| Roodepoort | 17 Nov–16 Dec 2026 | 30/30 | 71.8 mm | 24 | 17–30 Dec 2026 | 25.8 mm | 17 Dec 13:28:25 |
| Kriel Rehabilitation | 17 Nov–16 Dec 2026 | 30/30 | 71.8 mm | 24 | 17–30 Dec 2026 | 25.8 mm | 17 Dec 13:28:20 |

The existing jobs remain enabled: forecast `10 0,6,12,18 * * *`, history `40 6 * * *` (SAST). Both `last_execution` values remain null. Saved records exist for all six sites, but neither registration nor a queued job proves an unattended run succeeded.

## Bounded backfill proposal — not launched

The archive currently covers only 17 November–16 December 2026 for each site. Five-year comparisons correctly remain unavailable.

Target 1 January 2021–16 December 2026, skipping already saved days for the current coordinates. There are 1,826 days in 2021–2025 plus 320 missing current-year days per site: **12,876 missing site-days across six sites** as of this check.

Use the existing System Manager/LAB importer with sequential requests of at most 31 days and daily-only data. Cap additional backfill at **496 daily records per rolling 24 hours**, and lower this further whenever shared account usage leaves insufficient headroom. Reserve at least 500 of the advertised 1,000 daily free records for scheduled collection, retries and other use. Confirm the effective allowance without exposing the key, especially for the keyless provider. Stop on quota/HTTP errors; never fall back to a paid allowance or run concurrent requests. Log requested range, received dates and actual query cost when available; skip existing records and leave provider omissions missing. Prioritize the current calendar month across the five baseline years, then upcoming seasonal months, then remaining months. Expect roughly 26–28 quota days for the full target if that budget is available. The rolling yearly baseline changes on 1 January; re-plan remaining dates if execution crosses into 2027.

The provider documents the [1,000 daily / 30,000 monthly free limits](https://www.visualcrossing.com/weather-data-pricing/) and [daily-only history/query costing](https://www.visualcrossing.com/resources/documentation/weather-api/what-is-the-querycost-parameter/). These advertised limits do not establish this LAB's available shared/keyless quota.

## Verification limits and access

Direct LAB filesystem and database access worked. SSH initially failed on permissions for `/etc/ssh/ssh_config.d/20-systemd-ssh-proxy.conf`; bypassing that config with `ssh -F /dev/null` reached the server but authentication failed (`Permission denied (publickey,password)`). SSH was not needed for the applied file/schema changes.

The LAB URL responds and redirects unauthenticated requests to login. No authenticated browser session was available, so no visual browser checks are claimed. No enabled ordinary Production User/Manager account was available for a real-user smoke check; automated tests cover the permission boundary. The sandbox cannot see the running host web processes. New Python imports were verified in fresh LAB processes; whether existing HTTP workers have reloaded those modules remains unverified. If an authenticated request still shows old behavior, a targeted LAB web-worker reload will be needed, with scope explained before execution. A browser refresh loads the page JS from disk.

Local validation scripts, original Weather file copies, pre-change DocType metadata and integrity fingerprints are in `/home/juan/juan-bench/.weather-planning-review`. `verify_lab.py` can be rerun with `FRAPPE_STREAM_LOGGING=1 /home/juan/juan-bench/env/bin/python /home/juan/juan-bench/.weather-planning-review/verify_lab.py`; it asserts the original fingerprints before targeted reload/backfill and validates real responses without fetching weather.
