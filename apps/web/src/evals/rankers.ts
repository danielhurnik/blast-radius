import type { EvalRow } from '@blast-radius/api-client';

export type Ranker = EvalRow['ranker'];

export const RANKERS: Record<Ranker, string> = {
  vector: 'Meaning',
  'vector+graph': 'Meaning, then graph',
  lexical: 'Words',
  'lexical+graph': 'Words, then graph',
  hybrid: 'Words and meaning',
  'hybrid+graph': 'Words and meaning, then graph',
  random: 'Random order',
  churn: 'Most often changed first',
};
