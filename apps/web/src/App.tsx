import { Notice } from '@blast-radius/ui';
import { QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Link, Outlet, Route, Routes } from 'react-router';
import { queryClient } from './api/queries';
import { AuditScreen } from './audit/AuditScreen';
import { EvalsScreen } from './evals/EvalsScreen';
import { RunScreen } from './run/RunScreen';
import { AutopilotBand } from './shell/AutopilotBand';
import { TopStrip } from './shell/TopStrip';
import { StartScreen } from './start/StartScreen';

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter basename={import.meta.env.BASE_URL}>
        <Routes>
          <Route element={<Shell />}>
            <Route index element={<StartScreen />} />
            <Route path="runs/:id" element={<RunScreen />} />
            <Route path="evals" element={<EvalsScreen />} />
            <Route path="audit" element={<AuditScreen />} />
            <Route path="*" element={<Nowhere />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}

/** On a wide screen the page is exactly as high as the window and its columns scroll. Otherwise it is an ordinary page. */
function Shell() {
  return (
    <div className="flex min-h-dvh flex-col wide:h-dvh">
      <TopStrip />
      <AutopilotBand />
      <main className="flex min-h-0 flex-1 flex-col">
        <Outlet />
      </main>
    </div>
  );
}

function Nowhere() {
  return (
    <div className="p-8">
      <Notice title="There is nothing at this address">
        <Link to="/" className="underline">
          Back to the start
        </Link>
      </Notice>
    </div>
  );
}
