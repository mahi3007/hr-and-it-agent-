import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { AllyRobotCanvas } from '../components/AllyRobotCanvas';
import { useAuth } from '../context/AuthContext';
import { api } from '../lib/api';

type AuthMode = 'login' | 'signup' | 'admin-login' | 'accept-invite';

export const AuthPage: React.FC<{ mode: AuthMode }> = ({ mode }) => {
  const nav = useNavigate();
  const [searchParams] = useSearchParams();
  const { setSession } = useAuth();
  const [shy, setShy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [name, setName] = useState('');
  const [identifier, setIdentifier] = useState('');
  const [email, setEmail] = useState('');
  const [department, setDepartment] = useState<'ENG' | 'HR' | 'IT'>('ENG');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');

  // One-time admin invite state
  const inviteToken = searchParams.get('token') || '';
  const isExpiredRedirect = searchParams.get('expired') === '1';
  const [inviteInfo, setInviteInfo] = useState<{
    email: string;
    role: 'hr_admin' | 'it_admin';
    expires_at: string;
  } | null>(null);
  const [inviteChecking, setInviteChecking] = useState(false);

  const isAdminMode = mode === 'admin-login' || mode === 'accept-invite';
  const isSignupMode = mode === 'signup' || mode === 'accept-invite';

  // Always start empty and clear fields when switching between auth pages
  useEffect(() => {
    setError(null);
    setName('');
    setIdentifier('');
    setEmail('');
    setPassword('');
    setConfirmPassword('');
    setShy(false);
    setInviteInfo(null);
  }, [mode]);

  // Verify the single-use invite token on /admin/accept-invite
  useEffect(() => {
    if (mode !== 'accept-invite') return;
    if (!inviteToken) {
      setError('Missing admin invite token. Ask an existing administrator for a new invite link.');
      return;
    }
    setInviteChecking(true);
    setError(null);
    api
      .verifyAdminInvite(inviteToken)
      .then((info) => {
        setInviteInfo(info);
        setEmail(info.email);
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : 'Invalid or expired admin invite link.');
      })
      .finally(() => setInviteChecking(false));
  }, [mode, inviteToken]);

  const bigTitle =
    mode === 'login'
      ? ['HELLO', 'AGAIN.']
      : mode === 'signup'
        ? ['LET’S', 'BEGIN.']
        : mode === 'admin-login'
          ? ['ADMIN', 'ACCESS.']
          : ['WELCOME', 'ADMIN.'];

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (isSignupMode && password !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    setBusy(true);
    try {
      if (mode === 'login' || mode === 'admin-login') {
        const s = await api.login(identifier.trim(), password);
        const hasAdmin = s.roles.some((r) => r === 'hr_admin' || r === 'it_admin');
        if (mode === 'admin-login' && !hasAdmin) {
          throw new Error('This account does not have HR Admin or IT Admin permissions.');
        }
        setSession(s);
        nav(mode === 'admin-login' ? '/admin/monitor' : '/app/assistant', { replace: true });
      } else if (mode === 'signup') {
        const s = await api.signup({
          name: name.trim(),
          work_email: email.trim(),
          department_id: department,
          password,
        });
        setSession(s);
        nav('/app/assistant', { replace: true });
      } else {
        const s = await api.acceptAdminInvite({
          token: inviteToken,
          name: name.trim(),
          password,
        });
        setSession(s);
        nav('/admin/monitor', { replace: true });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="relative min-h-screen bg-[#eeeef4] text-[#0b0b10] overflow-x-hidden">
      <AllyRobotCanvas pose={{ x: 2.55, y: -0.95, scale: 0.76, rotY: -0.22 }} shy={shy} />

      <nav className="fixed z-[60] top-4 left-0 right-0 flex items-center justify-between px-5 md:px-9">
        <Link to="/" className="flex items-center gap-2.5 font-extrabold text-[21px] tracking-tight">
          <span className="w-[26px] h-[26px] rounded-[8px] bg-[#e5389e] block rotate-12" />
          Ally
        </Link>
        <div className="flex items-center gap-4 text-sm font-medium">
          <Link to="/" className="text-[#5d5d6b] hover:text-[#0b0b10]">
            Home
          </Link>
          <Link to={isAdminMode ? '/login' : '/admin/login'} className="hover:text-[#e5389e]">
            {isAdminMode ? 'Employee Login' : 'Admin Login'}
          </Link>
        </div>
      </nav>

      <main className="relative z-[3] min-h-screen grid grid-cols-1 md:grid-cols-[minmax(320px,460px)_1fr] items-center px-5 md:px-16 pt-24 pb-10 gap-8">
        <form
          onSubmit={handleSubmit}
          autoComplete="off"
          className="relative z-[15] bg-white rounded-[30px] p-8 md:p-9 shadow-[0_30px_80px_rgba(40,30,100,0.12)]"
        >
          <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold mb-3 bg-[#fce7f3] text-[#9d174d]">
            {isAdminMode ? 'HR & IT Admin Portal' : 'Employee Workspace'}
          </div>
          <h1 className="text-[42px] font-extrabold tracking-[-0.045em] leading-[0.95] mb-2">
            {mode === 'login'
              ? 'Login'
              : mode === 'signup'
                ? 'Sign up'
                : mode === 'admin-login'
                  ? 'Admin Login'
                  : 'Accept Invite'}
          </h1>
          <p className="text-[#5d5d6b] text-sm mb-5">
            {mode === 'login' && 'Sign in directly to your HR & IT Helpdesk workspace.'}
            {mode === 'signup' && 'Create your employee account and jump straight to Ally.'}
            {mode === 'admin-login' && 'Monitor users, manage tickets, and index RAG policies.'}
            {mode === 'accept-invite' &&
              'Complete your administrator account setup using your one-time invite.'}
          </p>

          {isExpiredRedirect && !error && !isSignupMode && (
            <div className="mb-4 px-4 py-2.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-sm">
              Your session expired. Please sign in again.
            </div>
          )}

          {error && (
            <div className="mb-4 px-4 py-2.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">
              {error}
            </div>
          )}

          {mode === 'accept-invite' && inviteChecking && (
            <div className="py-6 text-center text-sm text-[#6d6d7c]">Verifying your invite link…</div>
          )}

          {mode === 'accept-invite' && !inviteChecking && !inviteInfo ? (
            <div className="pt-2 text-center">
              <Link
                to="/admin/login"
                className="inline-flex items-center justify-center w-full py-3 rounded-2xl bg-[#0b0b10] text-white font-semibold text-sm"
              >
                Back to Admin Login
              </Link>
            </div>
          ) : (
            <>
              {isSignupMode && (
                <>
                  <label htmlFor="auth-name" className="block text-xs font-semibold mb-1.5">
                    Full name
                  </label>
                  <input
                    id="auth-name"
                    name="name"
                    autoComplete="name"
                    required
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Enter your full name"
                    className="w-full px-4 py-3 rounded-2xl border border-[#e0e0ea] bg-[#f7f7fb] focus:outline-none focus:border-[#8b5cf6] focus:bg-white mb-3 text-sm"
                  />
                  <label htmlFor="auth-email" className="block text-xs font-semibold mb-1.5">
                    Work email
                  </label>
                  <input
                    id="auth-email"
                    name="email"
                    type="email"
                    autoComplete="email"
                    required
                    readOnly={mode === 'accept-invite'}
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@company.com"
                    className={`w-full px-4 py-3 rounded-2xl border border-[#e0e0ea] text-sm mb-3 ${
                      mode === 'accept-invite'
                        ? 'bg-[#efeef5] text-[#5d5d6b] cursor-not-allowed'
                        : 'bg-[#f7f7fb] focus:outline-none focus:border-[#8b5cf6] focus:bg-white'
                    }`}
                  />
                </>
              )}

              {mode === 'accept-invite' && inviteInfo && (
                <div className="mb-3 px-4 py-2.5 rounded-2xl bg-[#f3e8ff] text-[#6d28d9] text-xs font-semibold flex items-center justify-between">
                  <span>Assigned role</span>
                  <span>{inviteInfo.role === 'hr_admin' ? 'HR Admin' : 'IT Admin'}</span>
                </div>
              )}

              {mode === 'signup' && (
                <>
                  <label htmlFor="auth-dept" className="block text-xs font-semibold mb-1.5">
                    Department
                  </label>
                  <select
                    id="auth-dept"
                    name="department"
                    value={department}
                    onChange={(e) => setDepartment(e.target.value as 'ENG' | 'HR' | 'IT')}
                    className="w-full px-4 py-3 rounded-2xl border border-[#e0e0ea] bg-[#f7f7fb] focus:outline-none focus:border-[#8b5cf6] focus:bg-white mb-3 text-sm"
                  >
                    <option value="ENG">Engineering</option>
                    <option value="HR">Human Resources</option>
                    <option value="IT">IT Support</option>
                  </select>
                </>
              )}

              {!isSignupMode && (
                <>
                  <label htmlFor="auth-identifier" className="block text-xs font-semibold mb-1.5">
                    Employee ID or Work email
                  </label>
                  <input
                    id="auth-identifier"
                    name="username"
                    autoComplete="username"
                    required
                    value={identifier}
                    onChange={(e) => setIdentifier(e.target.value)}
                    placeholder="Enter your Employee ID or work email"
                    className="w-full px-4 py-3 rounded-2xl border border-[#e0e0ea] bg-[#f7f7fb] focus:outline-none focus:border-[#8b5cf6] focus:bg-white mb-3 text-sm"
                  />
                </>
              )}

              <label htmlFor="auth-password" className="block text-xs font-semibold mb-1.5">
                Password
              </label>
              <input
                id="auth-password"
                name="password"
                autoComplete={isSignupMode ? 'new-password' : 'current-password'}
                type="password"
                required
                minLength={isSignupMode ? 8 : 1}
                value={password}
                onFocus={() => setShy(true)}
                onBlur={() => setShy(false)}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={isSignupMode ? 'At least 8 characters' : 'Enter your password'}
                className={`w-full px-4 py-3 rounded-2xl border border-[#e0e0ea] bg-[#f7f7fb] focus:outline-none focus:border-[#8b5cf6] focus:bg-white text-sm ${
                  isSignupMode ? 'mb-3' : ''
                }`}
              />

              {isSignupMode && (
                <>
                  <label htmlFor="auth-confirm-password" className="block text-xs font-semibold mb-1.5">
                    Confirm password
                  </label>
                  <input
                    id="auth-confirm-password"
                    name="confirm_password"
                    autoComplete="new-password"
                    type="password"
                    required
                    minLength={8}
                    value={confirmPassword}
                    onFocus={() => setShy(true)}
                    onBlur={() => setShy(false)}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="Re-enter your password"
                    className="w-full px-4 py-3 rounded-2xl border border-[#e0e0ea] bg-[#f7f7fb] focus:outline-none focus:border-[#8b5cf6] focus:bg-white text-sm"
                  />
                </>
              )}

              <button
                type="submit"
                disabled={busy}
                className={`w-full mt-5 py-3.5 rounded-2xl font-semibold text-white transition ${
                  isAdminMode
                    ? 'bg-[#0b0b10] hover:bg-[#1f202b]'
                    : 'bg-[#e5389e] hover:bg-[#c82385]'
                } disabled:opacity-60`}
              >
                {busy
                  ? 'Please wait…'
                  : mode === 'login'
                    ? 'Login to Workspace'
                    : mode === 'signup'
                      ? 'Create Employee Account'
                      : mode === 'admin-login'
                        ? 'Login to Admin Portal'
                        : 'Activate Admin Account'}
              </button>
            </>
          )}

          <div className="mt-4 text-center text-xs text-[#5d5d6b] space-y-1.5">
            {mode === 'login' && (
              <div>
                New here?{' '}
                <Link to="/signup" className="text-[#e5389e] font-semibold">
                  Create an account
                </Link>
              </div>
            )}
            {mode === 'signup' && (
              <div>
                Already have an account?{' '}
                <Link to="/login" className="text-[#e5389e] font-semibold">
                  Login
                </Link>
              </div>
            )}
            {mode === 'admin-login' && (
              <div className="text-[11.5px] text-[#6d6d7c]">
                Admin accounts are invite-only. Ask an existing administrator for a one-time invite link.
              </div>
            )}
            {mode === 'accept-invite' && inviteInfo && (
              <div>
                Already have an admin account?{' '}
                <Link to="/admin/login" className="text-[#e5389e] font-semibold">
                  Admin login
                </Link>
              </div>
            )}
          </div>
        </form>

        <div className="hidden md:flex justify-end items-start pointer-events-none select-none self-start pt-8">
          <h1 className="font-extrabold tracking-[-0.05em] leading-[0.84] text-[clamp(66px,11vw,180px)] text-right text-[#0b0b10]">
            {bigTitle[0]}
            <br />
            {bigTitle[1]}
          </h1>
        </div>
      </main>
    </div>
  );
};
