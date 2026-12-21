// Bell Data Health page renders with its own classes and no inline styles.
// Run from the repo root: node --test tests/bell_data_health/test_page.cjs
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../../is_production/production/page/bell_data_health/bell_data_health.js'), 'utf8');

function load() {
  const context = {
    frappe: {
      pages: { 'bell-data-health': {} },
      datetime: { str_to_user: (d) => d, prettyDate: () => '2 hours ago' },
    },
    getComputedStyle: () => ({ getPropertyValue: () => '' }),
    document: { documentElement: {} },
  };
  context.window = context;
  vm.runInNewContext(source, context);
  return context.bellDataHealth;
}

const measure = (extra = {}) => ({ compared: 4, within: 3, agree_pct: 75, paper_total: 40, iot_total: 42, diff_pct: -4.8, unit: 'machine-shift', ...extra });
const report = {
  empty: false, location: 'Test Site', setup: { bell_installed: true, enabled: true, schedule_enabled: true, site_schedule_rows: 2, fuel_enabled: true, unmapped_machines: [] },
  summary: { iot_score: 95, iot_coverage_pct: 100, iot_validity_pct: 98, iot_fresh_machines: 1, machines: 1, paper_score: 70, paper_completeness_pct: 80, paper_validity_pct: 60, shift_units: 4, agreement_score: 40, shift_level_ok: true },
  measures: { hours: measure(), loads: measure(), diesel: measure({ unit: 'machine-period', days: 2 }), availability: measure() },
  machines: [{
    asset: 'A-1', machine: 'T01', model: 'B40E',
    iot: { score: 95, readings: 4, expected_readings: 4, validity_pct: 98, last_reading: '2026-01-02 06:00:00', fresh: true },
    paper: { score: 70, completeness_pct: 80, validity_pct: 60 },
    hours: { paper: 40, iot: 42, diff_pct: -4.8, meter_drift: 2 }, loads: { compared: 4, paper: 100, iot: 130, diff_pct: -23 },
    diesel: { paper: 900, iot: 880, diff_pct: 2 }, availability: { compared: 4, mismatches: 1 },
  }],
  daily: [], issue_counts: { critical: 1, serious: 1, warning: 1 },
  issues: [
    { severity: 'critical', asset: 'A-1', machine: 'T01', date: '2026-01-01', shift: 'Night', measure: 'Paper completeness', message: 'Missing <sheet>' },
    { severity: 'serious', asset: 'A-1', machine: 'T01', measure: 'Loads', message: 'Paper 20 vs Bell 26' },
    { severity: 'warning', asset: 'A-1', machine: 'T01', measure: 'Meter drift', message: '+2 h' },
  ],
  config: { hours_tol_pct: 10, loads_tol_pct: 10, diesel_tol_pct: 15, meter_drift_tol: 1 },
};

test('renders status as classes, with no inline styles', () => {
  const html = load().render(report, { asset: null, severity: null, limit: 100 });
  assert.doesNotMatch(html, /style\s*=/);
  for (const cls of ['bdh-tile bdh-s-good', 'bdh-tile bdh-s-critical', 'bdh-tile bdh-s-serious', 'bdh-badge bdh-s-good',
    'bdh-swatch-paper', 'bdh-swatch-iot', '<li class="bdh-s-critical">', 'bdh-sev-icon bdh-s-warning']) {
    assert.ok(html.includes(cls), `missing ${cls}`);
  }
});

test('escapes issue text and filters by machine and severity', () => {
  const page = load();
  const all = page.issueList(report.issues, {});
  assert.ok(all.includes('Missing &lt;sheet&gt;'));
  const serious = page.issueList(report.issues, { severity: 'serious' });
  assert.ok(serious.includes('Paper 20 vs Bell 26') && !serious.includes('Meter drift'));
  assert.ok(page.issueList(report.issues, { asset: 'other' }).includes('No issues'));
});

test('empty site shows only the setup banner', () => {
  const html = load().render({ empty: true, location: 'X', setup: { bell_installed: true, enabled: false, unmapped_machines: ['BELL-9'] } }, {});
  assert.ok(html.includes('switched off') && html.includes('BELL-9'));
  assert.ok(!html.includes('bdh-tile'));
});

test('no banner note for the last Bell pull status', () => {
  const setup = { ...report.setup, last_sync_status: 'Partial', last_sync_message: '[{"attempt_type":"backup"}]' };
  const html = load().render({ ...report, setup }, { asset: null, severity: null, limit: 100 });
  assert.ok(!html.includes('Last Bell pull') && !html.includes('attempt_type'));
  assert.ok(!html.includes('bdh-banner'));
});
