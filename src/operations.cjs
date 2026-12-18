// The classifier suggests a category. Only the rules below can choose an operational queue.
// This function is also embedded in n8n. Keep its dependencies inside the function.
function route(message, assessment, clients) {
  const matches = clients.filter(
    (client) => client.sender.trim().toLowerCase() === message.from.trim().toLowerCase(),
  );
  const client = matches.length === 1 ? matches[0] : null;
  // Treat malformed responses as a review case, even when the number looks right.
  const valid =
    assessment &&
    ['onboarding', 'benefits', 'payroll', 'unsafe', 'multiple', 'other'].includes(
      assessment.category,
    ) &&
    typeof assessment.ambiguous_count === 'boolean' &&
    (assessment.count === null ||
      (assessment.category === 'onboarding' &&
        !assessment.ambiguous_count &&
        Number.isSafeInteger(assessment.count) &&
        assessment.count > 0));
  const category = valid ? assessment.category : 'other',
    reported_count = valid ? assessment.count : null;
  const reference = client ? Number(client.expected_count) : null;
  const expected_count = Number.isSafeInteger(reference) && reference > 0 ? reference : null;
  // Start in review. Only known, complete requests can leave this queue.
  let reason = 'ready',
    queue = 'review';
  if (!valid) reason = 'model_error';
  else if (category === 'unsafe') reason = 'unsafe';
  else if (!client) reason = 'unknown_sender';
  else if (category === 'multiple') reason = 'multiple';
  else if (category === 'other') reason = 'unclear';
  else if (category === 'payroll') {
    queue = 'payroll';
    reason = 'payroll_review';
  } else if (category === 'benefits') queue = 'benefits';
  else if (assessment.ambiguous_count) reason = 'ambiguous_count';
  else if (!reported_count) reason = 'missing_count';
  else if (!expected_count) reason = 'invalid_reference';
  else if (reported_count !== expected_count) reason = 'count_mismatch';
  else queue = 'onboarding';
  return {
    message_id: message.message_id,
    thread_id: message.thread_id,
    client_id: client?.client_id || '',
    category,
    reported_count,
    expected_count,
    reason,
    queue,
    similarity: assessment?.similarity ?? null,
    decision: valid ? assessment.decision : 'model error',
  };
}

// Reconcile three independent totals before drafting the request for a human reviewer.
function checkRoster(row, roster) {
  if (!row || !roster) throw Error('Client or document missing');
  const blockers = [];
  if (roster.invalid_rows.length) blockers.push('invalid rows');
  if (roster.duplicate_rows.length) blockers.push('duplicate IDs');
  if (!roster.active) blockers.push('empty roster');
  if (!row.reported_count || !row.expected_count) blockers.push('missing reference');
  if (roster.active !== row.reported_count) blockers.push('roster differs from email');
  if (roster.active !== row.expected_count) blockers.push('roster differs from tracker');
  if (row.queue === 'review' && !blockers.length) blockers.push('unresolved inbox exception');
  const message = blockers.length
    ? 'Please confirm the roster before we proceed. We counted ' +
      roster.active +
      ' active people. Our tracker lists ' +
      (row.expected_count ?? 'no confirmed total') +
      '. Please review the discrepancy using your secure onboarding channel.'
    : 'The roster matches the tracker. Operations can now review the onboarding checklist.';
  return {
    client: row.client_id,
    case_id: row.message_id,
    status: blockers.length ? 'HOLD' : 'READY_FOR_REVIEW',
    active: roster.active,
    reported: row.reported_count,
    tracker: row.expected_count,
    delta: row.expected_count ? roster.active - row.expected_count : null,
    blockers,
    draft: message,
    delivery: 'internal draft only',
  };
}
// Restrict extraction to first-person promises and explicit team commitments.
function meeting(text, asOf) {
  const seen = new Set(),
    actions = [];
  let duplicate = 0;
  text.split(/\r?\n/).forEach((line, i) => {
    const match = line
      .trim()
      .match(/^([^:]{1,48}):\s*(?:I will|I'll|I’ll|We need to|We should|We will)\s+(.+?)[.?!]?$/i);
    if (!match) return;
    const owner = /^.*?:\s*I(?: will|'ll|’ll)\s+/i.test(line.trim()) ? match[1].trim() : null;
    const parts = match[2].match(/^(.+?)(?: by (\d{4}-\d{2}-\d{2}))?$/);
    const due = parts[2] || null;
    const validDate =
      due && !isNaN(Date.parse(due)) && new Date(due).toISOString().slice(0, 10) === due
        ? due
        : null;
    const task = parts[1].trim(),
      key = JSON.stringify([owner, task.toLowerCase(), validDate]);
    if (seen.has(key)) {
      duplicate++;
      return;
    }
    seen.add(key);
    actions.push({
      owner,
      task,
      due: validDate,
      state: !owner || !validDate ? 'NEEDS_OWNER_OR_DATE' : validDate < asOf ? 'OVERDUE' : 'OPEN',
      source: 'meeting.txt:' + (i + 1),
    });
  });
  return {
    actions,
    duplicates_removed: duplicate,
    asOf,
    draft: actions
      .map((t) => (t.owner || 'Unassigned') + ' • ' + t.task + ' • ' + (t.due || 'Date needed'))
      .join('\n'),
  };
}

module.exports = { route, checkRoster, meeting };
