const $ = (id) => document.getElementById(id);
const labels = {
  sqlite_scan: 'SQLite · primary keys',
  sqlite_indexed: 'SQLite · selected indexes',
  duckdb: 'DuckDB · column store',
};
let workspace,
  selected = null,
  history = [],
  kind = 'read',
  view = 'preview',
  generation = 0,
  timer,
  submitting = false;
const node = (tag, text, cls = '') => {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  e.className = cls;
  return e;
};
const fmt = (v, d = 2) =>
  Number(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
const status = (s, error = false) => {
  $('status').textContent = s;
  $('status').classList.toggle('error', error);
};
async function api(path, data) {
  const response = await fetch(
    path,
    data === undefined
      ? { cache: 'no-store' }
      : {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-Quarry-Workspace': workspace.workspace_id,
          },
          body: JSON.stringify(data),
        },
  );
  const value = await response.json();
  if (!response.ok) {
    const e = Error(value.error || 'HTTP ' + response.status);
    e.confirmed = true;
    throw e;
  }
  return value;
}
function lines() {
  $('line-numbers').textContent = $('sql')
    .value.split('\n')
    .map((_, i) => i + 1)
    .join('\n');
}
$('sql').oninput = lines;
$('sql').onscroll = () => {
  $('line-numbers').scrollTop = $('sql').scrollTop;
};
$('sql').onkeydown = (e) => {
  if (e.key === 'Tab') {
    e.preventDefault();
    $('sql').setRangeText('  ', $('sql').selectionStart, $('sql').selectionEnd, 'end');
    lines();
  }
};
function example(e) {
  kind = e.kind;
  $('experiment-name').value = e.name;
  $('read-fields').hidden = kind !== 'read';
  $('write-fields').hidden = kind !== 'write';
  $('sql').value = e.sql || '';
  $('parameters').value = JSON.stringify(e.parameters || {}, null, 2);
  $('batch-size').value = e.batch_size || 200;
  for (const input of $('indexes').querySelectorAll('input'))
    input.checked = e.indexes.includes(input.value);
  lines();
}
$('example').onchange = () => example(workspace.examples.find((e) => e.id === $('example').value));
function request() {
  const base = {
    kind,
    name: $('experiment-name').value.trim(),
    request_key: crypto.randomUUID(),
    indexes: [...$('indexes').querySelectorAll('input:checked')].map((i) => i.value),
    runs: Number($('runs').value),
  };
  return kind === 'read'
    ? { ...base, sql: $('sql').value, parameters: JSON.parse($('parameters').value) }
    : { ...base, batch_size: Number($('batch-size').value) };
}
function pending(body) {
  if (body)
    sessionStorage.setItem(
      'quarry-pending',
      JSON.stringify({ workspace: workspace.workspace_id, body }),
    );
  else sessionStorage.removeItem('quarry-pending');
  $('pending-retry').hidden = !body;
}
async function submit(body) {
  if (submitting) return;
  submitting = true;
  $('run').disabled = true;
  $('retry').disabled = true;
  try {
    pending(body);
    status('Submitting a durable experiment…');
    const receipt = await api('/api/experiments', body);
    pending(null);
    status(
      receipt.replayed
        ? 'Original request recovered. No duplicate experiment.'
        : 'Queued. Engine work runs in an owned process.',
    );
    await load(receipt.id);
    await refresh();
  } catch (e) {
    if (e.confirmed) pending(null);
    status(e.message, true);
  } finally {
    submitting = false;
    $('run').disabled = false;
    $('retry').disabled = false;
  }
}
$('run').onclick = () => {
  try {
    submit(request());
  } catch (e) {
    status(e.message, true);
  }
};
$('retry').onclick = () => {
  try {
    const s = JSON.parse(sessionStorage.getItem('quarry-pending'));
    if (s.workspace !== workspace.workspace_id)
      throw Error('Pending request belongs to a different workspace.');
    submit(s.body);
  } catch (e) {
    status(e.message, true);
  }
};
$('discard').onclick = () => {
  pending(null);
  status('Local retry cleared. Check history before starting a replacement.');
};
async function refresh() {
  history = (await api('/api/experiments')).experiments;
  $('history-count').textContent = history.length;
}
async function load(id) {
  const token = ++generation;
  clearTimeout(timer);
  try {
    const d = await api('/api/experiments/' + id);
    if (token !== generation) return;
    selected = d;
    render();
    if (['queued', 'running'].includes(d.status)) timer = setTimeout(() => load(id), 600);
    else await refresh();
  } catch (e) {
    if (token === generation) status(e.message, true);
  }
}
function render() {
  const busy = ['queued', 'running'].includes(selected.status);
  status(
    selected.status === 'completed'
      ? 'Experiment #' + selected.sequence + ' completed. Plans, samples and comparisons are saved.'
      : selected.status === 'running'
        ? 'Experiment #' + selected.sequence + ' is running in its owned worker.'
        : selected.status === 'queued'
          ? 'Experiment #' + selected.sequence + ' is queued.'
          : 'Experiment #' +
            selected.sequence +
            ' is ' +
            selected.status +
            '. No complete result was published.',
    ['failed', 'interrupted'].includes(selected.status),
  );
  document.body.classList.toggle('run-pulse', busy);
  $('connection').textContent = busy ? 'Experiment active' : 'Local workspace';
  $('active-status').textContent = selected.status.toUpperCase();
  $('active-status').className = 'state ' + selected.status;
  $('active-name').textContent = selected.request.name;
  $('cancel').hidden = !busy;
  $('export').disabled = false;
  $('restore').disabled = false;
  $('result-binding').textContent =
    '#' +
    String(selected.sequence).padStart(3, '0') +
    ' · ' +
    selected.request.kind.toUpperCase() +
    ' · source ' +
    selected.source_hash.slice(0, 12) +
    ' · ' +
    selected.request.runs +
    ' repetitions · ' +
    selected.created.slice(0, 19).replace('T', ' ') +
    ' UTC. Editor changes do not alter this saved result.';
  plans();
  timings();
  rows();
}
$('cancel').onclick = async () => {
  const id = selected?.id;
  if (!id) return;
  try {
    await api('/api/experiments/' + id + '/cancel', {});
    if (selected?.id === id) await load(id);
  } catch (e) {
    status(e.message, true);
  }
};
for (const id of ['left-variant', 'right-variant'])
  $(id).onchange = () => {
    plans();
    rows();
  };
