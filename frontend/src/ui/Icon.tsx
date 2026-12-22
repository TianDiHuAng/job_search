import {
  ArrowRight,
  Bell,
  Briefcase,
  Check,
  ChevronDown,
  CircleAlert,
  ClipboardList,
  Command,
  Copy,
  ExternalLink,
  FileText,
  LayoutDashboard,
  Loader2,
  LogOut,
  Pause,
  Play,
  Plus,
  Search,
  Send,
  Settings,
  Sparkles,
  User,
  X,
} from "lucide-react";

/**
 * One icon vocabulary for the whole app (lucide line icons). Keeping a single
 * mapping avoids the previous mix of bespoke inline SVGs and text glyphs.
 */
const ICONS = {
  resume: FileText,
  jobs: Briefcase,
  bell: Bell,
  board: LayoutDashboard,
  settings: Settings,
  search: Search,
  sparkles: Sparkles,
  send: Send,
  plus: Plus,
  command: Command,
  copy: Copy,
  arrowRight: ArrowRight,
  chevronDown: ChevronDown,
  external: ExternalLink,
  logout: LogOut,
  user: User,
  check: Check,
  alert: CircleAlert,
  loader: Loader2,
  play: Play,
  pause: Pause,
  clipboard: ClipboardList,
  close: X,
} as const;

export type IconName = keyof typeof ICONS;

export default function Icon({
  name,
  size = 16,
  className = "",
  strokeWidth = 1.8,
}: {
  name: IconName;
  size?: number;
  className?: string;
  strokeWidth?: number;
}) {
  const Component = ICONS[name];
  return <Component size={size} strokeWidth={strokeWidth} className={className} aria-hidden />;
}