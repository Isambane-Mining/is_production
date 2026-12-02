(() => {
    const tabs = [
        {
            key: 'scoring',
            label: 'Scoring Matrix',
            mobile: 'Scoring'
        },
        {
            key: 'evaluation',
            label: 'Prospect Evaluation',
            mobile: 'Prospects'
        },
        {
            key: 'checklist',
            label: 'Checklist',
            mobile: 'Checklist'
        },
        {
            key: 'report',
            label: 'Report',
            mobile: 'Report'
        }
    ];

    const escape = value =>
        String(value ?? '').replace(/[&<>"']/g, character => ({
            '&': '&amp;',
            '<': '&lt;',
            '>': '&gt;',
            '"': '&quot;',
            "'": '&#39;'
        })[character]);

    function renderExcelButton(exportType) {

        const roles = frappe.user_roles || [];

        const allowed =
            frappe.session.user === 'Administrator' ||
            [
                'System Manager',
                'Mining Prospect Manager',
                'Project Manager'
            ].some(role => roles.includes(role));

        if (!allowed) {
            return '';
        }

        return `
            <button type="button"
                    class="btn btn-default"
                    data-export-type="${exportType}">
                Export Excel
            </button>
        `;
    }

    function renderScoringMatrix(data) {
        if (!data.configured) {
            return `
                <div class="alert alert-warning">
                    ${escape(data.message)}
                </div>
                <button type="button"
                        class="btn btn-default mpdm-refresh">
                    Refresh
                </button>
            `;
        }

        return `
            <div class="frappe-card p-4">

                <div class="d-flex justify-content-between
                            align-items-center flex-wrap mb-3">

                    <div>
                        <h4 class="mpdm-excel-title">Mining Prospect Project Decision Matrix &ndash; Scoring Guide</h4>
                        <p class="text-muted">
                            Score each criterion from 1 to 5,
                            where 5 is most favourable. Weights should total 100%.
                        </p>
                    </div>

                    <div>
                        <button type="button"
                                class="btn btn-default mpdm-refresh">
                            Refresh
                        </button>

                        ${data.can_edit ? `
                            <button type="button"
                                    class="btn btn-primary
                                           mpdm-edit-settings">
                                Edit Scoring Settings
                            </button>

                        ` : ''}
                    </div>

                </div>

                <div class="table-responsive">

                    <table class="table table-bordered mpdm-scoring-table">

                        <thead>
                            <tr>
                                <th>Criterion</th>
                                <th>Weight (%)</th>
                                <th>5 - Very Favourable</th>
                                <th>4 - Favourable</th>
                                <th>3 - Moderate</th>
                                <th>2 - Poor</th>
                                <th>1 - Very Poor</th>
                                <th>Evaluation Method</th>
                            </tr>
                        </thead>

                        <tbody>
                            ${data.criteria.map(row => `
                                <tr>
                                    <th scope="row">
                                        ${escape(row.criterion)}
                                    </th>
                                    <td>${escape(row.weight)}%</td>
                                    ${[5,4,3,2,1].map(score => `
                                        <td>
                                            ${escape(row['score_' + score])}
                                        </td>
                                    `).join('')}
                                    <td>
                                        ${escape(row.evaluation_method)}
                                    </td>
                                </tr>
                            `).join('')}
                        </tbody>

                        <tfoot>
                            <tr>
                                <th>Total Weight</th>
                                <th>${escape(data.total_weight)}%</th>
                                <td colspan="6"></td>
                            </tr>
                        </tfoot>

                    </table>

                </div>

                <h4 class="mt-4">Calculation Settings</h4>

                <div class="row mb-4">
                    <div class="col-md-4">
                        <p class="text-muted">Coal Density</p>
                        <h4>${escape(data.coal_density)} t/m3</h4>
                    </div>
                    <div class="col-md-4">
                        <p class="text-muted">Geological Weight</p>
                        <h4>${escape(data.geological_weight)}%</h4>
                    </div>
                    <div class="col-md-4">
                        <p class="text-muted">Legal Weight</p>
                        <h4>${escape(data.legal_weight)}%</h4>
                    </div>
                </div>

                <h4>Fatal-Flaw Screening</h4>

                <div class="table-responsive">
                    <table class="table table-bordered mpdm-fatal-guide-table">
                        <thead>
                            <tr>
                                <th>Fatal-Flaw Test</th>
                                <th>Typical Trigger</th>
                                <th>Action</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${data.fatal_flaws.map(row => `
                                <tr>
                                    <th scope="row">
                                        ${escape(row.fatal_flaw_test)}
                                    </th>
                                    <td>
                                        ${escape(row.typical_trigger)}
                                    </td>
                                    <td class="text-danger">
                                        ${escape(row.action)}
                                    </td>
                                </tr>
                            `).join('')}
                        </tbody>
                    </table>
                </div>

            </div>
        `;
    }

    function formatProspectNumber(value, digits = 3) {
        if (value === null || value === undefined || value === '') {
            return '—';
        }

        const number = Number(value);

        if (!Number.isFinite(number)) {
            return '—';
        }

        return number.toLocaleString(undefined, {
            maximumFractionDigits: digits
        });
    }

    function prospectPriorityClass(priority) {
        return ({
            'Priority 1': 'text-success',
            'Priority 2': 'text-success',
            'Priority 3': 'text-warning',
            'Low Priority': 'text-warning',
            'REJECT / HOLD': 'text-danger',
            'INCOMPLETE': 'text-muted'
        })[priority] || '';
    }

    function renderProspectEvaluation(data) {
        if (!data.configured) {
            return `
                <div class="alert alert-warning">
                    ${escape(data.message)}
                </div>
                <button type="button"
                        class="btn btn-default mpdm-prospect-refresh">
                    Refresh
                </button>
            `;
        }

        const seamNumbers = [1, 2, 3, 4, 5, 6];

        const evaluationHeat = prospectReportHeatScale(
            data.rows || [], 'weighted_score'
        );

        const groups = [
            ['Project & Risk', 3, 'project'],
            ['Coal Seams - up to 6', 18, 'seams'],
            ['Geological Scores', 6, 'geology'],
            ['Coal Quality', 4, 'quality'],
            ['Economics & Access', 4, 'economics'],
            ['Fatal-Flaw Check', 2, 'fatal'],
            ['Decision Output', 4, 'decision']
        ];

        const headings = [
            'Prospect / Area',
            'Infrastructure Risk Score',
            'Environmental Risk Score',

            ...seamNumbers.flatMap(number => [
                `Seam ${number} Name`,
                `Seam ${number} Present?`,
                `Seam ${number} Thickness (m)`
            ]),

            'Mineable Seam Count',
            'Total Mineable Thickness (m)',
            'Coal Seam Present Score',
            'Coal Seam Thickness Score',
            'Depth to Coal (m)',
            'Depth Score',
            'Raw CV (MJ/kg)',
            'Ash (%)',
            'Estimated Yield (%)',
            'Coal Quality Score',
            'Strip Ratio (bcm/t)',
            'Strip Ratio Score',
            'Access to Reserve Score',
            'Market Score',
            'Fatal Flaw?',
            'Fatal Flaw Description',
            'Weighted Geological Score (%)',
            'Priority',
            'Rank',
            'Comments'
        ];

        return `
            <div class="frappe-card p-4">

                <div class="d-flex justify-content-between
                            align-items-center flex-wrap mb-3">

                    <div>
                        <h4 class="mpdm-excel-title">Mining Prospect Evaluation</h4>
                        <p class="text-muted">
                            ${escape(data.total_records)}
                            prospect record(s)
                        </p>
                    </div>

                    <div>
                        <button type="button"
                                class="btn btn-default
                                       mpdm-prospect-refresh">
                            Refresh
                        </button>

                        ${data.can_create ? `
                            <button type="button"
                                    class="btn btn-primary
                                           mpdm-add-prospect">
                                + Add Prospect
                            </button>
                        ` : ''}
                    </div>

                </div>

                <div class="form-group mb-3">
                    <label for="mpdm-prospect-search">
                        Search Prospect / Area
                    </label>
                    <input type="search"
                           id="mpdm-prospect-search"
                           class="form-control"
                           placeholder="Search prospects...">
                </div>

                <p class="text-muted">
                    Scroll horizontally to view all evaluation columns.
                    Rankings apply to accessible, eligible prospects.
                </p>

                <div class="table-responsive">

                    <table class="table table-bordered mpdm-evaluation-table">

                        <thead>
                            <tr class="mpdm-evaluation-groups">
                                ${groups.map(group => `
                                    <th scope="colgroup"
                                        colspan="${group[1]}"
                                        class="mpdm-group-${group[2]}">
                                        ${escape(group[0])}
                                    </th>
                                `).join('')}
                            </tr>
                            <tr>
                                ${headings.map(label => `
                                    <th scope="col">
                                        ${escape(label)}
                                    </th>
                                `).join('')}
                            </tr>
                        </thead>

                        <tbody>

                            ${data.rows.map(row => {

                                const seams = new Map(
                                    (row.coal_seams || []).map(
                                        seam => [
                                            String(seam.seam_number),
                                            seam
                                        ]
                                    )
                                );

                                const scores = row.scores || {};

                                const value = input =>
                                    escape(
                                        input === null ||
                                        input === undefined ||
                                        input === ''
                                            ? '—'
                                            : input
                                    );

                                const number = input =>
                                    escape(
                                        formatProspectNumber(input)
                                    );

                                return `
                                    <tr class="mpdm-prospect-row"
                                        data-prospect-name="${
                                            escape(row.prospect_name)
                                        }">

                                        <th scope="row">
                                            <button type="button"
                                                    class="btn btn-link p-0
                                                           mpdm-open-prospect"
                                                    data-record="${
                                                        escape(row.name)
                                                    }">
                                                ${
                                                    escape(row.prospect_name)
                                                }
                                            </button>

                                        </th>

                                        <td>${
                                            value(row.infrastructure_risk)
                                        }</td>

                                        <td>${
                                            value(row.environmental_risk)
                                        }</td>

                                        ${seamNumbers.map(index => {

                                            const seam = seams.get(
                                                String(index)
                                            ) || {};

                                            return `
                                                <td>${
                                                    value(seam.seam_name)
                                                }</td>
                                                <td>${
                                                    value(seam.present)
                                                }</td>
                                                <td>${
                                                    number(seam.thickness)
                                                }</td>
                                            `;
                                        }).join('')}

                                        <td>${
                                            number(row.mineable_seam_count)
                                        }</td>

                                        <td>${
                                            number(row.total_mineable_thickness)
                                        }</td>

                                        <td>${
                                            value(scores.coal_seam_present)
                                        }</td>

                                        <td>${
                                            value(scores.coal_seam_thickness)
                                        }</td>

                                        <td>${number(row.depth_to_coal)}</td>

                                        <td>${value(scores.depth_to_coal)}</td>

                                        <td>${number(row.raw_cv)}</td>

                                        <td>${number(row.ash)}</td>

                                        <td>${number(row.estimated_yield)}</td>

                                        <td>${value(row.coal_quality)}</td>

                                        <td>${number(row.strip_ratio)}
                                            ${row.strip_ratio_method === 'Manual'
                                                ? ' (Manual)' : ''}
                                        </td>

                                        <td>${value(scores.strip_ratio)}</td>

                                        <td>${value(row.access_to_reserve)}</td>

                                        <td>${value(row.market)}</td>

                                        <td class="${
                                            row.fatal_flaw === 'Yes'
                                                ? 'text-danger' : ''
                                        }">
                                            ${value(row.fatal_flaw)}
                                        </td>

                                        <td>${
                                            value(row.fatal_flaw_description)
                                        }</td>

                                        <td class="${evaluationHeat(row.weighted_score)}">${
                                            number(row.weighted_score)
                                        }${
                                            row.weighted_score != null
                                                ? '%' : ''
                                        }</td>

                                        <td class="${
                                            prospectPriorityClass(row.priority)
                                        }">
                                            ${value(row.priority)}
                                        </td>

                                        <td>${value(row.rank)}</td>

                                        <td>${value(row.comments)}</td>

                                    </tr>
                                `;

                            }).join('')}

                            ${!data.rows.length ? `
                                <tr>
                                    <td colspan="${headings.length}"
                                        class="text-muted text-center">
                                        No prospect records found.
                                    </td>
                                </tr>
                            ` : ''}

                        </tbody>

                    </table>

                </div>

                <p class="text-muted mpdm-no-search-results" hidden>
                    No prospects match your search.
                </p>

            </div>
        `;
    }

    function renderChecklist(data) {

        const requirements = data.requirements || [];
        const rows = data.rows || [];

        const created = rows.filter(
            row => row.checklist_exists
        ).length;

        const pending = rows.length - created;

        const headings = [
            'Project Name',
            'Action',

            ...requirements.flatMap(item => [
                item.label,
                `${item.label} Comments`,
                `${item.label} Score`
            ]),

            'Confirmed Requirements',
            'Total Score',
            'Legal Confidence (%)'
        ];

        const value = input => escape(
            input === null ||
            input === undefined ||
            input === ''
                ? '—'
                : input
        );

        return `
            <div class="frappe-card p-4">

                <div class="d-flex justify-content-between
                            align-items-center flex-wrap mb-3">

                    <div>
                        <h4>Legal & Regulatory Checklist</h4>

                        <p class="text-muted">
                            Checked = 5 | Unchecked = 1
                        </p>
                    </div>

                    <button type="button"
                            class="btn btn-default
                                   mpdm-checklist-refresh">
                        Refresh
                    </button>

                </div>

                <div class="row mb-4">

                    <div class="col-md-4">
                        <div class="border rounded p-3">
                            <div class="text-muted">
                                Total Prospects
                            </div>
                            <h3>${rows.length}</h3>
                        </div>
                    </div>

                    <div class="col-md-4">
                        <div class="border rounded p-3">
                            <div class="text-muted">
                                Checklists Created
                            </div>
                            <h3 class="text-success">
                                ${created}
                            </h3>
                        </div>
                    </div>

                    <div class="col-md-4">
                        <div class="border rounded p-3">
                            <div class="text-muted">
                                Pending Creation
                            </div>
                            <h3 class="text-warning">
                                ${pending}
                            </h3>
                        </div>
                    </div>

                </div>

                <div class="form-group mb-3">
                    <label for="mpdm-checklist-search">
                        Search Prospect / Area
                    </label>

                    <input type="search"
                           id="mpdm-checklist-search"
                           class="form-control"
                           placeholder="Search prospects...">
                </div>

                <p class="text-muted">
                    Scroll horizontally to view all
                    requirements, comments and scores.
                </p>

                <div class="table-responsive">

                    <table class="table table-bordered mpdm-checklist-table">

                        <thead>
                            <tr>
                                ${headings.map((label, index) => `
                                    <th scope="col"
                                        class="${
                                            index >= 2
                                            && index < 2 + requirements.length * 3
                                            && (index - 2) % 3 === 0
                                                ? 'mpdm-checkbox-heading'
                                                : ''
                                        }">
                                        ${escape(label)}
                                    </th>
                                `).join('')}
                            </tr>
                        </thead>

                        <tbody>

                            ${rows.map(row => {

                                const items = new Map(
                                    (row.requirements || []).map(
                                        item => [
                                            item.code,
                                            item
                                        ]
                                    )
                                );

                                let action = '—';

                                if (row.checklist_exists) {

                                    action = `
                                        <button type="button"
                                                class="btn btn-default
                                                       btn-sm
                                                       mpdm-open-checklist"
                                                data-record="${
                                                    escape(
                                                        row.checklist_id
                                                    )
                                                }">
                                            ${row.can_edit
                                                ? 'Edit Checklist'
                                                : 'View Checklist'}
                                        </button>

                                    `;

                                } else if (row.can_create) {

                                    action = `
                                        <button type="button"
                                                class="btn btn-primary
                                                       btn-sm
                                                       mpdm-create-checklist"
                                                data-prospect="${
                                                    escape(
                                                        row.prospect_id
                                                    )
                                                }">
                                            Create Checklist
                                        </button>
                                    `;
                                }

                                return `
                                    <tr class="mpdm-checklist-row"
                                        data-prospect-name="${
                                            escape(row.prospect_name)
                                        }">

                                        <th scope="row">
                                            ${escape(row.prospect_name)}
                                        </th>

                                        <td>${action}</td>

                                        ${requirements.map(req => {

                                            const item =
                                                items.get(req.code) || {};

                                            const checked =
                                                item.checked === true
                                                || item.checked === 1
                                                || item.checked === '1';

                                            const unchecked =
                                                item.checked === false
                                                || item.checked === 0
                                                || item.checked === '0';

                                            const assessed =
                                                checked || unchecked;

                                            const statusClass =
                                                !assessed
                                                    ? 'mpdm-checkbox-missing'
                                                    : checked
                                                        ? 'mpdm-checkbox-checked'
                                                        : 'mpdm-checkbox-unchecked';

                                            return `
                                                <td class="${statusClass}">
                                                    ${assessed ? `
                                                        <input
                                                            type="checkbox"
                                                            class="mpdm-check-indicator"
                                                            aria-label="${
                                                                escape(req.label)
                                                            }"
                                                            ${checked ? 'checked' : ''}
                                                            disabled>
                                                    ` : '&mdash;'}
                                                </td>

                                                <td>
                                                    ${value(item.comments)}
                                                </td>

                                                <td>
                                                    ${value(item.score)}
                                                </td>
                                            `;

                                        }).join('')}

                                        <td>
                                            ${row.checklist_exists
                                                ? `${
                                                    value(row.confirmed_count)
                                                } / ${requirements.length}`
                                                : '—'}
                                        </td>

                                        <td>
                                            ${row.checklist_exists
                                                ? `${
                                                    value(row.total_score)
                                                } / ${
                                                    value(row.maximum_score)
                                                }`
                                                : '—'}
                                        </td>

                                        <td>
                                            ${row.legal_confidence == null
                                                ? 'Not Assessed'
                                                : escape(
                                                    formatProspectNumber(
                                                        row.legal_confidence,
                                                        2
                                                    )
                                                ) + '%'}
                                        </td>

                                    </tr>
                                `;

                            }).join('')}

                            ${rows.length === 0 ? `
                                <tr>
                                    <td colspan="${headings.length}"
                                        class="text-center text-muted">
                                        No prospect records found.
                                    </td>
                                </tr>
                            ` : ''}

                        </tbody>

                    </table>

                </div>

                <p class="text-muted
                          mpdm-checklist-no-results" hidden>
                    No prospects match your search.
                </p>

                <p class="text-muted">
                    Legal confidence is a project assessment
                    score, not confirmation of statutory
                    compliance.
                </p>

            </div>
        `;
    }

    function prospectReportHeatScale(rows, field, reverse = false) {

        const numericValue = value => {

            if (
                value == null
                || value === ''
                || typeof value === 'boolean'
                || (
                    typeof value === 'string'
                    && !value.trim()
                )
            ) {
                return null;
            }

            const number = Number(value);

            return Number.isFinite(number)
                ? number
                : null;
        };

        const values = rows
            .map(row => numericValue(row[field]))
            .filter(value => value !== null)
            .sort((a, b) => a - b);

        const count = values.length;

        const minimum = values[0];
        const maximum = values[count - 1];

        const midpoint = count % 2
            ? values[Math.floor(count / 2)]
            : (
                values[count / 2 - 1]
                + values[count / 2]
            ) / 2;

        return value => {

            const number = numericValue(value);

            if (number === null || !count) {
                return 'mpdm-heat-empty';
            }

            let position = 0.5;

            if (minimum !== maximum) {

                if (number === minimum) {
                    position = 0;
                } else if (number === maximum) {
                    position = 1;
                } else if (number < midpoint) {
                    position = 0.5
                        * (number - minimum)
                        / (midpoint - minimum);
                } else if (number > midpoint) {
                    position = 0.5
                        + 0.5 * (number - midpoint)
                        / (maximum - midpoint);
                }
            }

            if (reverse) {
                position = 1 - position;
            }

            const level = Math.round(
                Math.max(0, Math.min(1, position)) * 100
            );

            return `mpdm-heat-${level}`;
        };
    }


    function renderProspectReport(data) {

        if (!data.configured) {

            return `
                <div class="alert alert-warning">
                    ${escape(data.message)}
                </div>

                <button type="button"
                        class="btn btn-default
                               mpdm-report-refresh">
                    Refresh
                </button>
            `;
        }

        const rows = data.rows || [];

        const scoreHeat = prospectReportHeatScale(
            rows, 'weighted_score'
        );

        const rankHeat = prospectReportHeatScale(
            rows, 'rank', true
        );

        const percentage = value =>
            value == null || value === ''
                ? 'Not Assessed'
                : escape(
                    formatProspectNumber(value, 2)
                ) + '%';

        const summary = [
            [
                'Total Prospects',
                data.total_records,
                ''
            ],
            [
                'Eligible Prospects',
                data.eligible_count,
                'text-success'
            ],
            [
                'Rejected / Hold',
                data.rejected_count,
                'text-danger'
            ],
            [
                'Incomplete Assessments',
                data.incomplete_count,
                'text-warning'
            ]
        ];

        return `
            <div class="frappe-card p-4">

                <div class="d-flex justify-content-between
                            align-items-center flex-wrap mb-3">

                    <div>
                        <h4>
                            Mining Prospect Decision Report
                        </h4>

                        <p class="text-muted">
                            Geological Weight:
                            ${percentage(data.geological_weight)}
                            |
                            Legal Weight:
                            ${percentage(data.legal_weight)}
                        </p>
                    </div>

                    <button type="button"
                            class="btn btn-default
                                   mpdm-report-refresh">
                        Refresh
                    </button>

                </div>

                <div class="row mb-4">

                    ${summary.map(item => `
                        <div class="col-md-3 mb-2">

                            <div class="border rounded p-3">

                                <div class="text-muted">
                                    ${escape(item[0])}
                                </div>

                                <h3 class="${item[2]}">
                                    ${escape(item[1] ?? 0)}
                                </h3>

                            </div>

                        </div>
                    `).join('')}

                </div>

                <div class="form-group mb-3">

                    <label for="mpdm-report-search">
                        Search Prospect / Area
                    </label>

                    <input type="search"
                           id="mpdm-report-search"
                           class="form-control"
                           placeholder="Search prospects...">

                </div>

                <div class="table-responsive">

                    <table class="table table-bordered mpdm-report-table">

                        <thead>

                            <tr>
                                <th scope="col">
                                    Prospect / Area
                                </th>

                                <th scope="col">
                                    Geological Confidence (%)
                                </th>

                                <th scope="col">
                                    Legal Confidence (%)
                                </th>

                                <th scope="col">
                                    Weighted Score (%)
                                </th>

                                <th scope="col">
                                    Priority
                                </th>

                                <th scope="col">
                                    Strip Ratio (bcm/t)
                                </th>

                                <th scope="col">
                                    Rank
                                </th>

                                <th scope="col">
                                    Fatal Flaw?
                                </th>

                                <th scope="col">
                                    Fatal Flaw Description / Comments
                                </th>
                            </tr>

                        </thead>

                        <tbody>

                            ${rows.map(row => {


                                return `
                                    <tr class="mpdm-report-row"
                                        data-prospect-name="${
                                            escape(row.prospect_name)
                                        }">

                                        <th scope="row">

                                            <button type="button"
                                                    class="btn btn-link
                                                           p-0
                                                           mpdm-report-open"
                                                    data-record="${
                                                        escape(
                                                            row.prospect_id
                                                        )
                                                    }">

                                                ${
                                                    escape(
                                                        row.prospect_name
                                                    )
                                                }

                                            </button>

                                        </th>

                                        <td>
                                            ${
                                                percentage(
                                                    row.geological_confidence
                                                )
                                            }
                                        </td>

                                        <td>
                                            ${
                                                percentage(
                                                    row.legal_confidence
                                                )
                                            }
                                        </td>

                                        <td class="${scoreHeat(row.weighted_score)}">
                                            ${percentage(row.weighted_score)}
                                        </td>

                                        <td>
                                            ${escape(row.priority)}
                                        </td>

                                        <td>
                                            ${
                                                escape(
                                                    formatProspectNumber(
                                                        row.strip_ratio,
                                                        3
                                                    )
                                                )
                                            }
                                        </td>

                                        <td class="${rankHeat(row.rank)}">
                                            ${escape(row.rank ?? '—')}
                                        </td>

                                        <td>

                                            ${
                                                escape(
                                                    row.fatal_flaw
                                                    || 'Not Assessed'
                                                )
                                            }

                                        </td>

                                        <td>

                                            ${
                                                row.fatal_flaw_description
                                                    ? `<div>${
                                                        escape(
                                                            row.fatal_flaw_description
                                                        )
                                                    }</div>`
                                                    : ''
                                            }

                                            ${
                                                row.comments
                                                    ? `<div>${
                                                        escape(row.comments)
                                                    }</div>`
                                                    : ''
                                            }

                                            ${
                                                !row.fatal_flaw_description
                                                && !row.comments
                                                    ? '—'
                                                    : ''
                                            }

                                        </td>

                                    </tr>
                                `;

                            }).join('')}

                            ${rows.length === 0 ? `
                                <tr>

                                    <td colspan="9"
                                        class="text-center text-muted">

                                        No prospect records found.

                                    </td>

                                </tr>
                            ` : ''}

                        </tbody>

                    </table>

                </div>

                <p class="text-muted mpdm-report-no-results"
                   hidden>
                    No prospects match your search.
                </p>

                <p class="text-muted">

                    Fatal flaws override normal priority
                    classification. Rejected and incomplete
                    assessments are excluded from ranking.

                </p>

            </div>
        `;
    }

    function renderTabs() {
        return `
            <div class="hpt-shell mpdm-shell">

                <div class="d-flex align-items-center flex-wrap">
                <div class="hpt-tabs"
                     role="tablist"
                     aria-label="Mining Prospect Decision Matrix">

                    ${tabs.map((tab, index) => `
                        <button
                            type="button"
                            role="tab"
                            id="mpdm-${tab.key}-tab"
                            aria-controls="mpdm-${tab.key}-panel"
                            aria-selected="${index === 0}"
                            tabindex="${index === 0 ? 0 : -1}"
                            data-mpdm-tab="${tab.key}"
                            data-mobile-label="${tab.mobile}">
                            ${tab.label}
                        </button>
                    `).join('')}

                </div>

                <div class="ml-3 my-2">
                    ${renderExcelButton('report')}
                </div>
                </div>

                ${tabs.map((tab, index) => `
                    <section
                        id="mpdm-${tab.key}-panel"
                        role="tabpanel"
                        aria-labelledby="mpdm-${tab.key}-tab"
                        ${index === 0 ? '' : 'hidden'}>

                        <div class="frappe-card p-4">
                            <h4>${tab.label}</h4>

                            <p class="text-muted">
                                This section is under development.
                            </p>
                        </div>

                    </section>
                `).join('')}

            </div>
        `;
    }

    function mountPage(wrapper) {
        const page = frappe.ui.make_app_page({
            parent: wrapper,
            title: 'Mining Prospect Project Decision Matrix',
            single_column: true
        });

        page.main.html(renderTabs());

        const root = page.main.find('.mpdm-shell')[0];

        const buttons = Array.from(
            root.querySelectorAll('[role="tab"]')
        );

        function activate(key) {
            if (!tabs.some(tab => tab.key === key)) {
                return;
            }

            for (const button of buttons) {
                const active =
                    button.dataset.mpdmTab === key;

                button.setAttribute(
                    'aria-selected',
                    String(active)
                );

                button.tabIndex = active ? 0 : -1;

                const panel = root.querySelector(
                    '#' + button.getAttribute('aria-controls')
                );

                panel.hidden = !active;
            }

            if (key === 'checklist') {
                loadChecklist();
            }

            if (key === 'report') {
                loadProspectReport();
            }
        }

        for (const button of buttons) {
            button.addEventListener('click', () => {
                activate(button.dataset.mpdmTab);
            });

            button.addEventListener('keydown', event => {
                if (![
                    'ArrowLeft',
                    'ArrowRight',
                    'Home',
                    'End'
                ].includes(event.key)) {
                    return;
                }

                event.preventDefault();

                const index = buttons.indexOf(button);

                const next =
                    event.key === 'Home' ? 0 :
                    event.key === 'End' ? buttons.length - 1 :
                    (
                        index +
                        (event.key === 'ArrowRight' ? 1 : -1) +
                        buttons.length
                    ) % buttons.length;

                activate(buttons[next].dataset.mpdmTab);
                buttons[next].focus();
            });
        }

        const scoringPanel = root.querySelector(
            '#mpdm-scoring-panel'
        );

        let scoringRequest = 0;

        async function loadScoringMatrix() {
            const request = ++scoringRequest;

            scoringPanel.innerHTML = `
                <p role="status">Loading Scoring Matrix...</p>
            `;

            try {
                const response = await frappe.call({
                    method: 'is_production.production.page.'
                        + 'mining_prospect_decision_matrix.'
                        + 'mining_prospect_decision_matrix.'
                        + 'get_scoring_matrix'
                });

                if (request !== scoringRequest) return;

                scoringPanel.innerHTML =
                    renderScoringMatrix(response.message);

            } catch (error) {
                if (request !== scoringRequest) return;

                scoringPanel.innerHTML = `
                    <div class="alert alert-danger" role="alert">
                        Unable to load Scoring Matrix.
                        Check configuration and permissions.
                    </div>
                    <button type="button"
                            class="btn btn-default mpdm-refresh">
                        Retry
                    </button>
                `;
            }
        }

        // Server independently authorizes each Excel download.
        root.addEventListener('click', event => {

            const button = event.target.closest(
                '[data-export-type]'
            );

            if (!button || !root.contains(button)) {
                return;
            }

            const exportType = button.dataset.exportType;

            const allowedTypes = [
                'evaluation',
                'checklist',
                'scoring',
                'report'
            ];

            if (!allowedTypes.includes(exportType)) {
                return;
            }

            const endpoint =
                'is_production.production.page.' +
                'mining_prospect_decision_matrix.' +
                'prospect_excel.export_excel';

            const params = new URLSearchParams({
                export_type: exportType
            });

            window.location.href =
                '/api/method/' +
                endpoint +
                '?' +
                params.toString();
        });

        scoringPanel.addEventListener('click', event => {
            if (event.target.closest('.mpdm-refresh')) {
                loadScoringMatrix();
            }

            if (event.target.closest('.mpdm-edit-settings')) {
                frappe.set_route(
                    'Form',
                    'Mining Prospect Scoring Settings'
                );
            }
        });

        loadScoringMatrix();

        const evaluationPanel = root.querySelector(
            '#mpdm-evaluation-panel'
        );

        let evaluationRequest = 0;
        let evaluationLoaded = false;

        async function loadProspectEvaluation() {
            const request = ++evaluationRequest;

            evaluationPanel.innerHTML = `
                <p role="status">Loading Prospect Evaluation...</p>
            `;

            try {
                const response = await frappe.call({
                    method: 'is_production.production.page.'
                        + 'mining_prospect_decision_matrix.'
                        + 'mining_prospect_decision_matrix.'
                        + 'get_prospect_evaluation'
                });

                if (request !== evaluationRequest) return;

                evaluationPanel.innerHTML =
                    renderProspectEvaluation(response.message);

                evaluationLoaded = true;

            } catch (error) {
                if (request !== evaluationRequest) return;

                evaluationLoaded = false;

                evaluationPanel.innerHTML = `
                    <div class="alert alert-danger" role="alert">
                        Unable to load Prospect Evaluation.
                        Check configuration and permissions.
                    </div>
                    <button type="button"
                            class="btn btn-default
                                   mpdm-prospect-refresh">
                        Retry
                    </button>
                `;
            }
        }

        evaluationPanel.addEventListener('click', event => {
            if (event.target.closest('.mpdm-prospect-refresh')) {
                loadProspectEvaluation();
            }

            if (event.target.closest('.mpdm-add-prospect')) {
                frappe.new_doc('Mining Prospect');
            }

            const recordButton = event.target.closest(
                '.mpdm-open-prospect'
            );

            if (recordButton) {
                frappe.set_route(
                    'Form',
                    'Mining Prospect',
                    recordButton.dataset.record
                );
            }
        });

        evaluationPanel.addEventListener('input', event => {
            if (event.target.id !== 'mpdm-prospect-search') return;

            const query = event.target.value.trim().toLowerCase();

            let visible = 0;

            const records = evaluationPanel.querySelectorAll(
                '.mpdm-prospect-row'
            );

            for (const row of records) {
                const matches = row.dataset.prospectName
                    .toLowerCase().includes(query);

                row.hidden = !matches;

                if (matches) visible++;
            }

            const message = evaluationPanel.querySelector(
                '.mpdm-no-search-results'
            );

            if (message) {
                message.hidden = (
                    records.length === 0 || visible > 0
                );
            }
        });

        const evaluationTab = root.querySelector(
            '#mpdm-evaluation-tab'
        );

        evaluationTab.addEventListener('click', () => {
            if (!evaluationLoaded) loadProspectEvaluation();
        });

        root.addEventListener('keydown', event => {
            if (![
                'ArrowLeft', 'ArrowRight', 'Home', 'End'
            ].includes(event.key)) return;

            if (!event.target.matches('[role="tab"]')) return;

            if (!evaluationPanel.hidden && !evaluationLoaded) {
                loadProspectEvaluation();
            }
        });

        const checklistPanel = root.querySelector(
            '#mpdm-checklist-panel'
        );

        let checklistRequest = 0;

        async function loadChecklist() {

            const request = ++checklistRequest;

            checklistPanel.innerHTML = `
                <p role="status">Loading Checklist...</p>
            `;

            try {

                const response = await frappe.call({
                    method: 'is_production.production.page.'
                        + 'mining_prospect_decision_matrix.'
                        + 'mining_prospect_decision_matrix.'
                        + 'get_prospect_checklist'
                });

                if (request !== checklistRequest) return;

                checklistPanel.innerHTML =
                    renderChecklist(response.message);

            } catch (error) {

                if (request !== checklistRequest) return;

                checklistPanel.innerHTML = `
                    <div class="alert alert-danger" role="alert">
                        Unable to load Checklist.
                        Check configuration and permissions.
                    </div>

                    <button type="button"
                            class="btn btn-default
                                   mpdm-checklist-refresh">
                        Retry
                    </button>
                `;
            }
        }

        checklistPanel.addEventListener('click', event => {

            if (
                event.target.closest(
                    '.mpdm-checklist-refresh'
                )
            ) {
                loadChecklist();
                return;
            }

            const createButton = event.target.closest(
                '.mpdm-create-checklist'
            );

            if (createButton) {

                frappe.new_doc(
                    'Mining Prospect Checklist',
                    {
                        mining_prospect:
                            createButton.dataset.prospect
                    }
                );

                return;
            }

            const openButton = event.target.closest(
                '.mpdm-open-checklist'
            );

            if (openButton) {

                frappe.set_route(
                    'Form',
                    'Mining Prospect Checklist',
                    openButton.dataset.record
                );
            }
        });

        checklistPanel.addEventListener('input', event => {

            if (
                event.target.id !== 'mpdm-checklist-search'
            ) return;

            const query =
                event.target.value.trim().toLowerCase();

            const records = checklistPanel.querySelectorAll(
                '.mpdm-checklist-row'
            );

            let visible = 0;

            for (const row of records) {

                const matches = row.dataset.prospectName
                    .toLowerCase().includes(query);

                row.hidden = !matches;

                if (matches) visible++;
            }

            const message = checklistPanel.querySelector(
                '.mpdm-checklist-no-results'
            );

            if (message) {
                message.hidden = (
                    records.length === 0 || visible > 0
                );
            }
        });

        const reportPanel = root.querySelector(
            '#mpdm-report-panel'
        );

        let reportRequest = 0;

        async function loadProspectReport() {

            const request = ++reportRequest;

            reportPanel.innerHTML = `
                <p role="status">
                    Loading Mining Prospect Report...
                </p>
            `;

            try {

                const response = await frappe.call({

                    method: 'is_production.production.page.'
                        + 'mining_prospect_decision_matrix.'
                        + 'mining_prospect_decision_matrix.'
                        + 'get_prospect_report'

                });

                if (request !== reportRequest) return;

                reportPanel.innerHTML =
                    renderProspectReport(response.message);

            } catch (error) {

                if (request !== reportRequest) return;

                reportPanel.innerHTML = `
                    <div class="alert alert-danger"
                         role="alert">

                        Unable to load Prospect Report.
                        Check configuration and permissions.

                    </div>

                    <button type="button"
                            class="btn btn-default
                                   mpdm-report-refresh">
                        Retry
                    </button>
                `;
            }
        }

        reportPanel.addEventListener('click', event => {

            if (
                event.target.closest(
                    '.mpdm-report-refresh'
                )
            ) {

                loadProspectReport();

                return;
            }

            const button = event.target.closest(
                '.mpdm-report-open'
            );

            if (button) {

                frappe.set_route(
                    'Form',
                    'Mining Prospect',
                    button.dataset.record
                );
            }
        });

        reportPanel.addEventListener('input', event => {

            if (
                event.target.id !== 'mpdm-report-search'
            ) return;

            const query = event.target.value
                .trim()
                .toLowerCase();

            const records = reportPanel.querySelectorAll(
                '.mpdm-report-row'
            );

            let visible = 0;

            for (const row of records) {

                const matches = row.dataset.prospectName
                    .toLowerCase()
                    .includes(query);

                row.hidden = !matches;

                if (matches) visible++;
            }

            const message = reportPanel.querySelector(
                '.mpdm-report-no-results'
            );

            if (message) {

                message.hidden = (
                    records.length === 0 || visible > 0
                );
            }
        });

        activate('scoring');
    }

    frappe.pages[
        'mining-prospect-decision-matrix'
    ].on_page_load = mountPage;

})();
