// Run with node --test. Exercise the Page controller without booting all of Desk.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function load() {
    const context = vm.createContext({
        frappe: {pages: {'hod-presentation': {}}, datetime: {get_today: () => '2026-10-22'}},
        __: text => text, clearTimeout, setTimeout, console
    });
    vm.runInContext(fs.readFileSync(path.join(__dirname, 'hod_presentation.js'), 'utf8'), context);
    return context;
}

function controller() {
    const state = {disabled: true, status: ''};
    return {
        sequence: 0, view: {data: []},
        get_filter_values: () => ({end_date: '2026-03-31', site: ['Uitgevallen']}),
        $download: {prop: (_, value) => {state.disabled = value;}},
        $content: {empty() {}, find: () => ({length: 1})},
        $status: {text: value => {state.status = value;}}, state
    };
}

test('stale responses cannot overwrite the latest filters or enable download', async () => {
    const context = load();
    const pending = [];
    context.frappe.call = () => new Promise(resolve => pending.push(resolve));
    context.renderHodPresentationLayout = async () => {};
    const refresh = vm.runInContext('value => HodPresentationPage.prototype.refresh.call(value)', context);
    const app = controller();
    const first = refresh(app);
    const second = refresh(app);
    pending[1]({message: {result: [{site: 'new'}]}});
    await second;
    pending[0]({message: {result: [{site: 'stale'}]}});
    await first;
    assert.equal(app.view.data[0].site, 'new');
    assert.equal(app.state.disabled, false);
});

test('download stays disabled until all site dashboards have rendered', async () => {
    const context = load();
    context.frappe.call = async () => ({message: {result: [{site: 'Uitgevallen'}]}});
    let finish;
    context.renderHodPresentationLayout = () => new Promise(resolve => {finish = resolve;});
    const refresh = vm.runInContext('value => HodPresentationPage.prototype.refresh.call(value)', context);
    const app = controller();
    const work = refresh(app);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(app.state.disabled, true);
    finish();
    await work;
    assert.equal(app.state.disabled, false);
});

test('denied data leaves no old dashboard or downloadable presentation', async () => {
    const context = load();
    context.frappe.call = async () => {throw new Error('Permission denied');};
    const refresh = vm.runInContext('value => HodPresentationPage.prototype.refresh.call(value)', context);
    const app = controller();
    await refresh(app);
    assert.equal(app.state.disabled, true);
    assert.equal(app.view.data.length, 0);
    assert.match(app.state.status, /access permissions/);
});

test('old Query Report forwards filters to the dedicated Page', () => {
    let route;
    const context = vm.createContext({
        frappe: {query_reports: {}, route_options: {machine_scope: 'Include Swing/Spare'},
            set_route: value => {route = value;}},
        window: {location: {search: '?site=%5B%22Uitgevallen%22%5D&end_date=2026-03-31'}},
        URLSearchParams
    });
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../../report/hod_presentation/hod_presentation.js'), 'utf8'), context);
    context.frappe.query_reports['HOD Presentation'].onload();
    assert.equal(route, 'hod-presentation');
    assert.equal(context.frappe.route_options.site, '["Uitgevallen"]');
    assert.equal(context.frappe.route_options.end_date, '2026-03-31');
    assert.equal(context.frappe.route_options.machine_scope, 'Include Swing/Spare');
});


test('threshold bands, legends and unavailable values agree', () => {
    const context = load();
    for (const [metric,cases] of Object.entries({
        avail:[[74.99,'red'],[75,'amber'],[84.99,'amber'],[85,'green']],
        util:[[69.99,'red'],[70,'amber'],[84.99,'amber'],[85,'green']]
    })) {
        const band = vm.runInContext('hodBand', context);
        cases.forEach(([value,expected])=>assert.equal(band(metric,value),expected));
        assert.equal(band(metric,null),'neutral');
    }
    assert.equal(vm.runInContext('hodPercent(null)',context),'—');
    assert.match(vm.runInContext("hodMetricLegend('avail')",context),/75–&lt;85%/);
    assert.match(vm.runInContext("hodMetricLegend('util')",context),/70–&lt;85%/);
});

