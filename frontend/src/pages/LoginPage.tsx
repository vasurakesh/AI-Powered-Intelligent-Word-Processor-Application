import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { errorMessage } from "../api/client";
import { useAuth } from "../context/AuthContext";

export default function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const from = (location.state as { from?: string } | null)?.from || "/";
  if (user) return <Navigate to={from} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await login(username.trim(), password);
      navigate(from, { replace: true });
    } catch (err) {
      setError(errorMessage(err, "Sign in failed."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-page d-flex align-items-center justify-content-center">
      <div className="card shadow-sm login-card">
        <div className="card-body p-4">
          <div className="text-center mb-4">
            <img src="/favicon.svg" width={56} height={56} alt="" />
            <h1 className="h4 mt-2 mb-0">Word<span className="text-warning">AI</span></h1>
            <div className="text-body-secondary small">Intelligent word processor</div>
          </div>
          <form onSubmit={submit} noValidate>
            <div className="mb-3">
              <label htmlFor="username" className="form-label small">Username</label>
              <input id="username" className="form-control" autoComplete="username" autoFocus value={username}
                onChange={(e) => setUsername(e.target.value)} required />
            </div>
            <div className="mb-3">
              <label htmlFor="password" className="form-label small">Password</label>
              <input id="password" type="password" className="form-control" autoComplete="current-password" value={password}
                onChange={(e) => setPassword(e.target.value)} required />
            </div>
            {error && <div className="alert alert-danger py-2 small" role="alert">{error}</div>}
            <button className="btn btn-primary w-100" type="submit" disabled={busy || !username || !password}>
              {busy ? <span className="spinner-border spinner-border-sm me-2" /> : <i className="bi bi-box-arrow-in-right me-2" />}Sign in
            </button>
          </form>
          <div className="text-center small text-body-secondary mt-4"><i className="bi bi-shield-lock me-1" />Runs entirely on your private network.</div>
        </div>
      </div>
    </div>
  );
}
