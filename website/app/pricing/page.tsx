import type { Metadata } from "next";
import Link from "next/link";
import {
  ArrowRight,
  CheckCircle,
  Globe,
  Layers,
  Lock,
  Shield,
  Zap,
} from "lucide-react";
import Navigation from "../../components/Navigation";
import CustomCursor from "../../components/CustomCursor";
import { absoluteUrl, buildBreadcrumbJsonLd } from "../../lib/site";

export const metadata: Metadata = {
  title: "Pricing",
  description:
    "CognitivTrust pricing for Early Stage, Growth, and Enterprise teams, including plan comparison, startup program details, and frequently asked questions.",
  alternates: {
    canonical: "/pricing/",
  },
  openGraph: {
    title: "CognitivTrust Pricing",
    description:
      "Compare Early Stage, Growth, and Enterprise CognitivTrust plans for AI-assisted software security.",
    url: absoluteUrl("/pricing/"),
  },
  twitter: {
    title: "CognitivTrust Pricing",
    description:
      "Compare Early Stage, Growth, and Enterprise CognitivTrust plans for AI-assisted software security.",
  },
};

const PRICING = [
  {
    name: "Early Stage",
    amount: "Free",
    period: "For fast moving engineering teams",
    features: [
      "Up to 5 users",
      "Up to 50 repositories",
      "CT MCP Server in IDE",
      "Code Assessment",
      "GitHub integration",
      "Per-user usage limits",
      "Email support",
    ],
    cta: "Contact Sales",
    featured: false,
    color: "var(--accent2)",
  },
  {
    name: "Growth",
    amount: "$5000",
    amountSuffix: "/month",
    period: "For growing teams with advanced needs",
    features: [
      "Up to 20 users",
      "500 repositories",
      "All Agentic SDLC Agents",
      "Custom roles & RBAC",
      "Flexible Per-user usage limits",
      "Priority support",
      "API access",
    ],
    cta: "Contact Sales",
    featured: true,
    color: "var(--accent2)",
  },
  {
    name: "Enterprise",
    amount: "Custom",
    period: "For large organizations",
    features: [
      "Unlimited users",
      "Unlimited repositories",
      "All Agentic SDLC Agents",
      "SSO integration",
      "Custom usage limits",
      "Dedicated support",
      "SLA guarantee",
    ],
    cta: "Contact Sales",
    featured: false,
    color: "var(--violet)",
  },
];

const FAQ = [
  {
    q: "What are Agentic SDLC Agents?",
    a: "Agentic SDLC Agents are AI-powered agents that embed into your software development lifecycle — from code review to threat modeling to release verification. Growth and Enterprise plans include all available agents.",
  },
  {
    q: "What is the Security Workflow Orchestrator?",
    a: "The Security Workflow Orchestrator coordinates multiple agents across your security pipeline — automating triage, remediation tracking, and compliance workflows. It's coming soon and will be available exclusively on the Enterprise plan.",
  },
  {
    q: "Can I self-host CognitivTrust?",
    a: "Self-hosted and VPC deployments are available on the Enterprise plan. Contact us to discuss your infrastructure requirements.",
  },
  {
    q: "What counts as a repository?",
    a: "Any Git repository you connect to CognitivTrust counts, whether on GitHub, GitLab, or Bitbucket. Early Stage supports up to 50, Growth up to 500, and Enterprise is unlimited.",
  },
  {
    q: "Do you have a startup program?",
    a: "Yes! Early-stage startups, solo developers, and MSPs under 30 employees can reach out at hello@cognitivtrust.com for special pricing.",
  },
];