test('ranking tables escape recorded text and retain spare colours', () => {
    const context = load();
    context.rows = [{machine:'EX<1>',category:'ADT',is_spare:true,avail:85,explanation:'<script>bad</script>'}];
    const html = vm.runInContext("hodRankTable(rows,null,'avail',true)",context);
    assert.match(html,/hod-spare/);
    assert.match(html,/EX&lt;1&gt;/);
    assert.match(html,/hod-cell-green/);
    assert.ok(!html.includes('<script>'));
    assert.match(html,/&lt;script&gt;/);
});


test('gauges carry their threshold colours and font sizes into SVG image capture', () => {
    const context = load();
    const html = vm.runInContext("hodGauge('ADT','avail',{including:{avail:74},excluding:{avail:80}})",context);
    assert.match(html,/stroke="#f1a900"/);
    assert.match(html,/fill="#a16a00" font-family="Arial" font-size="27" font-weight="800"/);
    assert.match(html,/stroke-dasharray="80 100"/);
    // Higher Production/Swing value is capped at 100% for display.
    const capped = vm.runInContext(
        "hodGauge('ADT','avail',{excluding:{avail:105},swing:{avail:92}})",
        context
    );
    assert.match(capped, /data-value="100"/);
    assert.match(capped, /stroke-dasharray="100 100"/);
    assert.match(capped, /100,0%/);
    const missing = vm.runInContext("hodGauge('Dozer','util',{})",context);
    assert.match(missing,/stroke="#a0a8b2"/);
    assert.match(missing,/—/);
});

async function captureDashboardExport(rows, presentationType = '') {
    const context = load();
    const groups = presentationType === 'Production'
        ? context.hodGroupRowsByComplex(rows)
        : rows.map(row => [row]);
    const labels = groups.map(group => group.map(row => row.site).join(' / '));
    const boards = labels.map(site=>({dataset:{site},cloneNode:()=>({
        kind:`dashboard-${site}`,
        style:{setProperty(){}},
        classList:{add(){}},
        querySelector: selector => (
            selector === '.hod-brand' || selector === '.hod-brand img'
                ? {style:{},src:''}
                : null
        ),
        querySelectorAll:()=>[]
    })}));
    let removed = 0, exported, error, requestedSites;
    context.document = {
        fonts: {ready: Promise.resolve()},
        body: {appendChild() {}},
        createElement: () => ({
            style: {setProperty() {}},
            classList: {add() {}},
            appendChild() {},
            remove() {removed++;},
            querySelector: () => null,
            querySelectorAll: () => [],
            scrollHeight: 1125,
            offsetHeight: 1125,
            offsetWidth: 2000
        })
    };

    // The export routine now performs layout alignment on its clone.
    // These mocks isolate capture behaviour without changing production.
    context.$ = () => ({find: () => ({length: 0})});
    context.alignHodMainPanels = () => {};
    context.fillHodGaugeSpace = () => {};
    context.alignHodDowntimeSections = () => {};
    context.alignHodDowntimePanelHeights = () => {};
    context.fillHodDowntimeGraphSpace = () => {};
    context.frappe.dom = {freeze(){},unfreeze(){}};
    context.frappe.require = async()=>{};
    context.frappe.msgprint = value=>{error=value;};
    context.frappe.call = async options=>{
        requestedSites = options.args.site;
        exported=JSON.parse(options.args.captured_slides);
        return {message:{content:'pptx',filename:'sites.pptx'}};
    };
    context.captureHodSection = async element=>element.kind;
    context.downloadHodBase64File = ()=>{};
    context.view = {
        data: rows,
        page: {main: {find: () => ({toArray: () => boards})}},
        get_filter_value: name => name === 'presentation_type' ? presentationType : ''
    };
    await vm.runInContext('downloadHodPresentation(view)',context);
    assert.equal(error,undefined);
    return {exported, removed, requestedSites};
}

