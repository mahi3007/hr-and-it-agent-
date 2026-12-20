import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { LandingPage } from './pages/LandingPage';
import { AuthPage } from './pages/AuthPages';
import { AssistantPage } from './pages/app/AssistantPage';
import { VoicePage } from './pages/app/VoicePage';
import { LeavePage } from './pages/app/LeavePage';
import { TicketsPage } from './pages/app/TicketsPage';
import { GuardrailDemoPage } from './pages/app/GuardrailDemoPage';
import { SystemMonitorPage } from './pages/admin/SystemMonitorPage';
import { DocumentsPage } from './pages/admin/DocumentsPage';
import { EmployeesPage } from './pages/admin/EmployeesPage';
import { AdminTicketsPage } from './pages/admin/AdminTicketsPage';
import { SecurityEvalsPage } from './pages/admin/SecurityEvalsPage';

const RequireAuth: React.FC<{ children: React.ReactElement }> = ({ children }) => {
  const { session, sessionExpired } = useAuth();
  if (!session) return <Navigate to={sessionExpired ? '/login?expired=1' : '/login'} replace />;
  return children;
};

const RequireAdmin: React.FC<{ children: React.ReactElement }> = ({ children }) => {
  const { session, isAdmin, sessionExpired } = useAuth();
  if (!session) return <Navigate to={sessionExpired ? '/admin/login?expired=1' : '/admin/login'} replace />;
  if (!isAdmin) return <Navigate to="/app/assistant" replace />;
  return children;
};

export const App: React.FC = () => {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/login" element={<AuthPage mode="login" />} />
          <Route path="/signup" element={<AuthPage mode="signup" />} />
          <Route path="/admin/login" element={<AuthPage mode="admin-login" />} />
          <Route path="/admin/accept-invite" element={<AuthPage mode="accept-invite" />} />
          <Route path="/admin/signup" element={<Navigate to="/admin/login" replace />} />

          {/* Employee Workspace (no welcome page — straight to assistant) */}
          <Route
            path="/app"
            element={
              <RequireAuth>
                <Navigate to="/app/assistant" replace />
              </RequireAuth>
            }
          />
          <Route
            path="/app/assistant"
            element={
              <RequireAuth>
                <AssistantPage />
              </RequireAuth>
            }
          />
          <Route
            path="/app/voice"
            element={
              <RequireAuth>
                <VoicePage />
              </RequireAuth>
            }
          />
          <Route
            path="/app/leave"
            element={
              <RequireAuth>
                <LeavePage />
              </RequireAuth>
            }
          />
          <Route
            path="/app/tickets"
            element={
              <RequireAuth>
                <TicketsPage />
              </RequireAuth>
            }
          />
          <Route
            path="/app/guardrails"
            element={
              <RequireAuth>
                <GuardrailDemoPage />
              </RequireAuth>
            }
          />

          {/* Admin Portal */}
          <Route
            path="/admin"
            element={
              <RequireAdmin>
                <Navigate to="/admin/monitor" replace />
              </RequireAdmin>
            }
          />
          <Route
            path="/admin/monitor"
            element={
              <RequireAdmin>
                <SystemMonitorPage />
              </RequireAdmin>
            }
          />
          <Route
            path="/admin/documents"
            element={
              <RequireAdmin>
                <DocumentsPage />
              </RequireAdmin>
            }
          />
          <Route
            path="/admin/employees"
            element={
              <RequireAdmin>
                <EmployeesPage />
              </RequireAdmin>
            }
          />
          <Route
            path="/admin/tickets"
            element={
              <RequireAdmin>
                <AdminTicketsPage />
              </RequireAdmin>
            }
          />
          <Route
            path="/admin/evals"
            element={
              <RequireAdmin>
                <SecurityEvalsPage />
              </RequireAdmin>
            }
          />

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
};

export default App;
