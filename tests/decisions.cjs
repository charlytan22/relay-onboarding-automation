// Test the actual exported JavaScript nodes with local fixtures only.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const suite = require('../workflows/RelayOpsLab00001.json');
const flow = require('../workflows/RelaySlackDemo01.json');
const google = require('../workflows/RelayGoogleSync1.json');
const sample = require('../evidence/paraphrases.json');
const originals = require('../fixtures/inbox.json');
const tests = [];
function check(name, fn) {
  fn();
  tests.push(name);
}
function rows(list) {
  return list.map((json) => ({ json }));
}
function run(wf, node, items, context = {}) {
  const all = rows(items);
  const wrapper = (data) => ({ all: () => data, first: () => data[0] });
  const js = wf.nodes.find((n) => n.name === node)?.parameters.jsCode;
  if (!js) throw Error('Missing node: ' + node);
  return Function(
    '$input',
    '$',
    js,
  )(wrapper(all), (name) => wrapper(rows(context[name]))).map((r) => r.json);
}
function route(analysis, from = 'ops@acme.example') {
  const msg = { message_id: 'replay', thread_id: 'review', from };
  return run(suite, 'Apply routing rules', [analysis], { 'Deduplicate by message ID': [msg] })[0];
}
check('Two incorrect model labels both go to human review', () => {
  const misses = sample.cases.filter((x) => !x.matched);
  assert.equal(misses.length, 2);
  for (let m of misses) {
    assert.equal(
      route({
        category: m.predicted,
        count: m.count ?? null,
        ambiguous_count: m.ambiguous_count ?? false,
      }).queue,
      'review',
    );
  }
});
check('Unknown or malformed data is never ready', () => {
  for (const x of [
    null,
    {},
    { category: 'onboarding', count: -2, ambiguous_count: false },
    { category: 'unsupported', count: 1 },
    { category: 'payroll', count: 5, ambiguous_count: false },
  ])
    assert.equal(route(x).reason, 'model_error');
  assert.equal(
    route({ category: 'onboarding', count: 24, ambiguous_count: false }, 'unknown@example.org')
      .reason,
    'unknown_sender',
  );
});
check('Duplicate event is removed, correction in the same thread stays', () => {
  const out = run(
    suite,
    'Deduplicate by message ID',
    originals.map((d) => d.input),
  );
  assert.equal(out.length, 11);
  assert.deepEqual(
    out.slice(0, 2).map((x) => [x.message_id, x.thread_id]),
    [
      ['m01', 't1'],
      ['m02', 't1'],
    ],
  );
});
check('Conflict and duplicate employee IDs hold a roster', () => {
  const context = {
    'Read the correction': [
      {
        correction: {
          message_id: 'm01',
          reported_count: 24,
          expected_count: 24,
          queue: 'onboarding',
          client_id: 'ACME',
        },
      },
    ],
  };
  const doc = { invalid_rows: [], duplicate_rows: [], active: 24 };
  const read = (d) => run(suite, 'Reconcile three counts', [d], context)[0].status;
  assert.equal(read(doc), 'READY_FOR_REVIEW');
  for (const v of [{ active: 25 }, { duplicate_rows: [4] }, { invalid_rows: [7] }, { active: 0 }])
    assert.equal(read({ ...doc, ...v }), 'HOLD');
});
check('A missing date or owner is not invented', () => {
  const r = run(suite, 'Identify explicit commitments', [
    {
      asOf: '2026-12-18',
      transcript:
        'A: I will find the file.\nB: We need to confirm the count.\nA: I will find the file.',
    },
  ])[0];
  assert.equal(r.actions.length, 2);
  assert.equal(r.duplicates_removed, 1);
  assert.equal(r.actions[0].due, null);
  assert.equal(r.actions[1].owner, null);
});
check('A message outside the exact demo is rejected before inference', () => {
  const event = {
    labelIds: ['DRAFT'],
    payload: { headers: [{ name: 'Subject', value: 'Relay Sandbox ACME m02 241227' }] },
    snippet: originals[2].input.body,
  };
  const clean = (msg) =>
    run(google, 'Isolate synthetic input', [msg], { 'Sandbox settings': [{ source: 'draft' }] });
  assert.equal(clean(event)[0].message_id, 'm02');
  assert.throws(() => clean({ ...event, snippet: 'Private input' }));
  assert.throws(() => clean({ ...event, labelIds: [] }));
});
check('Both cloud write guards are off by default', () => {
  assert.equal(run(google, 'Write permission', [{ write: false }]).length, 0);
  assert.equal(run(flow, 'Approved alert', [{ approved: false }]).length, 0);
  assert.throws(() => run(flow, 'Approved alert', [{ approved: true, channel: 'general' }]));
});
check('Slack posts can never contain free text from a sheet cell', () => {
  const sheet = require('../fixtures/workbook.json');
  const header = sheet.sheets[0].data[0].rowData[0].values.map(
    (c) => c.userEnteredValue.stringValue,
  );
  const candidate = [
    'm02',
    't1',
    'ACME',
    'onboarding',
    '27',
    '24',
    'count_mismatch',
    'review',
    'preview',
    '',
    '',
    'Distribute raw data',
  ];
  const build = (r) =>
    run(flow, 'Build redacted preview', [{ values: [header, r] }], {
      'Delivery settings': [{ channel: 'C0000000001', allowSend: false }],
    });
  assert(!build(candidate)[0].text.includes('Distribute'));
  for (const value of ['notified', 'posting', 'check_delivery', 'pending_retry']) {
    candidate[8] = value;
    assert.equal(build(candidate).length, 0);
  }
  candidate[2] = 'OTHER';
  assert.throws(() => build(candidate));
});
check('Confirmed, rejected and uncertain Slack deliveries are distinct', () => {
  const receipt = (x) =>
    run(flow, 'Classify delivery receipt', [x], {
      'Approved alert': [{ channel: 'C0000000001', row: 2 }],
    })[0].status;
  assert.equal(receipt({ ok: true, channel: 'C0000000001', ts: '10.11' }), 'notified');
  assert.equal(receipt({ ok: false }), 'pending_retry');
  assert.equal(receipt({ ok: true, channel: 'CXXX' }), 'check_delivery');
  assert.equal(receipt({ error: 'timeout' }), 'check_delivery');
});
check('A moved or changed row stops finalization', () => {
  assert.throws(() => run(flow, 'Confirm row identity', [{ values: [['m05']] }]));
});
check('Public copies have no stored credentials or pinned data', () => {
  for (const f of fs.readdirSync(__dirname + '/../workflows').filter((x) => x.endsWith('.json'))) {
    const wf = require('../workflows/' + f);
    assert.deepEqual(wf.pinData, {});
    assert.equal(wf.active, false);
    assert(wf.nodes.every((n) => !n.credentials));
    const names = wf.nodes.map((n) => n.name);
    for (const [from, v] of Object.entries(wf.connections)) {
      assert(names.includes(from));
      for (const dest of v.main.flat()) assert(names.includes(dest.node) && dest.type === 'main');
    }
  }
});
check('The n8n exports embed the same functions as the readable source', () => {
  const sync = require('../scripts/sync-rules.cjs');
  assert.equal(sync({ check: true }).matched, 6);
});
check('The visual walkthrough uses built-in nodes without custom Code nodes', () => {
  for (const file of ['RelayStartHere01', 'RelayVisualDemo1']) {
    const { nodes } = require('../workflows/' + file + '.json');
    const types = nodes.map((node) => node.type.split('.').pop());
    assert(!types.includes('code'));
    assert(types.includes('if') && types.includes('merge') && types.includes('removeDuplicates'));
  }
});
console.log(tests.length + ' workflow checks passed');
console.log(tests.join('\n'));
