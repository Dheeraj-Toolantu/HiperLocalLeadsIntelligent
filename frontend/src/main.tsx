import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import Layout from "./components/Layout";
import { ForgotPage, LoginPage, RegisterPage, ResetPage, VerifyPage } from "./pages/Auth";
import DashboardPage from "./pages/Dashboard";
import LeadsPage from "./pages/Leads";
import SearchesPage from "./pages/Searches";
import KeywordsPage from "./pages/Keywords";
import ProfilePage from "./pages/Profile";
import SourcesPage from "./pages/Sources";
import CompliancePage, { AuditPage } from "./pages/Compliance";
import SettingsPage from "./pages/Settings";
import TuningPage from "./pages/Tuning";
import AdminPage from "./pages/Admin";
import MapPage from "./pages/MapPage";
import TendersPage from "./pages/Tenders";
import { EnquiryPage, OptOutPage } from "./pages/Public";
import "./styles.css";

function Protected() {
  const { me, loading } = useAuth();
  if (loading) return <div className="empty">Loading…</div>;
  if (!me) return <Navigate to="/login" replace />;
  return <Layout />;
}

function Home() {
  const { me } = useAuth();
  return <Navigate to={me?.tenant ? "/dashboard" : "/admin"} replace />;
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/verify/:token" element={<VerifyPage />} />
          <Route path="/forgot" element={<ForgotPage />} />
          <Route path="/reset/:token" element={<ResetPage />} />
          <Route path="/enquiry/:slug" element={<EnquiryPage />} />
          <Route path="/opt-out" element={<OptOutPage />} />
          <Route element={<Protected />}>
            <Route path="/" element={<Home />} />
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/leads" element={<LeadsPage />} />
            <Route path="/leads/:id" element={<LeadsPage />} />
            <Route path="/searches" element={<SearchesPage />} />
            <Route path="/map" element={<MapPage />} />
            <Route path="/tenders" element={<TendersPage />} />
            <Route path="/tenders/:id" element={<TendersPage />} />
            <Route path="/keywords" element={<KeywordsPage />} />
            <Route path="/profile" element={<ProfilePage />} />
            <Route path="/sources" element={<SourcesPage />} />
            <Route path="/compliance" element={<CompliancePage />} />
            <Route path="/audit" element={<AuditPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/tuning" element={<TuningPage />} />
            <Route path="/admin" element={<AdminPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  </React.StrictMode>
);
