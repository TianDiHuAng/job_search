import { useEffect, useRef, useState } from "react";
import { NavLink } from "react-router-dom";

import Icon, { type IconName } from "./Icon";

const TABS: { to: string; label: string; icon: IconName; end?: boolean }[] = [
  { to: "/", label: "简历", icon: "resume", end: true },
  { to: "/jobs", label: "岗位", icon: "jobs" },
  { to: "/applications", label: "看板", icon: "board" },
  { to: "/settings", label: "设置", icon: "settings" },
];

/** Bottom tab bar shown on phones only; the desktop layout keeps its island nav. */
export default function MobileTabBar() {
  const [hidden, setHidden] = useState(false);
  const lastY = useRef(0);

  useEffect(() => {
    const onScroll = () => {
      const y = window.scrollY;
      if (y > lastY.current + 8 && y > 140) {
        setHidden(true);
      } else if (y < lastY.current - 8) {
        setHidden(false);
      }
      lastY.current = y;
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <nav className={`jp-mobile-tabs${hidden ? " is-hidden" : ""}`} aria-label="移动端主导航">
      {TABS.map((tab) => (
        <NavLink
          key={tab.to}
          to={tab.to}
          end={tab.end}
          className={({ isActive }) => `jp-mobile-tab${isActive ? " is-active" : ""}`}
        >
          <Icon name={tab.icon} size={19} />
          <span>{tab.label}</span>
        </NavLink>
      ))}
    </nav>
  );
}
