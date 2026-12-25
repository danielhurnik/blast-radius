import { api, ApiError, unwrap, type CreateRunRequest, type RetrieveRequest, type SignoffRequest } from '@blast-radius/api-client';
import { QueryClient, queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

/*
 * Everything the page asks the API, except for the event log of a run (see `run/use-run.ts`).
 *
 * The API runs on this computer, so an error is worth showing at once instead of retrying behind the scenes. Queries that
 * poll go on polling after an error; that is how the page comes back after the demo has restarted the API.
 */

export const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false, staleTime: 1_000 } },
});

const SECOND = 1_000;

export const useSystem = () =>
  useQuery({
    queryKey: ['system'],
    queryFn: () => unwrap(api.GET('/api/system')),
    refetchInterval: ({ state }) => (state.data?.ready && !state.error ? 10 * SECOND : 2 * SECOND),
  });

export const useDemoState = (isDemo: boolean) =>
  useQuery({ queryKey: ['demo'], queryFn: () => unwrap(api.GET('/api/demo')), refetchInterval: SECOND, enabled: isDemo });

export const useDemoTickets = () =>
  useQuery({ queryKey: ['demo', 'tickets'], queryFn: () => unwrap(api.GET('/api/demo/tickets')), staleTime: Infinity });

export const useAgentGraph = () =>
  useQuery({ queryKey: ['agent'], queryFn: () => unwrap(api.GET('/api/agent')), staleTime: Infinity });

export const useSnapshots = () =>
  useQuery({ queryKey: ['snapshots'], queryFn: () => unwrap(api.GET('/api/snapshots')), refetchInterval: 5 * SECOND });

export const useLatestIngest = () =>
  useQuery({
    queryKey: ['ingest'],
    queryFn: () => unwrap(api.GET('/api/ingests/latest')),
    refetchInterval: ({ state }) => (state.data?.status === 'running' ? SECOND : 3 * SECOND),
  });

export const useRuns = () =>
  useQuery({
    queryKey: ['runs'],
    queryFn: () => unwrap(api.GET('/api/runs', { params: { query: { limit: 20 } } })),
    refetchInterval: 5 * SECOND,
  });

export const useRunDetail = (runId: string) =>
  useQuery({
    queryKey: ['runs', runId],
    queryFn: () => unwrap(api.GET('/api/runs/{run_id}', { params: { path: { run_id: runId } } })),
  });

/** Spans appear while the run goes on, so they are read again until it has ended. */
export const useTrace = (runId: string, live: boolean) =>
  useQuery({
    queryKey: ['runs', runId, 'trace'],
    queryFn: () => unwrap(api.GET('/api/runs/{run_id}/trace', { params: { path: { run_id: runId } } })),
    refetchInterval: live && 2 * SECOND,
  });

export const useAudit = (runId?: string) =>
  useQuery({
    queryKey: ['audit', runId ?? 'all'],
    queryFn: () => unwrap(api.GET('/api/audit', { params: { query: { run_id: runId } } })),
    refetchInterval: 5 * SECOND,
  });

export const useAuditCheck = () =>
  useQuery({ queryKey: ['audit', 'check'], queryFn: () => unwrap(api.GET('/api/audit/check')), refetchInterval: 5 * SECOND });

const evals = queryOptions({ queryKey: ['evals'], queryFn: () => unwrap(api.GET('/api/evals')) });

export const useEvals = () => useQuery(evals);

/** The results are half a megabyte. Loading them when the mouse reaches the link leaves no half-empty page after the click. */
export const loadEvals = () => void queryClient.prefetchQuery(evals);

export interface Lines {
  snapshot: string;
  file: string;
  start: number;
  end?: number;
}

/** An indexed commit never changes, so neither does its source. */
export const useSource = ({ snapshot, file, start, end }: Lines) =>
  useQuery({
    queryKey: ['source', snapshot, file, start, end],
    queryFn: () => unwrap(api.GET('/api/source', { params: { query: { snapshot, file, start, end } } })),
    staleTime: Infinity,
  });

export const useNeighbours = (snapshot: string, file: string, symbol: string | null) =>
  useQuery({
    queryKey: ['neighbours', snapshot, file, symbol],
    queryFn: () => unwrap(api.GET('/api/neighbours', { params: { query: { snapshot, file, symbol: symbol ?? undefined } } })),
    staleTime: Infinity,
  });

export const useSearch = (request: RetrieveRequest | null) =>
  useQuery({
    queryKey: ['search', request],
    queryFn: () => unwrap(api.POST('/api/retrieve', { body: request! })),
    enabled: request !== null,
    staleTime: Infinity,
    placeholderData: (previous) => previous,
  });

export const useStartRun = () =>
  useChange((body: CreateRunRequest) => unwrap(api.POST('/api/runs', { body })), [['runs']]);

export const useDecide = (runId: string) =>
  useChange(
    (body: SignoffRequest) => unwrap(api.POST('/api/runs/{run_id}/signoff', { params: { path: { run_id: runId } }, body })),
    [['audit'], ['runs']],
  );

export const useCancel = (runId: string) =>
  useChange(() => unwrap(api.POST('/api/runs/{run_id}/cancel', { params: { path: { run_id: runId } }, body: {} })), [['runs']]);

export const usePurge = (runId: string) =>
  useChange(() => unwrap(api.POST('/api/runs/{run_id}/purge', { params: { path: { run_id: runId } }, body: {} })), [['runs'], ['audit']]);

export const useIndexRepository = () =>
  useChange((body: { path: string; ref: string }) => unwrap(api.POST('/api/snapshots', { body })), [['ingest'], ['snapshots']]);

export const useChooseFolder = () => useChange(() => unwrap(api.POST('/api/folder', { body: {} })), []);

export const useTakeOver = () => useChange(() => unwrap(api.POST('/api/demo/take-over', { body: {} })), [['demo']]);

/** A request that changes something, and the queries that are out of date afterwards. */
function useChange<Input, Output>(send: (input: Input) => Promise<Output>, outdated: string[][]) {
  const client = useQueryClient();
  return useMutation<Output, ApiError, Input>({
    mutationFn: send,
    onSettled: () => Promise.all(outdated.map((queryKey) => client.invalidateQueries({ queryKey }))),
  });
}

/** The sentence to show for any error. */
export const messageOf = (error: unknown): string => (error instanceof Error ? error.message : String(error));
