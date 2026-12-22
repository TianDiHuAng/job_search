import { useState, type FormEvent, type ReactNode } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthContext";
import { Brand, BrandMark } from "../components/Brand";
import Marquee from "../fx/Marquee";
import Reveal from "../fx/Reveal";
import ShaderBackdrop from "../fx/ShaderBackdrop";
import { useTheme } from "../theme/ThemeContext";
import TiltCard from "../fx/TiltCard";

const capabilities = ["简历解析", "岗位抓取", "智能匹配", "定制简历", "招呼语生成", "投递看板", "复盘追踪"];

function Feature({
  icon,
  title,
  description,
}: {
  icon: ReactNode;
  title: string;
  description: string;
}) {
  return (
    <li className="flex items-start gap-3 rounded-xl jp-inset p-3">
      <span
        className="mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-lg text-primary"
        style={{ background: "var(--chip-bg)", boxShadow: "inset 0 0 0 1px var(--border)" }}
        aria-hidden
      >
        {icon}
      </span>
      <span className="min-w-0">
        <span className="block text-sm font-semibold text-fg">{title}</span>
        <span className="mt-0.5 block text-xs leading-relaxed text-muted">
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

/** Floating trust panel previewing the product's core capabilities. */
function TrustPanel() {
  return (
    <TiltCard className="jp-float mt-9 max-w-md" max={4}>
      <div className="jp-card p-5 sm:p-6">
        <p className="jp-eyebrow">JOBPILOT 能力</p>
        <ul className="mt-3 space-y-2.5">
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
    </TiltCard>
  );
}

export default function Register() {
  const { theme } = useTheme();
  const liquidBackdrop = ["aurora", "neon", "chrome", "crt"].includes(theme);
  const { user, register } = useAuth();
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
      await register(email, password);
      navigate("/", { replace: true });
    } catch {
      setError("注册失败，该邮箱可能已被注册。");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="relative min-h-screen overflow-hidden">
      {liquidBackdrop ? <ShaderBackdrop /> : null}
      <div className="pointer-events-none absolute inset-0 jp-hero-grid opacity-40" aria-hidden />

      <div className="relative z-10 mx-auto flex min-h-screen w-full max-w-7xl flex-col px-5 py-6 sm:px-8">
        <header className="flex items-center justify-between">
          <Brand />
          <span className="jp-chip">求职工作台</span>
        </header>

        <main
          id="main-content"
          tabIndex={-1}
          className="grid flex-1 items-center gap-10 py-10 lg:grid-cols-[1.12fr_0.88fr] lg:gap-14"
        >
          <section>
            <Reveal>
              <p className="jp-eyebrow">START YOUR SEARCH</p>
              <h1 className="jp-giant mt-4">
                <span className="block">JobPilot</span>
                <span className="jp-gradient-text block">求职工作台</span>
              </h1>
              <p className="mt-5 max-w-lg text-base leading-relaxed" style={{ color: "rgb(var(--c-muted))" }}>
                创建账号，把简历、岗位与投递进度收进同一个工作台。
              </p>
            </Reveal>

            <Reveal delay={120}>
              <div className="mt-7">
                <Marquee duration={30}>
                  {capabilities.map((item) => (
                    <span key={item} className="flex items-center gap-8">
                      <span
                        className="font-display text-sm font-semibold tracking-tight"
                        style={{ color: "rgb(var(--c-fg))" }}
                      >
                        {item}
                      </span>
                      <span className="h-1 w-1 rounded-full" style={{ background: "rgb(var(--c-primary))" }} />
                    </span>
                  ))}
                </Marquee>
              </div>
            </Reveal>

            <Reveal delay={200}>
              <TrustPanel />
            </Reveal>
          </section>

          <Reveal delay={160} className="w-full justify-self-center lg:justify-self-end">
            <div className="w-full max-w-sm">
              <div className="mb-6 flex items-center lg:hidden">
                <Brand />
              </div>
              <TiltCard max={3}>
                <div className="jp-gradient-border p-[1px]">
                  <div className="jp-card p-7 sm:p-8">
                    <h2 className="font-display text-2xl font-bold tracking-tight">注册 JobPilot</h2>
                    <p className="mt-1.5 text-sm" style={{ color: "rgb(var(--c-muted))" }}>
                      创建账号，开始打造你的简历。
                    </p>
                    <form
                      className="mt-7 space-y-4"
                      onSubmit={handleSubmit}
                      aria-describedby={error ? "register-error" : undefined}
                    >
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
                          aria-invalid={error ? true : undefined}
                        />
                      </label>
                      <label className="block">
                        <span className="jp-label">密码</span>
                        <input
                          type="password"
                          required
                          autoComplete="new-password"
                          value={password}
                          onChange={(event) => setPassword(event.target.value)}
                          className="jp-input"
                          placeholder="设置密码（最多 72 字节）"
                          aria-invalid={error ? true : undefined}
                        />
                      </label>
                      {error ? <p id="register-error" className="text-sm" style={{ color: "rgb(var(--c-danger))" }}>{error}</p> : null}
                      <button
                        type="submit"
                        disabled={submitting}
                        className="jp-btn jp-btn-primary w-full"
                      >
                        {submitting ? "注册中…" : "注册"}
                      </button>
                    </form>
                    <p className="mt-6 text-center text-sm" style={{ color: "rgb(var(--c-muted))" }}>
                      已有账号？{" "}
                      <Link
                        className="font-semibold underline-offset-4 hover:underline"
                        style={{ color: "rgb(var(--c-primary))" }}
                        to="/login"
                      >
                        去登录
                      </Link>
                    </p>
                  </div>
                </div>
              </TiltCard>
              <div className="mt-6 flex items-center justify-center gap-2 text-xs" style={{ color: "rgb(var(--c-faint))" }}>
                <BrandMark className="h-5 w-5 rounded-md" />
                专注每一步求职动作的一体化工作台
              </div>
            </div>
          </Reveal>
        </main>

        <footer
          className="flex items-center justify-between border-t pt-4 text-[11px]"
          style={{ borderColor: "var(--border)", color: "rgb(var(--c-faint))" }}
        >
          <span>JobPilot · 自托管求职工作台</span>
          <span>键盘、鼠标均可操作 · 尊重 reduced-motion</span>
        </footer>
      </div>
    </div>
  );
}
