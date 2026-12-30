import { NavLink } from "react-router-dom";
import {
  Activity,
  FlaskConical,
  ListChecks,
  Moon,
  Shield,
  Sun,
} from "lucide-react";
import { useTheme } from "../context/ThemeContext";
import { USE_SESSION_MODEL } from "../api/client";

const NAV_ITEMS = [
  { to: "/", label: "Tổng quan", icon: Activity, end: true },
  { to: "/playground", label: "Test gửi ticket", icon: FlaskConical, end: false },
  { to: "/traces", label: "Kết quả chạy", icon: ListChecks, end: false },
];

export function Layout({ children }: { children: React.ReactNode }) {
  const { theme, toggleTheme } = useTheme();

  return (
    <div className="min-h-screen flex flex-col md:flex-row">
      {/* Sidebar desktop */}
      <aside
        className="hidden md:flex md:flex-col md:w-60 md:sticky md:top-0 md:h-screen md:overflow-y-auto shrink-0 border-r p-4 gap-6"
        style={{ backgroundColor: "var(--surface)", borderColor: "var(--border)" }}
      >
        <div className="flex items-center gap-2.5 px-2">
          <span
            className="w-9 h-9 rounded-lg flex items-center justify-center shrink-0"
            style={{ backgroundColor: "var(--primary)", color: "var(--primary-fg)" }}
          >
            <Shield size={18} />
          </span>
          <div className="min-w-0">
            <div className="text-sm font-bold leading-snug">Guardrails Ablation Study</div>
          </div>
        </div>

        <nav className="flex flex-col gap-1" aria-label="Điều hướng chính">
          {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className="flex items-center gap-2.5 px-3 min-h-[42px] rounded-lg text-sm font-medium transition-colors"
              style={({ isActive }) => ({
                backgroundColor: isActive ? "var(--primary-soft)" : "transparent",
                color: isActive ? "var(--primary)" : "var(--text)",
              })}
            >
              <Icon size={17} />
              {label}
            </NavLink>
          ))}
        </nav>

        <div className="mt-auto pt-4 border-t flex flex-col gap-3" style={{ borderColor: "var(--border)" }}>
          {USE_SESSION_MODEL && (
            <div
              className="text-xs font-semibold px-3 py-2 rounded-lg text-center"
              style={{ backgroundColor: "var(--warn-soft)", color: "var(--warn)" }}
            >
              Phiên cục bộ
            </div>
          )}
          <button
            type="button"
            onClick={toggleTheme}
            className="btn btn-secondary w-full"
            aria-label="Chuyển giao diện sáng tối"
          >
            {theme === "dark" ? <Moon size={16} /> : <Sun size={16} />}
            {theme === "dark" ? "Tối" : "Sáng"}
          </button>
        </div>
      </aside>

      {/* Topbar mobile */}
      <header
        className="md:hidden sticky top-0 z-20 border-b px-3 py-2 flex items-center justify-between gap-2"
        style={{ backgroundColor: "var(--surface)", borderColor: "var(--border)" }}
      >
        <div className="flex items-center gap-2">
          <span
            className="w-8 h-8 rounded-lg flex items-center justify-center"
            style={{ backgroundColor: "var(--primary)", color: "var(--primary-fg)" }}
          >
            <Shield size={16} />
          </span>
          <span className="text-sm font-bold truncate">Guardrails Ablation Study</span>
          {USE_SESSION_MODEL && (
            <span
              className="text-[11px] font-semibold px-2 py-0.5 rounded-full"
              style={{ backgroundColor: "var(--warn-soft)", color: "var(--warn)" }}
            >
              Cục bộ
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={toggleTheme}
          className="btn btn-secondary !px-3"
          aria-label="Chuyển giao diện sáng tối"
        >
          {theme === "dark" ? <Moon size={16} /> : <Sun size={16} />}
        </button>
      </header>

      <nav
        className="md:hidden flex border-b px-2 py-1.5 gap-1 overflow-x-auto"
        style={{ backgroundColor: "var(--surface)", borderColor: "var(--border)" }}
        aria-label="Điều hướng di động"
      >
        {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className="flex items-center gap-1.5 px-3 min-h-[40px] rounded-lg text-sm font-medium whitespace-nowrap"
            style={({ isActive }) => ({
              backgroundColor: isActive ? "var(--primary-soft)" : "transparent",
              color: isActive ? "var(--primary)" : "var(--text)",
            })}
          >
            <Icon size={15} />
            {label}
          </NavLink>
        ))}
      </nav>

      {/* Main content */}
      <main className="flex-1 min-w-0 p-4 md:p-6 max-w-7xl w-full mx-auto">
        {children}
      </main>
    </div>
  );
}