test('export includes only the unchanged dashboard for each selected site', async () => {
    const {exported, removed} = await captureDashboardExport([
        {site: 'Uitgevallen'}, {site: 'Klipfontein'}
    ]);
    assert.equal(exported.length,2);
    assert.deepEqual(exported.map(s=>s.title),[
        'Uitgevallen · Production Performance','Klipfontein · Production Performance'
    ]);
    assert.deepEqual(exported.map(s=>s.heading_style),['dashboard','dashboard']);
    assert.deepEqual(exported.map(s=>s.image_data),['dashboard-Uitgevallen','dashboard-Klipfontein']);
    assert.equal(removed,2);
});

test('Export includes only the selected presentation type', async () => {
    const sites = ['Uitgevallen', 'Klipfontein'];

    for (const presentationType of [
        'Production',
        'Engineering',
        'Production and Engineering',
        'Safety',
        'All',
        'Mining Prospect'
    ]) {
        const includeSafety = ['Safety', 'All'].includes(presentationType);
        const context = load();

        const makeClone = kind => ({
            kind,
            style: {setProperty() {}},
            classList: {add() {}},
            querySelector: selector => (
                selector === '.hod-brand' ||
                selector === '.hod-brand img'
                    ? {style: {}, src: ''}
                    : null
            ),
            querySelectorAll: () => [],
            scrollHeight: 1125,
            offsetHeight: 1125,
            offsetWidth: 2000,
            scrollWidth: 2000,
            clientWidth: 2000,
            clientHeight: 1125
        });

        const boards = sites.map(site => ({
            dataset: {site},
            cloneNode: () => makeClone(`dashboard-${site}`)
        }));

        const safetyBoard = {
            cloneNode: () => makeClone('safety')
        };

        let exported;
        let error;
        let removed = 0;

        context.document = {
            fonts: {ready: Promise.resolve()},
            body: {appendChild() {}},
            createElement: () => ({
                style: {setProperty() {}},
                classList: {add() {}},
                appendChild() {},
                remove() {removed++;},
                querySelector: () => null,
                querySelectorAll: () => [],
                scrollHeight: 1125,
                offsetHeight: 1125,
                offsetWidth: 2000
            })
        };

        context.$ = () => ({
            find: () => ({length: 0})
        });

        context.alignHodMainPanels = () => {};
        context.fillHodGaugeSpace = () => {};
        context.alignHodDowntimeSections = () => {};
        context.alignHodDowntimePanelHeights = () => {};
        context.fillHodDowntimeGraphSpace = () => {};

        context.frappe.dom = {
            freeze() {},
            unfreeze() {}
        };

        context.frappe.require = async () => {};
        context.frappe.msgprint = value => {error = value;};

        context.frappe.call = async options => {
            exported = JSON.parse(options.args.captured_slides);
            return {
                message: {
                    content: 'pptx',
                    filename: 'hod-test.pptx'
                }
            };
        };

        context.captureHodSection = async element => element.kind;
        context.downloadHodBase64File = () => {};

        context.view = {
            data: sites.map(site => ({site})),
            page: {
                main: {
                    find: selector => {
                        if (selector === '.hod-performance-dashboard') {
                            return {toArray: () => boards};
                        }

                        if (selector === '.hod-safety-first-slide') {
                            return {
                                get: () => includeSafety ? safetyBoard : null
                            };
                        }

                        throw new Error(
                            `Unexpected dashboard selector: ${selector}`
                        );
                    }
                }
            },
            get_filter_value: name => (
                name === 'presentation_type'
                    ? presentationType
                    : name === 'site'
                        ? sites
                        : ''
            )
        };

        await vm.runInContext(
            'downloadHodPresentation(view)',
            context
        );

        assert.equal(error, undefined);

        if (presentationType === 'Mining Prospect') {
            assert.equal(exported, undefined);
            assert.equal(removed, 0);
            continue;
        }

        const performanceTitle =
            presentationType === 'Engineering'
                ? 'Engineering Performance'
                : 'Production Performance';

        const expectedTitles = includeSafety ? ['Isambane SHE Performance'] : [];
        const expectedImages = includeSafety ? ['safety'] : [];
        if (presentationType !== 'Safety') {
            const title = presentationType === 'All' ? 'Production and Engineering Performance' : performanceTitle;
            expectedTitles.push(...sites.map(site => `${site} · ${title}`));
            expectedImages.push(...sites.map(site => `dashboard-${site}`));
        }

        assert.deepEqual(
            exported.map(slide => slide.title),
            expectedTitles
        );

        assert.deepEqual(
            exported.map(slide => slide.image_data),
            expectedImages
        );

        assert.ok(
            exported.every(
                slide => slide.heading_style === 'dashboard'
            )
        );

        assert.equal(
            removed,
            expectedTitles.length
        );
    }
});

