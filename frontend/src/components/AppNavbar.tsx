import { Link, NavLink, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { Dropdown } from "./Dropdown";

export function Logo({ compact }: { compact?: boolean }) {
  return (
    <Link to="/" className="d-flex align-items-center gap-2 text-decoration-none app-logo" title="Home">
      <img src="/favicon.svg" width={28} height={28} alt="" />
      {!compact && <span className="fw-semibold">Word<span className="text-warning">AI</span></span>}
    </Link>
  );
}

export function UserMenu() {
  const { user, logout, updateSettings } = useAuth();
  const navigate = useNavigate();
  if (!user) return null;
  const dark = document.documentElement.getAttribute("data-bs-theme") === "dark";
  return (
    <Dropdown align="end" testId="user-menu" title="Account" buttonClass="btn btn-sm btn-link text-reset text-decoration-none d-flex align-items-center gap-1"
      label={<><span className="avatar">{user.full_display_name.slice(0, 1).toUpperCase()}</span>
        <span className="d-none d-md-inline small">{user.full_display_name}</span></>}>
      {(close) => (<>
        <div className="dropdown-header small">{user.username} · {user.role === "administrator" ? "Administrator" : "User"}</div>
        <button className="dropdown-item" onClick={() => { close(); navigate("/profile"); }}><i className="bi bi-person me-2" />Profile &amp; preferences</button>
        <button className="dropdown-item" onClick={() => { close(); void updateSettings({ theme: dark ? "light" : "dark" }); }}>
          <i className={`bi bi-${dark ? "sun" : "moon-stars"} me-2`} />{dark ? "Light mode" : "Dark mode"}</button>
        {user.is_administrator && <button className="dropdown-item" onClick={() => { close(); navigate("/admin"); }}><i className="bi bi-gear me-2" />Administration</button>}
        <hr className="dropdown-divider" />
        <button className="dropdown-item text-danger" onClick={async () => { close(); await logout(); navigate("/login"); }}>
          <i className="bi bi-box-arrow-right me-2" />Sign out</button>
      </>)}
    </Dropdown>
  );
}

export function AppNavbar() {
  const { user } = useAuth();
  return (
    <nav className="navbar navbar-expand app-navbar border-bottom px-3">
      <Logo />
      <ul className="navbar-nav ms-4 me-auto small">
        <li className="nav-item"><NavLink to="/" end className="nav-link">Documents</NavLink></li>
        {user?.is_administrator && <li className="nav-item"><NavLink to="/admin" className="nav-link">Administration</NavLink></li>}
      </ul>
      <UserMenu />
    </nav>
  );
}
