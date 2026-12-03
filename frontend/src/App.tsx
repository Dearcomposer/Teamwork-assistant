import { BrowserRouter, Navigate, Outlet, Route, Routes } from "react-router-dom";

import { AuthProvider, useAuth } from "./auth";
import { AppContext } from "./context";
import AccountPage from "./pages/AccountPage";
import BoardPage from "./pages/BoardPage";
import ChatPage from "./pages/ChatPage";
import InsightsPage from "./pages/InsightsPage";
import InvitePage from "./pages/InvitePage";
import LoginPage from "./pages/LoginPage";
import MaterialsPage from "./pages/MaterialsPage";
import PlanPage from "./pages/PlanPage";
import ProjectLayout from "./pages/ProjectLayout";
import ProjectsPage from "./pages/ProjectsPage";

function ProtectedRoute() {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="auth-screen">
        <div className="empty-card">正在检查登录状态…</div>
      </div>
    );
  }
  if (!user) return <Navigate to="/login" replace />;
  return <Outlet />;
}

function RoutedApp() {
  const { user } = useAuth();

  return (
    <AppContext.Provider value={{ currentUser: user }}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/invite/:uid" element={<InvitePage />} />
        <Route element={<ProtectedRoute />}>
          <Route path="/" element={<ProjectsPage />} />
          <Route path="/account" element={<AccountPage />} />
          <Route path="/projects/:projectId" element={<ProjectLayout />}>
            <Route index element={<BoardPage />} />
            <Route path="plan" element={<PlanPage />} />
            <Route path="chat" element={<ChatPage />} />
            <Route path="files" element={<MaterialsPage />} />
            <Route path="insights" element={<InsightsPage />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppContext.Provider>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <RoutedApp />
      </BrowserRouter>
    </AuthProvider>
  );
}
