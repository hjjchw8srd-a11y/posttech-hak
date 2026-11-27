import { Activity, BarChart3, Building2, ChevronRight, FileDown, LayoutDashboard, Settings2, Trophy, Wrench } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router";

import { NotificationsPanel } from "../features/auth/NotificationsPanel";
import { useAuth } from "../features/auth/authContext";
import { mlDemoEnabled } from "../features/mlDemo/mode";
import {
  formatUserScopeSummary,
  getAccessibleNavItems,
  getRoleLabel,
} from "../shared/lib/roles";
import { DemoBanner } from "../shared/ui/DemoBanner";
import { PostBrand } from "../shared/ui/PostBrand";

const SECTION_ICONS = {
  overview: LayoutDashboard,
  branches: Building2,
  readings: Activity,
  maintenance: Wrench,
  analytics: BarChart3,
  rating: Trophy,
  reports: FileDown,
  admin: Settings2,
};

export function AppShell() {
  const { user, isDemoMode, logout } = useAuth();
  const navigate = useNavigate();
  const [isMobileNavOpen, setIsMobileNavOpen] = useState(false);
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);
  const menuToggleRef = useRef<HTMLButtonElement | null>(null);

  const closeMobileNav = useCallback(() => {
    setIsMobileNavOpen(false);
  }, []);

  useEffect(() => {
    if (!isMobileNavOpen) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setIsMobileNavOpen(false);
        menuToggleRef.current?.focus();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [isMobileNavOpen]);

  const handleLogout = useCallback(async () => {
    setLogoutError(null);
    setIsLoggingOut(true);
    try {
      await logout();
      navigate("/login", { replace: true });
    } catch (error) {
      setLogoutError(
        error instanceof Error
          ? error.message
          : "Не удалось завершить текущую сессию. Повторите попытку.",
      );
    } finally {
      setIsLoggingOut(false);
    }
  }, [logout, navigate]);

  if (!user) {
    return null;
  }

  const navItems = [
    ...getAccessibleNavItems(user.role_code).map((item) => ({
      path: item.path, label: item.label, Icon: SECTION_ICONS[item.key],
    })),
    ...(mlDemoEnabled ? [
      { path: "/ml-demo/branches", label: "ML-реестр", Icon: Building2 },
      { path: "/ml-demo/leaderboard", label: "ML-лидерборд", Icon: Trophy },
    ] : []),
  ];

  return (
    <div className="app-frame">
      <a className="skip-link" href="#main-content">
        Перейти к основному содержимому
      </a>

      <header className="app-topbar">
        <div className="topbar-brand-group">
          <button
            ref={menuToggleRef}
            type="button"
            className="menu-toggle-button"
            aria-expanded={isMobileNavOpen}
            aria-controls="primary-navigation"
            aria-label={isMobileNavOpen ? "Закрыть меню навигации" : "Открыть меню навигации"}
            onClick={() => {
              setIsMobileNavOpen((current) => !current);
            }}
          >
            Меню
          </button>
          <PostBrand />
        </div>

        <div className="topbar-actions">
          <div className="user-chip">
            <span className="user-chip-name">{user.display_name}</span>
            <span className="user-chip-meta">
              {getRoleLabel(user.role_code)} · {formatUserScopeSummary(user)}
            </span>
          </div>

          <NotificationsPanel user={user} />

          <button
            type="button"
            className="topbar-button"
            disabled={isLoggingOut}
            onClick={() => {
              void handleLogout();
            }}
          >
            {isLoggingOut ? "Выход…" : "Выйти"}
          </button>
        </div>
      </header>

      <DemoBanner isDemo={isDemoMode} />

      <div className="app-workspace">
        <div
          className={
            isMobileNavOpen ? "drawer-backdrop drawer-backdrop-open" : "drawer-backdrop"
          }
          aria-hidden="true"
          onClick={closeMobileNav}
        />

        <nav
          id="primary-navigation"
          aria-label="Основная навигация"
          className={isMobileNavOpen ? "app-sidebar app-sidebar-open" : "app-sidebar"}
        >
          <div className="sidebar-caption">Рабочее пространство</div>
          <ul className="app-nav-list">
            {navItems.map(({ path, label, Icon }) => (
              <li key={path}>
                <NavLink
                  to={path}
                  end={path === "/"}
                  className={({ isActive }) =>
                    isActive ? "app-nav-link app-nav-link-active" : "app-nav-link"
                  }
                  onClick={closeMobileNav}
                >
                  <Icon size={19} strokeWidth={1.65} aria-hidden="true" />
                  <span>{label}</span>
                  <ChevronRight className="nav-chevron" size={15} aria-hidden="true" />
                </NavLink>
              </li>
            ))}
          </ul>
          <div className="sidebar-footer">
            <span className="local-status-dot" aria-hidden="true" />
            <div><strong>Локальный контур</strong><span>Энергия под контролем</span></div>
          </div>
        </nav>

        <main id="main-content" className="app-main" tabIndex={-1}>
          <div className="app-main-container">
            {logoutError ? (
              <div className="alert-box alert-danger" role="alert">
                <span>{logoutError}</span>
                <div className="state-actions">
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={isLoggingOut}
                    onClick={() => {
                      void handleLogout();
                    }}
                  >
                    Повторить выход
                  </button>
                </div>
              </div>
            ) : null}
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
