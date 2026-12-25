import {
  Flag,
  Heart,
  House,
  LayoutGrid,
  Lock,
  ScrollText,
  Shield,
  Sparkles,
  Target,
  TrendingUp,
  Users,
} from "lucide-react";

export const navigationGroups = [
  {
    title: "Dashboards",
    items: [{ href: "/", label: "Overview", icon: House }],
  },
  {
    title: "Delivery & Quality",
    items: [
      { href: "/progress", label: "Progress", icon: TrendingUp },
      { href: "/findings", label: "Findings", icon: Flag },
      { href: "/coaching", label: "Coaching", icon: Target },
    ],
  },
  {
    title: "Collaboration",
    items: [
      { href: "/contribution-map", label: "Contribution map", icon: Users },
      {
        href: "/collaboration-graph",
        label: "Collaboration graph",
        icon: LayoutGrid,
      },
    ],
  },
  {
    title: "AI & Sentiment",
    items: [
      { href: "/weekly-summary", label: "Weekly summary", icon: Sparkles },
      { href: "/pulse", label: "Weekly pulse", icon: Heart },
    ],
  },
  {
    title: "Trust & Governance",
    items: [
      { href: "/settings/consents", label: "Consents", icon: Shield },
      { href: "/transparency", label: "Transparency", icon: ScrollText },
      { href: "/privacy", label: "Privacy", icon: Lock },
    ],
  },
] as const;

export const navigation = navigationGroups.flatMap((group) => [...group.items]);
