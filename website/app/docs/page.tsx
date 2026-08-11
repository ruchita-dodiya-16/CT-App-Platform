import type { Metadata } from "next";
import Link from "next/link";
import {
  ArrowRight,
  BookOpen,
  Code,
  GitBranch,
  Shield,
  Terminal,
  Zap,
} from "lucide-react";
import Navigation from "../../components/Navigation";
import CustomCursor from "../../components/CustomCursor";
import { absoluteUrl, buildBreadcrumbJsonLd } from "../../lib/site";

export const metadata: Metadata = {
  title: "Documentation",
  description:
    "Public documentation overview for CognitivTrust, including onboarding, integrations, security capabilities, IDE workflows, API access, and enterprise controls.",
  alternates: {
    canonical: "/docs/",
  },
  openGraph: {
    title: "CognitivTrust Documentation",
    description:
      "Public documentation overview for onboarding, integrations, threat modeling, CI/CD gates, provenance, and enterprise controls.",
    url: absoluteUrl("/docs/"),
  },
  twitter: {
    title: "CognitivTrust Documentation",
    description:
      "Public documentation overview for onboarding, integrations, threat modeling, CI/CD gates, provenance, and enterprise controls.",
  },
};

const breadcrumbJsonLd = buildBreadcrumbJsonLd([
  { name: "Home", path: "/" },
  { name: "Documentation", path: "/docs/" },
]);

const DOC_SECTIONS = [
  {
    id: "quick-start",
    icon: Zap,
    color: "var(--accent2)",
    bg: "var(--accent-glow)",
    title: "Quick Start",
    desc: "Get CognitivTrust connected in minutes with OAuth onboarding, GitHub App installation, and a guided first rollout.",
    bullets: [
      "Sign in with GitHub or Google and connect your organization.",
      "Install the GitHub App so CognitivTrust can detect repositories and enable security checks.",
      "Start with a small repository set, then expand coverage across IDE, pull requests, and CI/CD.",
    ],
  },
  {
    id: "integrations",
    icon: GitBranch,
    color: "var(--emerald)",
    bg: "var(--emerald-glow)",
    title: "Integrations",
    desc: "CognitivTrust is designed to live inside the tools teams already use instead of forcing work into a separate portal.",
    bullets: [
      "Live integrations highlighted on the public site include Slack & Teams, GitHub & GitLab, VS Code & Cursor, GitHub Actions & CI/CD, JIRA & Linear, and 10+ security scanners.",
      "The product positioning centers on bidirectional workflows: pull request checks, inline feedback, thread replies, security stories, and CI/CD gates.",
      "Confluence & Notion plus PagerDuty & OpsGenie are presented as upcoming integrations, not generally available public features.",
    ],
  },
  {
    id: "security-capabilities",
    icon: Shield,
    color: "var(--violet)",
    bg: "var(--violet-glow)",
    title: "Security Capabilities",
    desc: "The platform combines pre-generation guardrails with post-generation review and operational security context.",
    bullets: [
      "Threat modeling as code with STRIDE-oriented updates tied to pull requests and architecture changes.",
      "Unified scanner triage across tools such as Semgrep, Snyk, SonarQube, Trivy, CodeQL, and Checkmarx.",
      "AI code provenance, SDLC security memory, and policy-aware review flows that reduce fix-regenerate loops.",
    ],
  },
  {
    id: "api-automation",
    icon: Code,
    color: "var(--cyan)",
    bg: "var(--cyan-glow)",
    title: "API & Automation",
    desc: "Public documentation currently provides an overview rather than a full endpoint-by-endpoint reference.",
    bullets: [
      "The public site describes API access as part of Growth and Enterprise plans.",
      "Detailed API references and organization-specific operational docs are positioned behind authenticated product access.",
      "Use the contact flow to request a trial, demo, or deeper product documentation.",
    ],
  },
  {
    id: "ide-mcp",
    icon: Terminal,
    color: "var(--amber)",
    bg: "var(--amber-glow)",
    title: "IDE & MCP Workflows",
    desc: "CognitivTrust emphasizes IDE-native security guidance for AI-assisted development.",
    bullets: [
      "The public site highlights VS Code and Cursor support with inline markers, hover details, and secure-code generation workflows.",
      "Pricing and product messaging consistently reference CT MCP Server access in the IDE experience.",
      "The developer workflow narrative is prompt-time guidance first, PR review second, and CI/CD enforcement as a downstream gate.",
    ],
  },
  {
    id: "admin-security",
    icon: BookOpen,
    color: "var(--rose)",
    bg: "var(--rose-glow)",
    title: "Admin & Enterprise Controls",
    desc: "Enterprise readiness is a core part of the public positioning and should stay consistent across every machine-readable surface.",
    bullets: [
      "The site references SOC 2 Type II, SSO/SAML, RBAC, audit logs, and data residency options.",
      "Growth and Enterprise plans add advanced controls such as custom roles, API access, dedicated support, and SLA-backed enterprise service.",
      "Private runbooks and tenant-specific controls are not currently exposed as crawlable public pages.",
    ],
  },
];

