import { Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { Layout } from "./components";
import { useSession } from "./hooks/useSession";
import { AccountDetailPage } from "./pages/AccountDetailPage";
import { AccountsPage } from "./pages/AccountsPage";
import { ActivityPage } from "./pages/ActivityPage";
import { FeesPage } from "./pages/FeesPage";
import { JournalPage } from "./pages/JournalPage";
import { LoginPage } from "./pages/LoginPage";
import { PayoutBatchesPage } from "./pages/PayoutBatchesPage";
import { PayoutsPage } from "./pages/PayoutsPage";
import { ReconciliationPage } from "./pages/ReconciliationPage";
import { StatementsPage } from "./pages/StatementsPage";
import { TransfersPage } from "./pages/TransfersPage";
import { UsersPage } from "./pages/UsersPage";
import { WebhooksPage } from "./pages/WebhooksPage";

function SignedIn() {
  const { user, ready } = useSession();
  const location = useLocation();
  if (!ready) return null;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return <Outlet />;
}

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<SignedIn />}>
        <Route element={<Layout />}>
          <Route index element={<AccountsPage />} />
          <Route path="/accounts" element={<AccountsPage />} />
          <Route path="/accounts/:id" element={<AccountDetailPage />} />
          <Route path="/journal" element={<JournalPage />} />
          <Route path="/transfers" element={<TransfersPage />} />
          <Route path="/payouts" element={<PayoutsPage />} />
          <Route path="/batches" element={<PayoutBatchesPage />} />
          <Route path="/statements" element={<StatementsPage />} />
          <Route path="/reconciliation" element={<ReconciliationPage />} />
          <Route path="/fees" element={<FeesPage />} />
          <Route path="/webhooks" element={<WebhooksPage />} />
          <Route path="/users" element={<UsersPage />} />
          <Route path="/activity" element={<ActivityPage />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
