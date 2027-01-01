// ExplorePage uses the submitted query and the current /categories response.
import { readFileSync } from 'node:fs';
import { planSearch } from '../../frontend/src/data/search.ts';

const { queries, names } = JSON.parse(readFileSync(0, 'utf8'));
const plans = queries.map(q => planSearch(q.trim(), names, true).map(step => step.search));
process.stdout.write(JSON.stringify(plans));
