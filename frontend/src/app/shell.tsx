import { ClipboardList, Activity, BarChart3, Building2, Cable, ChevronDown, FileDown, LayoutDashboard, Settings2, Stethoscope, Trophy, Wrench } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router";

import { EngineerSummary } from "../features/serviceRequests/EngineerSummary";
import { NotificationsPanel } from "../features/auth/NotificationsPanel";
import { useAuth } from "../features/auth/authContext";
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
  engineering: Stethoscope,
  monitoring: Cable,
  requests: ClipboardList,
  analytics: BarChart3,
  rating: Trophy,
  reports: FileDown,
  admin: Settings2,
};

export function AppShell() {
  const { user, isDemoMode, logout } = useAuth();
  const navigate = useNavigate();
  const [isMobileNavOpen, setIsMobileNavOpen] = useState(false);
  const [profileView, setProfileView] = useState<"actions" | "notifications" | null>(null);
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);
  const menuToggleRef = useRef<HTMLButtonElement | null>(null);
  const profileRef = useRef<HTMLDivElement>(null);
  const profileButtonRef = useRef<HTMLButtonElement>(null);
  const isProfileOpen = profileView !== null;

  const closeMobileNav = useCallback(() => {
    setIsMobileNavOpen(false);
  }, []);

  const dismissProfile = useCallback(() => {
    setProfileView(null);
    profileButtonRef.current?.focus();
  }, []);

  useEffect(() => {
    if (!isProfileOpen) return;

    function handleOutsideClick(event: PointerEvent) {
      if (event.target instanceof Node && !profileRef.current?.contains(event.target)) {
        setProfileView(null);
      }
    }

    function handleEscape(event: KeyboardEvent) {
      if (event.key === "Escape") dismissProfile();
    }

    document.addEventListener("pointerdown", handleOutsideClick);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("pointerdown", handleOutsideClick);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [dismissProfile, isProfileOpen]);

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

  const navItems = getAccessibleNavItems(user.role_code);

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
              setProfileView(null);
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

          <div className="profile-anchor" ref={profileRef}>
            <button
              ref={profileButtonRef}
              type="button"
              className="topbar-button"
              aria-expanded={isProfileOpen}
              aria-controls="profile-actions"
              onClick={() => {
                closeMobileNav();
                setProfileView(isProfileOpen ? null : "actions");
              }}
            >
              Профиль <ChevronDown size={16} aria-hidden="true" />
            </button>
            <div
              id="profile-actions"
              className={profileView === "notifications" ? "profile-menu profile-menu-wide" : "profile-menu"}
              role="group"
              aria-label="Действия профиля"
              hidden={!isProfileOpen}
            >
              <NotificationsPanel
                user={user}
                isOpen={profileView === "notifications"}
                onToggle={() => setProfileView(profileView === "notifications" ? "actions" : "notifications")}
                onClose={dismissProfile}
              />
              <NavLink className="secondary-button profile-action" to="/password" onClick={dismissProfile}>
                Пароль
              </NavLink>
              <button
                type="button"
                className="secondary-button profile-action"
                disabled={isLoggingOut}
                onClick={() => {
                  dismissProfile();
                  void handleLogout();
                }}
              >
                {isLoggingOut ? "Выход…" : "Выйти"}
              </button>
            </div>
          </div>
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
          <ul className={user.role_code === "engineer" ? "app-nav-list engineer-nav-list" : "app-nav-list"}>
            {navItems.map((item) => {
              const Icon = SECTION_ICONS[item.key];
              return (
              <li key={item.key} className={item.key === "admin" ? "nav-management" : undefined}>
                {item.key === "overview" || item.key === "analytics" ? (
                  <div className="sidebar-caption">{item.key === "overview" ? "Работа" : "Анализ"}</div>
                ) : null}
                <NavLink
                  to={item.path}
                  end={item.path === "/"}
                  className={({ isActive }) =>
                    isActive ? "app-nav-link app-nav-link-active" : "app-nav-link"
                  }
                  onClick={closeMobileNav}
                >
                  <Icon size={19} strokeWidth={1.65} aria-hidden="true" />
                  <span>{item.label}</span>
                </NavLink>
              </li>
              );
            })}
          </ul>
          {user.role_code === "engineer" && <EngineerSummary onNavigate={closeMobileNav} />}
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
