import React from 'react';
import { Link, NavLink, useNavigate } from 'react-router-dom';
import {
  Activity,
  ArrowRight,
  Bell,
  BookOpen,
  CalendarDays,
  FileText,
  Lock,
  LogOut,
  MessageSquare,
  Mic,
  Plus,
  ShieldCheck,
  Ticket,
  Users,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';

interface WorkspaceLayoutProps {
  variant: 'employee' | 'admin';
  title: string;
  subtitle: string;
  onPrimaryAction?: () => void;
  primaryActionLabel?: string;
  headerRight?: React.ReactNode;
  rightPanel?: React.ReactNode;
  children: React.ReactNode;
  bodyClassName?: string;
}

const EMPLOYEE_NAV = [
  { to: '/app/assistant', label: 'Assistant', icon: MessageSquare },
  { to: '/app/voice', label: 'Voice', icon: Mic },
  { to: '/app/leave', label: 'My leave', icon: CalendarDays },
  { to: '/app/tickets', label: 'Tickets', icon: Ticket },
  { to: '/app/guardrails', label: 'Guardrail demo', icon: BookOpen },
];

const ADMIN_NAV = [
  { to: '/admin/monitor', label: 'System monitor', icon: Activity },
  { to: '/admin/documents', label: 'Documents (RAG)', icon: FileText },
  { to: '/admin/employees', label: 'Employees (MCP)', icon: Users },
  { to: '/admin/tickets', label: 'Admin tickets', icon: Ticket },
  { to: '/admin/evals', label: 'Security & evals', icon: ShieldCheck },
];

function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return 'AL';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export const WorkspaceLayout: React.FC<WorkspaceLayoutProps> = ({
  variant,
  title,
  subtitle,
  onPrimaryAction,
  primaryActionLabel,
  headerRight,
  rightPanel,
  children,
  bodyClassName = '',
}) => {
  const { session, isAdmin, logout } = useAuth();
  const navigate = useNavigate();

  const handleLogout = async () => {
    await logout();
    navigate(variant === 'admin' ? '/admin/login' : '/login', { replace: true });
  };

  const roleLabel = session?.roles?.includes('hr_admin')
    ? 'HR Admin'
    : session?.roles?.includes('it_admin')
      ? 'IT Admin'
      : session?.department || 'Employee';

  const navItems = variant === 'admin' ? ADMIN_NAV : EMPLOYEE_NAV;
  const actionLabel =
    primaryActionLabel || (variant === 'admin' ? 'Upload document' : 'New conversation');

  return (
    <div className="min-h-screen h-screen flex bg-[#f6f6fa] text-[#0b0b10] overflow-hidden">
      {/* Dark fixed sidebar matching Ally mockups */}
      <aside className="w-[244px] shrink-0 bg-[#0c0c10] text-white flex flex-col border-r border-white/5 select-none">
        {/* Brand */}
        <div className="px-5 pt-5 pb-4">
          <Link to="/" className="flex items-center gap-3 group">
            <span className="w-9 h-9 rounded-xl bg-gradient-to-br from-[#34d399] to-[#10b981] flex items-center justify-center shadow-[0_6px_18px_rgba(16,185,129,0.32)]">
              <ShieldCheck className="w-5 h-5 text-[#062e20]" strokeWidth={2.4} />
            </span>
            <span className="font-extrabold text-[19px] tracking-[-0.03em] leading-none">
              {variant === 'admin' ? 'Ally Admin' : 'Ally'}
            </span>
          </Link>
        </div>

        {/* Action Button */}
        <div className="px-4 pb-5">
          <button
            type="button"
            onClick={
              onPrimaryAction ||
              (() =>
                navigate(variant === 'admin' ? '/admin/documents' : '/app/assistant', {
                  state: { reset: Date.now() },
                }))
            }
            className="w-full h-10 rounded-xl border border-[#c80f72]/70 bg-[#18101a] hover:bg-[#231424] text-white text-[13px] font-semibold flex items-center justify-center gap-2 transition-colors"
          >
            <Plus className="w-4 h-4 text-[#f472b6]" />
            <span>{actionLabel}</span>
          </button>
        </div>

        {/* Nav Sections */}
        <nav className="flex-1 overflow-y-auto px-3 space-y-6">
          <div>
            <div className="px-3 mb-2 text-[10px] font-bold tracking-[0.14em] uppercase text-[#34d399]">
              {variant === 'admin' ? 'Admin Portal' : 'Workspace'}
            </div>
            <div className="space-y-1">
              {navItems.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    className={({ isActive }) =>
                      `flex items-center gap-3 px-3 py-2.5 rounded-xl text-[13.5px] font-medium transition-colors ${
                        isActive
                          ? 'bg-[#1a1a23] text-white shadow-inner'
                          : 'text-[#a1a1b2] hover:text-white hover:bg-white/5'
                      }`
                    }
                  >
                    {({ isActive }) => (
                      <>
                        <Icon
                          className={`w-4 h-4 ${isActive ? 'text-[#34d399]' : 'text-[#7c7c8d]'}`}
                        />
                        <span>{item.label}</span>
                      </>
                    )}
                  </NavLink>
                );
              })}
            </div>
          </div>

          {variant === 'employee' && isAdmin && (
            <div>
              <div className="px-3 mb-2 text-[10px] font-bold tracking-[0.14em] uppercase text-[#34d399]">
                Admin
              </div>
              <Link
                to="/admin/evals"
                className="flex items-center gap-3 px-3 py-2.5 rounded-xl text-[13.5px] font-medium text-[#a1a1b2] hover:text-white hover:bg-white/5 transition-colors"
              >
                <ShieldCheck className="w-4 h-4 text-[#7c7c8d]" />
                <span>Security &amp; evals</span>
              </Link>
              <Link
                to="/admin/monitor"
                className="flex items-center gap-3 px-3 py-2.5 rounded-xl text-[13.5px] font-medium text-[#a1a1b2] hover:text-white hover:bg-white/5 transition-colors"
              >
                <Activity className="w-4 h-4 text-[#7c7c8d]" />
                <span>System monitor</span>
              </Link>
            </div>
          )}
        </nav>

        {/* Bottom Switch + Profile */}
        <div className="p-3 border-t border-white/10 space-y-2">
          {variant === 'admin' && (
            <Link
              to="/app/assistant"
              className="flex items-center justify-between px-3 py-2 rounded-xl text-[12.5px] font-medium text-[#a1a1b2] hover:text-white hover:bg-white/5 transition-colors"
            >
              <span>Employee workspace</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </Link>
          )}
          <div className="flex items-center gap-3 px-2.5 py-2.5 rounded-2xl bg-[#14141b]">
            <div className="w-9 h-9 rounded-full bg-gradient-to-br from-[#34d399] to-[#10b981] text-[#052e20] font-bold text-xs flex items-center justify-center shrink-0">
              {initialsOf(session?.name || 'User')}
            </div>
            <div className="min-w-0 flex-1">
              <div className="text-[13px] font-semibold truncate text-white">
                {session?.name || 'Employee'}
              </div>
              <div className="text-[11px] text-[#9898a8] truncate">
                {session?.employee_id || 'E000'} · {roleLabel}
              </div>
            </div>
            <button
              type="button"
              onClick={handleLogout}
              title="Sign out"
              className="p-1.5 rounded-lg text-[#9898a8] hover:text-white hover:bg-white/10 transition-colors"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 min-w-0 flex flex-col bg-white overflow-hidden">
        {/* Top Header */}
        <header className="shrink-0 h-[74px] px-7 border-b border-[#ececf3] flex items-center justify-between bg-white">
          <div className="min-w-0">
            <h1 className="text-[22px] font-extrabold tracking-[-0.03em] leading-tight text-[#0b0b10] truncate">
              {title}
            </h1>
            <p className="text-[12.5px] text-[#6d6d7c] truncate">{subtitle}</p>
          </div>
          <div className="flex items-center gap-2.5 shrink-0">
            {headerRight || (
              <div className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-[#fdf2f8] border border-[#f5d0e6] text-[12px] font-semibold text-[#b80c68]">
                <Lock className="w-3.5 h-3.5" />
                <span>
                  {variant === 'admin' ? 'HR & IT Admin · SSO' : 'Identity verified · SSO'}
                </span>
              </div>
            )}
            <button
              type="button"
              title="Security status verified"
              className="w-9 h-9 rounded-xl border border-[#ececf3] flex items-center justify-center text-[#5d5d6b] hover:bg-[#f6f6fa] transition-colors"
            >
              <Bell className="w-4 h-4" />
            </button>
          </div>
        </header>

        {/* Scrollable Body */}
        <main className={`flex-1 overflow-y-auto ${bodyClassName}`}>{children}</main>
      </div>

      {/* Optional Right Inspector Panel */}
      {rightPanel && (
        <aside className="hidden lg:flex w-[320px] xl:w-[340px] shrink-0 bg-[#fbfbfd] border-l border-[#ececf3] flex-col overflow-y-auto">
          {rightPanel}
        </aside>
      )}
    </div>
  );
};
