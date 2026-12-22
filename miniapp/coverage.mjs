import { readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { relative } from 'node:path';
import coverage from 'istanbul-lib-coverage';
import maps from 'istanbul-lib-source-maps';

const read = file => JSON.parse(readFileSync(file, 'utf8'));
const unit = coverage.createCoverageMap(read('../reports/miniapp/coverage-final.json'));
const browser = coverage.createCoverageMap({});
const directory = 'test-results/coverage';
for (const file of readdirSync(directory).filter(name => name.endsWith('.json'))) {
  browser.merge(read(directory + '/' + file));
}
const original = await maps.createSourceMapStore().transformCoverage(browser);

// Keep Vitest's executable lines, including files never opened in the browser.
function linesByFile(map) {
  return new Map(map.files().map(file => [
    relative(process.cwd(), file), map.fileCoverageFor(file).getLineCoverage(),
  ]));
}
const hits = linesByFile(original);
const files = {};
let total = 0, unitHits = 0, browserHits = 0, combined = 0;
for (const [file, lines] of linesByFile(unit)) {
  const page = hits.get(file) ?? {};
  const missing = [];
  for (const [line, count] of Object.entries(lines)) {
    total++;
    if (count) unitHits++;
    if (page[line]) browserHits++;
    if (count || page[line]) combined++;
    else missing.push(Number(line));
  }
  files[file] = { total: Object.keys(lines).length, missing };
}
if (!browserHits) throw new Error('No browser hits mapped to source lines');
writeFileSync('test-results/combined.json', JSON.stringify({ total, unitHits, browserHits, combined, files }, null, 2));
console.log('## Mini App · Line coverage\n');
console.log('| Suite | Covered lines | Coverage |\n|---|---:|---:|');
for (const [suite, count] of [['Vitest', unitHits], ['Playwright', browserHits], ['**Combined**', combined]]) {
  console.log(`| ${suite} | ${count} / ${total} | ${(Math.floor(10000 * count / total) / 100).toFixed(2)}% |`);
}
