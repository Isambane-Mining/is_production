const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = readFileSync(path.join(__dirname,
    '../is_production/production/page/hod_presentation/hod_presentation.js'), 'utf8');
const context = {
    __: value => value,
    frappe: { pages: { 'hod-presentation': {} }, datetime: { get_today: () => '2026-12-21' } },
};
vm.createContext(context);
vm.runInContext(source, context);

test('date override fields are separate and optional', () => {
    assert.match(source, /Override dates for all sites/);
    const names = vm.runInContext('HOD_PRESENTATION_OVERRIDE_FILTERS.map(field => field.fieldname).join(",")', context);
    assert.equal(names, 'override_start_date,override_end_date');
    assert.equal(vm.runInContext('HOD_PRESENTATION_FILTERS[0].default', context), '2026-12-20');
});

test('date override is applied only when both dates are valid', () => {
    const period = context.hodResolvePresentationDates;
    const base = {end_date: '2026-12-20'};
    assert.equal(period(base).end_date, '2026-12-20');
    assert.equal(period({...base, override_start_date: '2026-12-14', override_end_date: '2026-12-17'}).end_date,
        '2026-12-17');
    assert.ok(period({...base, override_start_date: '2026-12-14'}).error);
    assert.ok(period({...base, override_start_date: '2026-12-18', override_end_date: '2026-12-17'}).error);
});
