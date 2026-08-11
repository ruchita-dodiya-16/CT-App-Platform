import Link from "next/link";
import { ArrowRight, Compass } from "lucide-react";
import Navigation from "../components/Navigation";
import CustomCursor from "../components/CustomCursor";

export default function NotFound() {
  return (
    <div
      className="landing-page"
      style={{ background: "var(--bg)", color: "var(--text)", minHeight: "100vh" }}
    >
      <CustomCursor />
      <Navigation showBackButton backHref="/" backLabel="Home" />

      <section
        style={{
          padding: "160px 48px 120px",
          textAlign: "center",
          maxWidth: 880,
          margin: "0 auto",
        }}
      >
        <div className="section-label" style={{ justifyContent: "center", marginBottom: 16 }}>
          <Compass size={16} /> Page Not Found
        </div>
        <h1
          style={{
            fontFamily: "var(--font-display)",
            fontSize: 56,
            fontWeight: 800,
            letterSpacing: -2,
            lineHeight: 1.1,
            marginBottom: 18,
          }}
        >
          This page does not exist
        </h1>
        <p
          style={{
            fontSize: 17,
            color: "var(--text2)",
            lineHeight: 1.7,
            maxWidth: 620,
            margin: "0 auto 32px",
          }}
        >
          The URL may be outdated, renamed, or never published. Use one of the
          verified public pages below instead of relying on a stale link.
        </p>
        <div style={{ display: "flex", gap: 16, justifyContent: "center", flexWrap: "wrap" }}>
          <Link href="/" className="hero-primary" style={{ display: "inline-flex" }}>
            Go to homepage <ArrowRight size={16} />
          </Link>
          <Link href="/docs/" className="hero-secondary" style={{ display: "inline-flex" }}>
            View documentation
          </Link>
          <Link href="/pricing/" className="hero-secondary" style={{ display: "inline-flex" }}>
            View pricing
          </Link>
        </div>
      </section>
    </div>
  );
}
