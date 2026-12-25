import type { PathStep, RankedFile } from '@blast-radius/api-client';
import type { MapFile, Role } from './map-file';

/** For tests: what a search in the demo repository returns for "payouts in dollars are sometimes a cent short". */
export function ledgerFiles(): MapFile[] {
  const money = 'server/larkspur/money.py';
  const payouts = 'server/larkspur/services/payouts.py';
  const statements = 'server/larkspur/services/statements.py';
  return [
    entry(money, 'edit'),
    entry(payouts, 'check'),
    entry('server/larkspur/services/fx.py', 'edit'),
    entry('server/larkspur/services/batches.py', 'check'),
    entry('server/larkspur/handlers/payouts.py', 'unaffected'),
    entry('server/larkspur/store/payouts.py', 'unaffected'),
    entry('console/src/pages/PayoutsPage.tsx', 'unaffected'),
    entry('console/src/components/PayoutForm.tsx', 'unaffected'),
    entry('docs/payout-runbook.md', null),
    entry('server/migrations/003_payouts.sql', null),
    reached('dependent', [money, 'server/larkspur/services/fees.py'], 'check'),
    reached('dependent', [money, statements], 'check'),
    reached('dependent', [money, 'server/larkspur/services/transfers.py'], 'check'),
    reached('dependent', [payouts, 'server/larkspur/jobs/nightly.py'], 'unaffected'),
    reached('dependent', [payouts, 'server/larkspur/app.py']),
    reached('dependent', [money, 'server/tests/test_money.py']),
    reached('dependent', [payouts, 'server/tests/test_payouts.py']),
    reached('dependent', [money, statements, 'server/larkspur/handlers/statements.py']),
    reached('dependent', [money, 'server/larkspur/services/fees.py', 'server/larkspur/handlers/fees.py']),
    reached('dependent', [money, statements, 'server/larkspur/cli.py']),
    reached('dependency', [payouts, 'server/larkspur/errors.py']),
    reached('dependency', [payouts, 'server/larkspur/db.py']),
    reached('dependency', ['console/src/pages/PayoutsPage.tsx', 'console/src/api/payouts.ts']),
    reached('dependency', ['console/src/pages/PayoutsPage.tsx', 'console/src/api/payouts.ts', 'console/src/api/client.ts']),
  ].map((file, index) => ({ ...file, rank: index + 1, evidence: file.role ? [`E${String(index + 1).padStart(2, '0')}`] : [] }));
}

const LANGUAGES: Record<string, string> = { py: 'python', ts: 'typescript', tsx: 'tsx', md: 'markdown', sql: 'sql' };

function entry(file: string, role: Role | null): MapFile {
  return { ...ranked(file), role };
}

function reached(relation: RankedFile['relation'], chain: string[], role: Role | null = null): MapFile {
  const path = chain.map(
    (file, index): PathStep => ({ file, symbol: null, kind: 'file', line: 1, via: index === 0 ? null : 'IMPORTS' }),
  );
  return { ...ranked(chain.at(-1)!), relation, hops: chain.length - 1, found_by: ['graph'], path, role };
}

function ranked(file: string): MapFile {
  return {
    rank: 0,
    file,
    language: LANGUAGES[file.slice(file.lastIndexOf('.') + 1)] ?? 'text',
    is_test: file.includes('/tests/'),
    score: 1,
    seed_score: 1,
    graph_score: 0,
    relation: 'entry',
    hops: 0,
    found_by: ['lexical', 'vector'],
    symbols: [],
    path: [],
    role: null,
    evidence: [],
  };
}
