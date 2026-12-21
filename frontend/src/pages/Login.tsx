import { useState, type CSSProperties, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthContext";
import { Brand, BrandMark } from "../components/Brand";
import Marquee from "../fx/Marquee";
import Parallax from "../fx/Parallax";
import ShaderBackdrop from "../fx/ShaderBackdrop";
import Reveal from "../fx/Reveal";
import TiltCard from "../fx/TiltCard";

const capabilities = ["简历解析", "多站点抓取", "智能匹配", "定制简历", "招呼语生成", "投递看板", "复盘追踪"];

function MiniScore({ score }: { score: number }) {
  const radius = 20;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference * (1 - score / 100);
  return (
    <svg viewBox="0 0 48 48" className="h-12 w-12" aria-hidden>
      <circle cx="24" cy="24" r={radius} fill="none" stroke="rgb(var(--c-hairline))" strokeWidth="4" />
      <circle
        cx="24"
        cy="24"
        r={radius}
        fill="none"
        stroke="rgb(var(--c-primary))"
        strokeWidth="4"
        strokeLinecap="round"
        strokeDasharray={circumference}
        strokeDashoffset={offset}
        transform="rotate(-90 24 24)"
      />
      <text x="24" y="28" textAnchor="middle" fontSize="11" fontWeight="700" fill="rgb(var(--c-fg))">
        {score}
      </text>
    </svg>
  );
}

function PreviewCluster() {
  return (
    <Parallax className="relative mx-auto mt-10 hidden h-[290px] w-full max-w-xl md:block" aria-hidden strength={0.8}>
      <TiltCard
        className="jp-float jp-depth absolute left-0 top-4 w-[280px]"
        max={7}
        style={{ "--depth": 16 } as CSSProperties}
      >
        <div className="jp-card p-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-[11px] font-semibold" style={{ color: "rgb(var(--c-muted))" }}>
                产品预览 · 岗位匹配
              </p>
              <p className="mt-2 font-display text-base font-bold">高级后端工程师</p>
              <p className="mt-1 text-xs" style={{ color: "rgb(var(--c-muted))" }}>
                星尘科技 · 上海 · 25-40K
              </p>
            </div>
            <MiniScore score={88} />
          </div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            {["Python", "SQL", "Redis"].map((tag) => (
              <span key={tag} className="jp-chip">
                {tag}
              </span>
            ))}
          </div>
        </div>
      </TiltCard>

      <TiltCard
        className="jp-float jp-depth absolute right-2 top-0 w-[250px]"
        max={7}
        style={{ "--depth": 24 } as CSSProperties}
      >
        <div className="jp-card p-4" style={{ animationDelay: "-2s" }}>
          <p className="text-[11px] font-semibold" style={{ color: "rgb(var(--c-muted))" }}>
            产品预览 · 投递看板
          </p>
          <div className="mt-3 grid grid-cols-3 gap-2 text-center">
            {[
              { label: "准备", value: "3" },
              { label: "已投", value: "8" },
              { label: "面试", value: "2" },
            ].map((cell) => (
              <div key={cell.label} className="jp-inset px-2 py-3">
                <p className="font-display text-lg font-bold">{cell.value}</p>
                <p className="mt-0.5 text-[10px]" style={{ color: "rgb(var(--c-muted))" }}>
                  {cell.label}
                </p>
              </div>
            ))}
          </div>
        </div>
      </TiltCard>

      <TiltCard
        className="jp-float jp-depth absolute bottom-0 left-16 w-[330px]"
        max={6}
        style={{ "--depth": 20 } as CSSProperties}
      >
        <div className="jp-card p-4">
          <p className="text-[11px] font-semibold" style={{ color: "rgb(var(--c-muted))" }}>
            产品预览 · 定制招呼语
          </p>
          <p className="mt-2 text-sm leading-relaxed">
            您好，我关注到贵司正在招聘后端工程师，我在 Python 与分布式系统方面…
          </p>
          <div className="mt-3 flex gap-2">
            <span className="jp-btn jp-btn-primary jp-btn-sm jp-shine">复制</span>
            <span className="jp-btn jp-btn-ghost jp-btn-sm">重新生成</span>
          </div>
        </div>
      </TiltCard>
    </Parallax>
  );
}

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
    <div className="relative min-h-screen overflow-hidden">
      <ShaderBackdrop />
      <div className="pointer-events-none absolute inset-0 jp-hero-grid opacity-40" aria-hidden />
      <div className="jp-orb jp-float hidden md:block" style={{ width: 300, height: 300, top: "16%", right: "6%", animationDelay: "-2s" }} aria-hidden />
      <div className="jp-orb jp-float hidden md:block" style={{ width: 160, height: 160, bottom: "10%", left: "38%", opacity: 0.32, animationDelay: "-5s" }} aria-hidden />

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
              <PreviewCluster />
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
