import { useState, type CSSProperties, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthContext";
import { Brand, BrandMark } from "../components/Brand";
import Marquee from "../fx/Marquee";
import Parallax from "../fx/Parallax";
import ShaderBackdrop from "../fx/ShaderBackdrop";
import Reveal from "../fx/Reveal";
import TiltCard from "../fx/TiltCard";
import { useTheme } from "../theme/ThemeContext";

const capabilities = ["简历解析", "多站点抓取", "智能匹配", "定制简历", "招呼语生成", "投递看板", "复盘追踪"];

function PreviewCluster({ theme }: { theme: string }) {
  return (
    <Parallax className="mx-auto mt-10 hidden w-full max-w-xl md:block" aria-hidden strength={0.5}>
      <div className="grid grid-cols-12 items-stretch gap-3">
        <TiltCard className="jp-depth col-span-7" max={4} style={{ "--depth": 8 } as CSSProperties}>
          <figure className="jp-card h-full overflow-hidden">
            <div className="flex items-center justify-between px-3 py-2" style={{ borderBottom: "1px solid var(--border)" }}>
              <span className="text-[11px] font-semibold" style={{ color: "rgb(var(--c-muted))" }}>
                岗位目录
              </span>
              <span className="jp-chip">真实界面</span>
            </div>
            <img
              src={`/product/${theme}-jobs.jpg`}
              alt="岗位目录：筛选、匹配分与岗位条目"
              className="aspect-[16/10] w-full object-cover object-top"
              loading="lazy"
            />
          </figure>
        </TiltCard>

        <TiltCard className="jp-depth col-span-5" max={4} style={{ "--depth": 12 } as CSSProperties}>
          <figure className="jp-card h-full overflow-hidden">
            <div className="flex items-center justify-between px-3 py-2" style={{ borderBottom: "1px solid var(--border)" }}>
              <span className="text-[11px] font-semibold" style={{ color: "rgb(var(--c-muted))" }}>
                投递看板
              </span>
              <span className="jp-chip">真实界面</span>
            </div>
            <img
              src={`/product/${theme}-board.jpg`}
              alt="投递看板：按状态分列的申请卡片"
              className="aspect-[4/3] w-full object-cover object-left-top"
              loading="lazy"
            />
          </figure>
        </TiltCard>
      </div>
    </Parallax>
  );
}

export default function Login() {
  const { user, login } = useAuth();
  const { theme } = useTheme();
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
    <div className="relative min-h-screen overflow-hidden">
      <ShaderBackdrop />
      <div className="pointer-events-none absolute inset-0 jp-hero-grid opacity-40" aria-hidden />

      <div className="relative z-10 mx-auto flex min-h-screen w-full max-w-7xl flex-col px-5 py-6 sm:px-8">
        <header className="flex items-center justify-between">
          <Brand />
          <span className="jp-chip">求职工作台 · v0.8</span>
        </header>

        <div className="grid min-w-0 flex-1 items-center gap-10 py-10 lg:grid-cols-[1.12fr_0.88fr] lg:gap-14">
          <section className="min-w-0">
            <Reveal>
              <p className="jp-eyebrow">JOB SEARCH WORKSPACE</p>
              <h1 className="jp-giant mt-4">
                <span className="block whitespace-nowrap">让每一次投递</span>
                <span className="jp-gradient-text block">都更有把握</span>
              </h1>
              <p className="mt-5 max-w-lg text-base leading-relaxed" style={{ color: "rgb(var(--c-muted))" }}>
                从简历解析、岗位抓取与匹配，到定制素材与投递看板——把求职这件事，收进一个可控的工作台。
              </p>
            </Reveal>

            <Reveal delay={120}>
              <div className="mt-7">
                <Marquee duration={30}>
                  {capabilities.map((item) => (
                    <span key={item} className="flex items-center gap-8">
                      <span className="font-display text-sm font-semibold tracking-tight" style={{ color: "rgb(var(--c-fg))" }}>
                        {item}
                      </span>
                      <span className="h-1 w-1 rounded-full" style={{ background: "rgb(var(--c-primary))" }} />
                    </span>
                  ))}
                </Marquee>
              </div>
            </Reveal>

            <Reveal delay={200}>
              <PreviewCluster theme={theme} />
            </Reveal>
          </section>

          <Reveal delay={160} className="w-full min-w-0 justify-self-center lg:justify-self-end">
            <div className="w-full max-w-sm">
              <div className="mb-6 flex items-center lg:hidden">
                <Brand />
              </div>
              <TiltCard max={3}>
                <div className="jp-gradient-border p-[1px]">
                  <div className="jp-card p-7 sm:p-8">
                    <h2 className="font-display text-2xl font-bold tracking-tight">登录 JobPilot</h2>
                    <p className="mt-1.5 text-sm" style={{ color: "rgb(var(--c-muted))" }}>
                      登录后即可管理你的简历。
                    </p>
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
                      {error ? <p className="text-sm" style={{ color: "rgb(var(--c-danger))" }}>{error}</p> : null}
                      <button type="submit" disabled={submitting} className="jp-btn jp-btn-primary jp-shine w-full">
                        {submitting ? "登录中…" : "登录"}
                      </button>
                    </form>
                    <p className="mt-6 text-center text-sm" style={{ color: "rgb(var(--c-muted))" }}>
                      还没有账号？{" "}
                      <Link className="font-semibold underline-offset-4 hover:underline" style={{ color: "rgb(var(--c-primary))" }} to="/register">
                        立即注册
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
        </div>

        <footer className="flex items-center justify-between border-t pt-4 text-[11px]" style={{ borderColor: "var(--border)", color: "rgb(var(--c-faint))" }}>
          <span>JobPilot · 自托管求职工作台</span>
          <span>键盘、鼠标均可操作 · 尊重 reduced-motion</span>
        </footer>
      </div>
    </div>
  );
}