test('grouped Production export keeps each complex’s sites and reporting dates together', async () => {
    const {exported, removed, requestedSites} = await captureDashboardExport([
        {site: 'Klipfontein', start_date: '2026-11-05', end_date: '2026-11-26'},
        {site: 'Uitgevallen', start_date: '2026-10-01', end_date: '2026-12-03'},
        {site: 'Gwab', start_date: '2026-11-02', end_date: '2026-11-20'}
    ], 'Production');

    assert.equal(requestedSites, 'Klipfontein / Gwab / Uitgevallen');
    assert.deepEqual(exported.map(({site, start_date, end_date, image_data}) =>
        [site, start_date, end_date, image_data]
    ), [
        ['Klipfontein / Gwab', '2026-11-02', '2026-11-26', 'dashboard-Klipfontein / Gwab'],
        ['Uitgevallen', '2026-10-01', '2026-12-03', 'dashboard-Uitgevallen']
    ]);
    assert.equal(removed, 2);
});

test('All renders Safety first, then combined site dashboards in selection order', async () => {
    const c = load();
    const app = controller();
    const sites = ['Koppie','Gwab'];
    const filters = {presentation_type:'All', site:sites, end_date:'2026-08-23'};
    app.get_filter_values = () => filters;
    app.view.get_filter_value = key => filters[key];
    let html;
    app.view.page = {main:{html: value => {html = value;}}};
    app.$content.find = selector => ({length: selector === '.hod-safety-first-slide' ? 1 : 2});
    for (const key of ['bindHodDetailButtons','alignHodDomainHeadings','alignHodMainPanels',
        'fillHodGaugeSpace','alignHodDowntimeSections','alignHodDowntimePanelHeights','fillHodDowntimeGraphSpace'])
        c[key] = () => {};
    c.hodSafetyPlaceholder = (view,data) => data.title;
    c.hodDashboard = (row,type) => '|' + row.site + ' ' + type;
    c.frappe.call = async ({method,args}) => {
        if (method.endsWith('.get_hod_safety_data')) {
            assert.equal(args.selected_sites_only,1);
            assert.deepEqual(JSON.parse(args.sites),sites);
            return {message:{safe_days_sites:sites,title:'Safety'}};
        }
        return {message:{result:sites.slice().reverse().map(site=>({site,engineering:{}}))}};
    };
    await vm.runInContext('app => HodPresentationPage.prototype.refresh.call(app)', c)(app);
    assert.equal(html,'Safety|Koppie Production and Engineering|Gwab Production and Engineering');
    assert.equal(app.state.disabled,false);
});

test('All refuses incomplete Safety or site data and permission errors', async () => {
    for (const mode of ['denied','partial','missing']) {
        const c = load(), app = controller();
        const site=['Gwab','Koppie'];
        app.get_filter_values=()=>({presentation_type:'All',site,end_date:'2026-08-23'});
        let rendered=false;
        c.renderHodPresentationLayout=async()=>{rendered=true;};
        c.frappe.call=async ({method})=>{
            if(mode==='denied') throw new Error('No Branch permissions assigned.');
            if(method.endsWith('.get_hod_safety_data'))
                return {message:{safe_days_sites:mode==='partial'?['Gwab']:site}};
            return {message:{result:[{site:'Gwab',engineering:{}}]}};
        };
        await vm.runInContext('app => HodPresentationPage.prototype.refresh.call(app)',c)(app);
        assert.equal(rendered,false);
        assert.equal(app.state.disabled,true);
    }
});