function tree(nodes, format) {
  const list = node('ul', undefined, 'tree-list');
  for (const item of nodes) {
    const li = node('li', undefined, 'operator'),
      detail = item.detail || item.name,
      card = node(
        'div',
        undefined,
        'operator-card' + (/SCAN/.test(detail) && !/COVERING/.test(detail) ? ' scan' : ''),
      );
    if (format === 'sqlite_eqp')
      card.append(node('strong', detail.split(' ').slice(0, 3).join(' ')), node('small', detail));
    else {
      card.append(node('strong', item.name));
      const info = item.extra_info || {};
      for (const key of ['Table', 'Type', 'Estimated Cardinality', 'Top', 'Join Type'])
        if (info[key] !== undefined) card.append(node('small', key + ': ' + info[key]));
      if (Object.keys(info).length) {
        const more = node('details');
        more.append(
          node('summary', 'Operator details'),
          node('pre', JSON.stringify(info, null, 2)),
        );
        card.append(more);
      }
    }
    li.append(card);
    if (item.children?.length) li.append(tree(item.children, format));
    list.append(li);
  }
  return list;
}
function roots(plan) {
  if (plan.format !== 'sqlite_eqp') return plan.nodes;
  const map = new Map(plan.nodes.map((n) => [n.id, { ...n, children: [] }])),
    top = [];
  for (const n of map.values()) {
    const parent = map.get(n.parent);
    if (parent && parent !== n) parent.children.push(n);
    else top.push(n);
  }
  return top;
}
function plans() {
  for (const side of ['left', 'right']) {
    const target = $(side + '-plan'),
      report = selected?.result?.variants[$(side + '-variant').value];
    target.replaceChildren();
    if (!report) {
      target.append(
        node(
          'p',
          selected?.error ||
            'Awaiting a complete worker artifact. Partial timing is not published.',
          'empty',
        ),
      );
      continue;
    }
    if (report.error) {
      target.append(node('p', report.error, 'error-copy'));
      continue;
    }
    if (report.plan) target.append(tree(roots(report.plan), report.plan.format));
    else
      for (const [i, t] of report.trials.entries())
        target.append(
          node(
            'div',
            'Trial ' +
              (i + 1) +
              '\n' +
              t.updated_rows +
              ' rows · +' +
              t.cost_delta_cents +
              ' cents\nRollback verified · commit verified',
            'write-check',
          ),
        );
  }
  const all = Object.values(selected?.result?.comparisons || {}),
    verdict = !all.length
      ? 'pending'
      : all.some((v) => v.verdict === 'different')
        ? 'different'
        : all.every((v) => v.verdict === 'equal')
          ? 'equal'
          : 'inconclusive',
    box = $('agreement');
  box.className = 'agreement ' + verdict;
  box.replaceChildren(
    node('span', verdict === 'equal' ? '✓' : verdict === 'different' ? '≠' : '—', 'agreement-icon'),
  );
  const text = node('div');
  text.append(
    node(
      'strong',
      {
        equal:
          selected?.request.kind === 'write'
            ? 'All copied writes verified'
            : 'All three variants return equal typed rows',
        different: 'Engine results differ',
        inconclusive: 'Comparison is inconclusive',
        pending: 'No completed comparison',
      }[verdict],
    ),
  );
  text.append(
    node(
      'span',
      verdict === 'different'
        ? 'Inspect typed differences below. Matching timing does not imply matching semantics.'
        : verdict === 'equal'
          ? selected?.request.kind === 'write'
            ? 'Rollback, exact updated values, row count and aggregate delta verified.'
            : 'Values, multiplicity and column labels checked; ordering is reported separately.'
          : 'Errors, bounded results and interrupted runs cannot establish full equality.',
    ),
  );
  box.append(text);
}
function timings() {
  $('timing-region').textContent =
    selected?.request.kind === 'write'
      ? 'BEGIN + UPDATE BATCH + COMMIT / MILLISECONDS'
      : 'EXECUTE + FETCH + ENCODE / MILLISECONDS';
  const box = $('timings'),
    result = selected?.result;
  box.replaceChildren();
  if (!result) {
    box.append(node('p', 'No complete measured artifact.', 'empty'));
    return;
  }
  const max = Math.max(
    0.001,
    ...Object.values(result.variants).flatMap((v) => v.samples.map((s) => s.milliseconds)),
  );
  for (const key of Object.keys(labels)) {
    const r = result.variants[key],
      row = node('div', undefined, 'timing-row'),
      label = node('div', labels[key], 'timing-label');
    label.append(node('small', r.error ? 'engine error' : r.samples.length + ' measured samples'));
    row.append(label);
    const track = node('div', undefined, 'timing-track');
    if (!r.error) {
      const bar = node('div', undefined, 'timing-bar');
      bar.style.width = (r.median_ms / max) * 100 + '%';
      track.append(bar);
      for (const s of r.samples) {
        const dot = node('i', undefined, 'timing-dot');
        dot.style.left = (s.milliseconds / max) * 100 + '%';
        dot.title = fmt(s.milliseconds, 3) + ' ms';
        track.append(dot);
      }
    }
    row.append(track);
    const value = node('div', r.error ? '—' : fmt(r.median_ms), 'timing-value');
    value.append(node('small', ' ms'));
    row.append(value);
    const setup = r.setup || r.trials?.[0]?.setup,
      description = node('div', undefined, 'timing-setup');
    if (setup)
      description.append(
        node('div', 'index build ' + fmt(setup.index_build_ms, 1) + ' ms'),
        node(
          'div',
          fmt(setup.allocated_index_bytes / 1024, 0) + ' KiB allocated · ' + setup.version,
        ),
      );
    row.append(description);
    box.append(row);
  }
  const m = result.measurement;
  $('conditions-text').textContent =
    m.timed_region +
    '. ' +
    m.cache_scope +
    ' Variant order: ' +
    m.order.map((k) => labels[k]).join(' → ') +
    '. ' +
    (m.fixture || m.comparison) +
    ' Sample lines are repetitions; bar length is median. Index setup shown for the first write trial. Host: ' +
    result.host.system +
    ' ' +
    result.host.machine +
    ', Python ' +
    result.host.python +
    ', ' +
    result.host.logical_cpus +
    ' logical CPUs.';
}
for (const b of document.querySelectorAll('[data-view]'))
  b.onclick = () => {
    view = b.dataset.view;
    for (const x of document.querySelectorAll('[data-view]'))
      x.classList.toggle('selected', x === b);
    rows();
  };
