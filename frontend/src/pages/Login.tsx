import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthContext";
import { Brand, BrandMark } from "../components/Brand";

/** Small feature row used on the dark hero pane. */
function Feature({
  icon,
  title,
  description,
}: {
  icon: React.ReactNode;
  title: string;
  description: string;
}) {
  return (
    <li className="flex items-start gap-3 rounded-2xl p-3.5 jp-glass">
      <span className="mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-white/10 text-accent ring-1 ring-inset ring-white/[0.15]">
        {icon}
      </span>
      <span className="min-w-0">
        <span className="block text-sm font-semibold text-white">{title}</span>
        <span className="mt-0.5 block text-xs leading-relaxed text-white/60">
          {description}
        </span>
      </span>
    </li>
  );
}

const iconProps = {
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.7,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  className: "h-[18px] w-[18px]",
  "aria-hidden": true,
};

export default function Login() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (user) {
    return <Navigate to="/" replace />;
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email, password);
      navigate("/", { replace: true });
    } catch {
      setError("邮箱或密码错误，请重试。");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="jp-page grid lg:grid-cols-2">
      {/* Left: immersive brand hero (desktop only). */}
      <aside className="relative hidden overflow-hidden bg-ink p-10 lg:flex lg:flex-col xl:p-14 jp-hero-mesh">
        <div className="pointer-events-none absolute inset-0 jp-hero-grid" aria-hidden="true" />
        <div className="relative flex items-center justify-between">
          <Brand className="text-white" wordmarkClassName="text-white" />
          <span className="jp-chip border-white/[0.15] bg-white/10 text-white/70 ring-white/[0.15]">
            求职工作台
          </span>
        </div>

        <div className="relative mt-auto max-w-md py-12">
          <p className="jp-eyebrow text-accent">JOB SEARCH WORKSPACE</p>
          <h1 className="mt-3 font-display tracking-tight text-white">
            <span className="block text-2xl font-bold leading-none text-white/70">
              JobPilot
            </span>
            <span className="mt-2 block text-balance text-4xl font-bold leading-[1.12] xl:text-5xl jp-gradient-text">
              求职工作台
            </span>
          </h1>
          <p className="mt-4 text-sm leading-relaxed text-white/70">
            从简历解析到岗位匹配，再到投递跟踪，一站式打理你的求职旅程。
          </p>

          <ul className="mt-8 space-y-3">
            <Feature
              icon={
                <svg {...iconProps}>
                  <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z" />
                  <path d="M14 3v5h5M9 13h6M9 17h4" />
                </svg>
              }
              title="简历解析"
              description="上传 PDF / DOCX，自动结构化你的简历内容"
            />
            <Feature
              icon={
                <svg {...iconProps}>
                  <circle cx="11" cy="11" r="7" />
                  <path d="m20 20-3.1-3.1M8.5 11h5M11 8.5v5" />
                </svg>
              }
              title="岗位抓取与匹配"
              description="多站点抓取岗位，结合技能与偏好给出匹配度"
            />
            <Feature
              icon={
                <svg {...iconProps}>
                  <rect x="3" y="4" width="18" height="16" rx="2" />
                  <path d="M3 9h18M8 4v16M12.5 13.5h4.5M12.5 17h3" />
                </svg>
              }
              title="素材与投递看板"
              description="一键生成招呼语与定制简历，投递进度尽收眼底"
            />
          </ul>
        </div>

        <div className="relative flex items-center gap-2 text-xs text-white/40">
          <BrandMark className="h-6 w-6 rounded-lg bg-white/10 shadow-none" />
          专注每一步求职动作的一体化工作台
        </div>
      </aside>

      {/* Right: form pane. */}
      <main className="flex items-center justify-center px-4 py-10 sm:px-6 lg:py-16">
        <div className="w-full max-w-sm animate-rise">
          <div className="mb-8 lg:hidden">
            <Brand />
            <p className="mt-3 jp-gradient-text font-display text-2xl font-bold tracking-tight">
              求职工作台
            </p>
          </div>
          <div className="jp-card p-7 sm:p-8">
            <h1 className="font-display text-2xl font-bold tracking-tight text-white">
              登录 JobPilot
            </h1>
            <p className="mt-1.5 text-sm text-slate-400">登录后即可管理你的简历。</p>
            <form className="mt-7 space-y-4" onSubmit={handleSubmit}>
              <label className="block">
                <span className="jp-label">邮箱</span>
                <input
                  type="email"
                  required
                  autoComplete="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  className="jp-input"
                  placeholder="you@example.com"
                />
              </label>
              <label className="block">
                <span className="jp-label">密码</span>
                <input
                  type="password"
                  required
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  className="jp-input"
                  placeholder="请输入密码"
                />
              </label>
              {error ? <p className="text-sm text-rose">{error}</p> : null}
              <button
                type="submit"
                disabled={submitting}
                className="jp-btn jp-btn-primary w-full"
              >
                {submitting ? "登录中…" : "登录"}
              </button>
            </form>
            <p className="mt-6 text-center text-sm text-slate-400">
              还没有账号？{" "}
              <Link
                className="font-semibold text-cyan-300 underline-offset-4 hover:text-cyan-200 hover:underline"
                to="/register"
              >
                立即注册
              </Link>
            </p>
          </div>
        </div>
      </main>
    </div>
  );
}
