import { Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";

import { useAuth } from "./auth/AuthContext";
import Applications from "./pages/Applications";
import JobPool from "./pages/JobPool";
import Login from "./pages/Login";
import PrintResume from "./pages/PrintResume";
import Register from "./pages/Register";
import ResumeEditor from "./pages/ResumeEditor";
import ResumeList from "./pages/ResumeList";
import Settings from "./pages/Settings";

function ProtectedRoute() {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center text-muted">
        加载中…
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  return <Outlet />;
}

export default function App() {
  const location = useLocation();

  return (
    <div key={location.pathname} className="jp-route">
      <Routes location={location}>
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Register />} />
        <Route path="/print/resume/:id" element={<PrintResume />} />
        <Route element={<ProtectedRoute />}>
          <Route path="/" element={<ResumeList />} />
          <Route path="/jobs" element={<JobPool />} />
          <Route path="/applications" element={<Applications />} />
          <Route path="/resumes/:id" element={<ResumeEditor />} />
          <Route path="/settings" element={<Settings />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </div>
  );
}