export default function DocsPage() {
  return (
    <div
      className="landing-page"
      style={{ background: "var(--bg)", color: "var(--text)", minHeight: "100vh" }}
    >
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(breadcrumbJsonLd) }}
      />
      <CustomCursor />
      <Navigation showBackButton backHref="/" backLabel="Home" />

      <section
        style={{
          padding: "140px 48px 60px",
          textAlign: "center",
          borderBottom: "1px solid var(--border)",
          background: "var(--bg2)",
        }}
      >
        <div className="section-label" style={{ justifyContent: "center", marginBottom: 16 }}>
          <BookOpen size={16} /> Documentation
        </div>
        <h1
          style={{
            fontFamily: "var(--font-display)",
            fontSize: 48,
            fontWeight: 800,
            letterSpacing: -2,
            marginBottom: 16,
          }}
        >
          Public documentation overview
        </h1>
        <p
          style={{
            fontSize: 17,
            color: "var(--text2)",
            maxWidth: 760,
            margin: "0 auto",
            lineHeight: 1.65,
          }}
        >
          This page summarizes the public-facing CognitivTrust product narrative:
          onboarding, integrations, security capabilities, IDE workflows, pricing
          access boundaries, and enterprise controls. Detailed organization-specific
          references remain part of authenticated product access.
        </p>
      </section>

      <section style={{ padding: "80px 48px 32px", maxWidth: 1280, margin: "0 auto" }}>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 24 }}>
          {DOC_SECTIONS.map((section) => {
            const Icon = section.icon;
            return (
              <a
                key={section.title}
                href={`#${section.id}`}
                style={{
                  background: "var(--surface)",
                  border: "1px solid var(--border)",
                  borderRadius: 16,
                  padding: 28,
                  transition: "all .3s",
                  textDecoration: "none",
                  color: "inherit",
                }}
              >
                <div
                  style={{
                    width: 48,
                    height: 48,
                    borderRadius: 12,
                    background: section.bg,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    marginBottom: 16,
                  }}
                >
                  <Icon size={24} style={{ color: section.color }} />
                </div>
                <h2
                  style={{
                    fontFamily: "var(--font-display)",
                    fontSize: 18,
                    fontWeight: 700,
                    marginBottom: 8,
                  }}
                >
                  {section.title}
                </h2>
                <p style={{ fontSize: 14, color: "var(--text3)", lineHeight: 1.7 }}>
                  {section.desc}
                </p>
              </a>
            );
          })}
        </div>
      </section>

      <section style={{ padding: "32px 48px 80px", maxWidth: 1080, margin: "0 auto" }}>
        <div style={{ display: "grid", gap: 24 }}>
          {DOC_SECTIONS.map((section) => {
            const Icon = section.icon;
            return (
              <article
                id={section.id}
                key={section.id}
                style={{
                  background: "var(--surface)",
                  border: "1px solid var(--border)",
                  borderRadius: 20,
                  padding: "32px 30px",
                  scrollMarginTop: 120,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 14, marginBottom: 14 }}>
                  <div
                    style={{
                      width: 48,
                      height: 48,
                      borderRadius: 12,
                      background: section.bg,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      flexShrink: 0,
                    }}
                  >
                    <Icon size={22} style={{ color: section.color }} />
                  </div>
                  <div>
                    <h2
                      style={{
                        fontFamily: "var(--font-display)",
                        fontSize: 24,
                        fontWeight: 700,
                        marginBottom: 4,
                      }}
                    >
                      {section.title}
                    </h2>
                    <p style={{ fontSize: 15, color: "var(--text2)", lineHeight: 1.7 }}>
                      {section.desc}
                    </p>
                  </div>
                </div>
                <ul style={{ paddingLeft: 20, color: "var(--text2)", lineHeight: 1.8 }}>
                  {section.bullets.map((bullet) => (
                    <li key={bullet} style={{ marginBottom: 10 }}>
                      {bullet}
                    </li>
                  ))}
                </ul>
              </article>
            );
          })}
        </div>
      </section>

      <section
        style={{
          padding: "60px 48px 100px",
          textAlign: "center",
          background: "var(--bg2)",
          borderTop: "1px solid var(--border)",
        }}
      >
        <h2
          style={{
            fontFamily: "var(--font-display)",
            fontSize: 32,
            fontWeight: 700,
            marginBottom: 12,
          }}
        >
          Need private or interactive docs?
        </h2>
        <p
          style={{
            fontSize: 16,
            color: "var(--text2)",
            marginBottom: 28,
            maxWidth: 620,
            marginInline: "auto",
            lineHeight: 1.7,
          }}
        >
          The public website now provides a truthful overview instead of placeholder
          links. For organization-specific API references, deeper operational docs,
          or guided onboarding, request access through the contact flow.
        </p>
        <div style={{ display: "flex", gap: 16, justifyContent: "center", flexWrap: "wrap" }}>
          <Link href="/contact?intent=trial" className="hero-primary" style={{ display: "inline-flex" }}>
            Start a free trial <ArrowRight size={16} />
          </Link>
          <Link href="/pricing/" className="hero-secondary" style={{ display: "inline-flex" }}>
            View pricing
          </Link>
        </div>
      </section>

      <footer className="land-footer">
        <div className="footer-bottom" style={{ borderTop: "1px solid var(--border)", paddingTop: 24 }}>
          <span>&copy; 2026 CognitivTrust, Inc. All rights reserved.</span>
          <div className="footer-socials">
            <Link href="/">Home</Link>
            <Link href="/pricing/">Pricing</Link>
            <Link href="/contact/">Contact</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