export default function PricingPage() {
  const breadcrumbJsonLd = buildBreadcrumbJsonLd([
    { name: "Home", path: "/" },
    { name: "Pricing", path: "/pricing/" },
  ]);
  const faqJsonLd = {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    mainEntity: FAQ.map((item) => ({
      "@type": "Question",
      name: item.q,
      acceptedAnswer: {
        "@type": "Answer",
        text: item.a,
      },
    })),
  };

  return (
    <div className="landing-page" style={{ background: "var(--bg)", color: "var(--text)", minHeight: "100vh" }}>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(breadcrumbJsonLd) }}
      />
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(faqJsonLd) }}
      />
      <CustomCursor />
      <Navigation showBackButton backHref="/" backLabel="Home" />

      {/* Hero */}
      <section style={{ paddingTop: 140, paddingBottom: 60, textAlign: "center", padding: "140px 48px 60px" }}>
        <div className="section-label" style={{ justifyContent: "center", marginBottom: 16 }}>
          <Layers size={16} /> Pricing
        </div>
        <h1 style={{ fontFamily: "var(--font-display)", fontSize: 56, fontWeight: 800, letterSpacing: -2, lineHeight: 1.1, marginBottom: 20 }}>
          Simple pricing.<br />Scale as you grow.
        </h1>
        <p style={{ fontSize: 18, color: "var(--text2)", maxWidth: 560, margin: "0 auto", lineHeight: 1.65 }}>
          Choose the plan that fits your team. Every plan includes core integrations from day one.
        </p>
      </section>

      {/* Pricing grid */}
      <section style={{ padding: "0 48px 80px" }}>
        <div className="pricing-grid" style={{ maxWidth: 1080, margin: "0 auto" }}>
          {PRICING.map((plan) => (
            <div key={plan.name} className={`pricing-card ${plan.featured ? "featured" : ""}`}>
              {plan.featured && <div className="featured-badge">Most Popular</div>}
              <div className="pc-name">{plan.name}</div>
              <div className="pc-amount">
                {plan.amount}
                {plan.amountSuffix && <span className="suffix">{plan.amountSuffix}</span>}
              </div>
              <div className="pc-period">{plan.period}</div>
              <div className="pc-divider" />
              <ul className="pc-features">
                {plan.features.map((f) => {
                  const hasTag = f.includes("||");
                  const [label, tag] = hasTag ? f.split("||") : [f, null];
                  return (
                    <li key={f}>
                      <CheckCircle size={15} />
                      {label}{tag && <span className="feature-tag">{tag}</span>}
                    </li>
                  );
                })}
              </ul>
              <Link
                href={`/contact?intent=${plan.name === "Enterprise" ? "enterprise" : "sales"}`}
                className={`pc-cta ${plan.featured ? "primary" : "secondary"}`}
                style={{ display: "inline-flex", justifyContent: "center", textDecoration: "none" }}
              >
                {plan.cta}
              </Link>
            </div>
          ))}
        </div>

        {/* Trust badges */}
        <div className="trust-row" style={{ marginTop: 48, justifyContent: "center" }}>
          <span><Lock size={16} /> SOC 2 Type II</span>
          <span><Shield size={16} /> Enterprise SSO</span>
          <span><Globe size={16} /> Data Residency</span>
          <span><CheckCircle size={16} /> All core integrations included</span>
        </div>
      </section>

      {/* Compare table */}
      <section style={{ padding: "60px 48px", background: "var(--bg2)", borderTop: "1px solid var(--border)" }}>
        <div style={{ maxWidth: 900, margin: "0 auto" }}>
          <h2 style={{ fontFamily: "var(--font-display)", fontSize: 36, fontWeight: 800, textAlign: "center", marginBottom: 48, letterSpacing: -1 }}>
            Compare plans
          </h2>
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 14 }}>
              <thead>
                <tr style={{ borderBottom: "1px solid var(--border)" }}>
                  <th style={{ textAlign: "left", padding: "12px 16px", color: "var(--text3)", fontWeight: 600, fontSize: 13 }}>Feature</th>
                  {PRICING.map((p) => (
                    <th key={p.name} style={{ textAlign: "center", padding: "12px 16px", color: p.featured ? "var(--accent2)" : "var(--text)", fontWeight: 700 }}>
                      {p.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {[
                  ["Users", "Up to 5", "Up to 20", "Unlimited"],
                  ["Repositories", "Up to 50", "500", "Unlimited"],
                  ["CT MCP Server in IDE", "✓", "✓", "✓"],
                  ["Code Assessment", "✓", "✓", "✓"],
                  ["GitHub integration", "✓", "✓", "✓"],
                  ["All Agentic SDLC Agents", "—", "✓", "✓"],
                  ["Custom roles & RBAC", "—", "✓", "✓"],
                  ["SSO integration", "—", "—", "✓"],
                  ["API access", "—", "✓", "✓"],
                  ["Usage limits", "Per-user", "Flexible per-user", "Custom"],
                  ["Support", "Email", "Priority", "Dedicated"],
                  ["SLA guarantee", "—", "—", "✓"],
                ].map(([feature, ...values]) => (
                  <tr key={feature} style={{ borderBottom: "1px solid var(--border)" }}>
                    <td style={{ padding: "14px 16px", color: "var(--text2)" }}>{feature}</td>
                    {values.map((v, i) => (
                      <td key={i} style={{ padding: "14px 16px", textAlign: "center", color: v === "—" ? "var(--text3)" : "var(--text)" }}>
                        {v}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      {/* Startup program */}
      <section style={{ padding: "80px 48px", textAlign: "center" }}>
        <div style={{ maxWidth: 560, margin: "0 auto", background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 20, padding: "48px 40px" }}>
          <div style={{ width: 56, height: 56, borderRadius: "50%", background: "var(--accent-glow)", display: "flex", alignItems: "center", justifyContent: "center", margin: "0 auto 16px", color: "var(--accent2)" }}>
            <Zap size={28} />
          </div>
          <h3 style={{ fontFamily: "var(--font-display)", fontSize: 24, fontWeight: 700, marginBottom: 12 }}>Startup Program</h3>
          <p style={{ fontSize: 15, color: "var(--text2)", lineHeight: 1.65, marginBottom: 8 }}>
            Early-stage startups, solo developers, MSPs, and founders under 30 employees:{" "}
            <strong style={{ color: "var(--accent2)" }}>We got you!</strong>
          </p>
          <p style={{ fontSize: 14, color: "var(--text3)", lineHeight: 1.65, marginBottom: 24 }}>
            We&apos;d love to learn what you&apos;re building and help you get to your first 15 customers.
          </p>
          <Link
            href="/contact?intent=startup"
            className="hero-primary"
            style={{ display: "inline-flex" }}
          >
            Get in touch <ArrowRight size={16} />
          </Link>
        </div>
      </section>

      {/* FAQ */}
      <section style={{ padding: "0 48px 100px", background: "var(--bg2)", borderTop: "1px solid var(--border)" }}>
        <div style={{ maxWidth: 720, margin: "0 auto", paddingTop: 80 }}>
          <h2 style={{ fontFamily: "var(--font-display)", fontSize: 36, fontWeight: 800, textAlign: "center", marginBottom: 48, letterSpacing: -1 }}>
            Frequently asked questions
          </h2>
          {FAQ.map((item, i) => (
            <details key={i} style={{ borderBottom: "1px solid var(--border)" }}>
              <summary
                style={{
                  listStyle: "none",
                  width: "100%",
                  textAlign: "left",
                  padding: "20px 0",
                  color: "var(--text)",
                  cursor: "pointer",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  fontSize: 16,
                  fontWeight: 600,
                  fontFamily: "var(--font-display)",
                }}
              >
                <span>{item.q}</span>
                <span style={{ color: "var(--text3)", flexShrink: 0 }}>
                  <ArrowRight size={18} style={{ transform: "rotate(90deg)" }} />
                </span>
              </summary>
              <p style={{ fontSize: 14, color: "var(--text2)", lineHeight: 1.7, paddingBottom: 20 }}>
                {item.a}
              </p>
            </details>
          ))}
        </div>
      </section>

      {/* Footer */}
      <footer className="land-footer">
        <div className="footer-bottom" style={{ borderTop: "1px solid var(--border)", paddingTop: 24 }}>
          <span>&copy; 2026 CognitivTrust, Inc. All rights reserved.</span>
          <div className="footer-socials">
            <Link href="/">Home</Link>
            <Link href="/contact/">Contact</Link>
            <Link href="/docs/">Docs</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
