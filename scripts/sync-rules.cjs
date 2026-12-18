// Keep the JSON exports directly importable in n8n. Only replace the shared
// business functions, leaving the canvas, expressions and n8n adapter code intact.
const fs = require('node:fs');
const path = require('node:path');
const rules = require('../src/operations.cjs');

const targets = {
  'Apply routing rules': rules.route,
  'Prepare the case': rules.route,
  'Reconcile three counts': rules.checkRoster,
  'Identify explicit commitments': rules.meeting,
};

function sync({ check = false } = {}) {
  const directory = path.join(__dirname, '..', 'workflows');
  let updated = 0;
  let matched = 0;
  for (const file of fs.readdirSync(directory).filter((name) => name.endsWith('.json'))) {
    const target = path.join(directory, file);
    const workflow = JSON.parse(fs.readFileSync(target, 'utf8'));
    let changed = false;
    for (const node of workflow.nodes) {
      const fn = targets[node.name];
      if (!fn) continue;
      matched++;
      const source = node.parameters.jsCode;
      const end = source.indexOf('\n}\n');
      if (end < 0 || !source.startsWith('function ' + fn.name + '(')) {
        throw Error('Expected the shared rule at the top of ' + node.name);
      }
      const next = fn.toString().replaceAll('\r\n', '\n') + source.slice(end + 2);
      if (next === source) continue;
      if (check) throw Error('Run node scripts/sync-rules.cjs to update ' + file);
      node.parameters.jsCode = next;
      changed = true;
    }
    if (changed) {
      fs.writeFileSync(target, JSON.stringify(workflow, null, 2) + '\n');
      updated++;
    }
  }
  return { matched, updated };
}

if (require.main === module) console.log(sync({ check: process.argv.includes('--check') }));
module.exports = sync;