function rows() {
  const box = $('result-content');
  box.replaceChildren();
  if (!selected) return;
  if (view === 'request') {
    const content = node('div', undefined, 'difference');
    content.append(node('pre', JSON.stringify(selected.request, null, 2)));
    box.append(content);
    $('row-caption').textContent = 'IMMUTABLE ACCEPTED REQUEST';
    return;
  }
  if (view === 'events') {
    const list = node('ol', undefined, 'events');
    for (const e of selected.events) {
      const li = node('li');
      li.append(
        node('time', e.at.slice(0, 23).replace('T', ' ') + ' UTC'),
        node('strong', e.status),
        node('span', e.detail),
      );
      list.append(li);
    }
    box.append(list);
    $('row-caption').textContent = 'DURABLE CATALOG EVENTS';
    return;
  }
  if (!selected.result) {
    box.append(node('p', selected.error || 'This run has no complete artifact.', 'empty'));
    $('row-caption').textContent = 'NO RESULT';
    return;
  }
  if (view === 'difference') {
    const d = node('div', undefined, 'difference');
    for (const [key, comparison] of Object.entries(selected.result.comparisons)) {
      const section = node('section', undefined, 'diff-comparison');
      const heading = node('div', undefined, 'diff-heading');
      heading.append(
        node(
          'h3',
          key === 'all_variants' ? 'All write variants' : 'SQLite primary keys ↔ ' + labels[key],
        ),
        node('strong', comparison.verdict.toUpperCase(), 'diff-verdict ' + comparison.verdict),
      );
      section.append(heading);
      section.append(
        node(
          'p',
          comparison.reason ||
            'Typed rows: ' +
              (comparison.typed_multiset_equal ? 'equal' : 'different') +
              ' · Ordered rows: ' +
              (comparison.ordered_equal ? 'equal' : 'different') +
              ' · Column labels: ' +
              (comparison.columns_equal ? 'equal' : 'different'),
          'diff-summary',
        ),
      );
      if (comparison.verdict === 'different') {
        const grid = node('div', undefined, 'diff-grid');
        for (const side of ['left', 'right']) {
          const engine = side === 'left' ? 'sqlite_scan' : key;
          const panel = node('div', undefined, 'diff-side');
          panel.append(
            node('h4', labels[engine]),
            node(
              'p',
              comparison[side + '_only_count'] + ' unmatched rows · first 5 examples',
              'diff-count',
            ),
          );
          const table = node('table', undefined, 'data-table'),
            header = node('tr'),
            head = node('thead');
          for (const column of selected.result.variants[engine].result.columns)
            header.append(node('th', column));
          header.append(node('th', 'copies'));
          head.append(header);
          table.append(head);
          const body = node('tbody');
          for (const example of comparison[side + '_only_examples'].slice(0, 5)) {
            const row = node('tr');
            for (const cell of example.row) {
              const td = node('td');
              td.append(
                node('span', cell.value === null ? 'NULL' : String(cell.value)),
                node('small', cell.type, 'type-label'),
              );
              row.append(td);
            }
            row.append(node('td', example.count));
            body.append(row);
          }
          table.append(body);
          const scroll = node('div', undefined, 'diff-scroll');
          scroll.append(table);
          panel.append(scroll);
          grid.append(panel);
        }
        section.append(grid);
      }
      const raw = node('details', undefined, 'raw-comparison');
      raw.append(
        node('summary', 'Raw comparison JSON'),
        node('pre', JSON.stringify(comparison, null, 2)),
      );
      section.append(raw);
      d.append(section);
    }
    box.append(d);
    $('row-caption').textContent = 'EXACT TYPED COMPARISON';
    return;
  }
  const variant = $('right-variant').value,
    r = selected.result.variants[variant];
  if (!r.result || r.error) {
    box.append(
      node(
        'p',
        r.error || 'Write trials are verified on disposable copies; source rows are unchanged.',
        'empty',
      ),
    );
    $('row-caption').textContent = selected.request.kind.toUpperCase();
    return;
  }
  const result = r.result,
    table = node('table', undefined, 'data-table'),
    head = node('thead'),
    tr = node('tr');
  for (const c of result.columns) tr.append(node('th', c));
  head.append(tr);
  table.append(head);
  const body = node('tbody');
  for (const row of result.preview) {
    const tr = node('tr');
    for (const c of row) {
      const td = node('td');
      if (c.type === 'null') td.append(node('span', 'NULL', 'null'));
      else
        td.append(
          node(
            'small',
            { integer: 'int', text: 'str', decimal: 'dec', float: 'f64', boolean: 'bool' }[c.type],
          ),
          document.createTextNode(String(c.value)),
        );
      tr.append(td);
    }
    body.append(tr);
  }
  table.append(body);
  box.append(table);
  $('row-caption').textContent =
    labels[variant] +
    ' / ' +
    result.preview.length +
    ' SHOWN OF ' +
    result.row_count.toLocaleString() +
    (result.complete ? '' : '+ · BOUNDED');
}
function drawer(title) {
  $('drawer-title').textContent = title;
  $('drawer-content').replaceChildren();
  $('drawer').showModal();
  return $('drawer-content');
}
$('drawer-close').onclick = () => $('drawer').close();
$('history-open').onclick = async () => {
  try {
    await refresh();
    const box = drawer('Experiments');
    if (!history.length) box.append(node('p', 'No experiments submitted.'));
    for (const e of history) {
      const b = node('button', undefined, 'history-item');
      b.append(
        node('span', e.status.toUpperCase(), 'state ' + e.status),
        node('strong', e.request.name),
        node(
          'span',
          '#' +
            e.sequence +
            ' · ' +
            e.request.kind +
            ' · ' +
            e.created.slice(0, 19).replace('T', ' ') +
            ' UTC',
        ),
      );
      b.onclick = () => {
        $('drawer').close();
        load(e.id);
      };
      box.append(b);
    }
  } catch (e) {
    status(e.message, true);
  }
};
$('source-open').onclick = () => {
  const box = drawer('Source & schema'),
    d = workspace.dataset;
  box.append(
    node(
      'p',
      d.rows.toLocaleString() +
        ' real City of Calgary building-permit records, applied in 2000–2025. A pinned projection excludes names, addresses and coordinates. Current status is as retrieved, not historical status at application time.',
    ),
  );
  const link = node('a', 'Open the publisher dataset');
  link.href = 'https://data.calgary.ca/Business-and-Economic-Activity/Building-Permits/c2es-76ed';
  link.target = '_blank';
  link.rel = 'noreferrer';
  box.append(
    link,
    node('h3', 'Source bytes'),
    node(
      'pre',
      'Raw CSV SHA-256\n' + d.source_sha256 + '\n\nCanonical rows SHA-256\n' + d.canonical_sha256,
    ),
  );
  box.append(
    node('h3', 'Preserved source exceptions'),
    node(
      'p',
      d.diagnostics.null_cost.toLocaleString() +
        ' missing costs · ' +
        d.diagnostics.negative_cost +
        ' negative costs · ' +
        d.diagnostics.negative_units +
        ' negative housing-unit values. No silent filling or clipping.',
    ),
  );
  box.append(
    node('h3', 'permits'),
    node('pre', workspace.columns.join('\n')),
    node(
      'p',
      'Dates are ISO civil-date text. cost_cents and area_hundredths_sqft are exact scaled integers. row_id is an importer ordinal; permit_id is the publisher identifier. No currency or inflation conversion.',
    ),
  );
  box.append(
    node('h3', 'communities'),
    node('pre', 'code · display_name · observed_name_variants\nsource_permit_count'),
    node(
      'p',
      '315 derived reference rows. Display names use the most frequent observed label with lexical tie-break, not an authoritative current geography register.',
    ),
  );
  box.append(
    node('h3', 'Execution limits'),
    node('pre', JSON.stringify(workspace.limits, null, 2)),
    node(
      'p',
      'Local trusted-user SQL profile: read-only statements, named parameters and listed relational functions. No files, extensions, arbitrary writes or external tables. This is not an operating-system sandbox.',
    ),
  );
};
$('export').onclick = () => {
  if (!selected) return;
  const url = URL.createObjectURL(
      new Blob([JSON.stringify(selected, null, 2) + '\n'], { type: 'application/json' }),
    ),
    a = node('a');
  a.href = url;
  a.download = 'quarry-' + selected.id + '.json';
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
$('restore').onclick = () => {
  if (!selected) return;
  example(selected.request);
  $('runs').value = selected.request.runs;
  let custom = $('example').querySelector('option[value="saved"]');
  if (!custom) {
    custom = node('option', 'Saved experiment inputs');
    custom.value = 'saved';
    custom.disabled = true;
    $('example').append(custom);
  }
  $('example').value = 'saved';
  status('Saved inputs loaded into the editor. Run creates a new experiment and new measurements.');
};
async function start() {
  try {
    workspace = await api('/api/workspace');
    $('dataset-caption').textContent =
      workspace.dataset.rows.toLocaleString() + ' records · 2000–2025 · pinned CSV';
    $('connection').textContent = 'Local workspace';
    $('connection-dot').className = 'ready';
    for (const e of workspace.examples) {
      const o = node('option', e.name);
      o.value = e.id;
      $('example').append(o);
    }
    for (const [key, sql] of Object.entries(workspace.indexes)) {
      const label = node('label'),
        input = node('input');
      input.type = 'checkbox';
      input.value = key;
      const copy = node('span', key.replaceAll('_', ' + '));
      copy.append(node('small', sql.slice(sql.indexOf('('))));
      label.append(input, copy);
      $('indexes').append(label);
    }
    example(workspace.examples[0]);
    await refresh();
    const saved = sessionStorage.getItem('quarry-pending');
    if (saved) {
      try {
        const v = JSON.parse(saved);
        if (v.workspace === workspace.workspace_id) $('pending-retry').hidden = false;
        else pending(null);
      } catch {
        pending(null);
      }
    }
    if (history.length)
      await load(
        history.find((e) => e.status === 'completed' && e.request.kind === 'read')?.id ||
          history[0].id,
      );
  } catch (e) {
    $('connection').textContent = 'Connection failed';
    $('connection-dot').className = 'error';
    $('run').disabled = true;
    status(e.message, true);
  }
}
start();
