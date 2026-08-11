"use client";

import { useState, useEffect, Suspense } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ArrowRight, MessageSquare, Mail, CheckCircle, Loader, MapPin, Calendar, Building2, Sparkles } from "lucide-react";
import Navigation from "../../components/Navigation";
import CustomCursor from "../../components/CustomCursor";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "/api";

const USE_CASES = [
  { value: "trial", label: "Start a free trial", icon: Sparkles },
  { value: "demo", label: "Schedule a demo", icon: Calendar },
  { value: "enterprise", label: "Enterprise pricing", icon: Building2 },
  { value: "partnership", label: "Partnership / integration", icon: MessageSquare },
  { value: "support", label: "Technical support", icon: Mail },
  { value: "other", label: "Other inquiry", icon: MessageSquare },
];

function ContactPageContent() {
  const searchParams = useSearchParams();
  const intent = searchParams.get("intent");

  const [form, setForm] = useState({
    name: "",
    email: "",
    company: "",
    use_case: "",
    message: "",
  });
  const [loading, setLoading] = useState(false);
  const [success, setSuccess] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (intent === "trial" || intent === "startup" || intent === "enterprise") {
      setForm(prev => ({ ...prev, use_case: intent === "startup" ? "trial" : intent }));
    }
  }, [intent]);

  const handleChange = (
    e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>
  ) => {
    setForm((prev) => ({ ...prev, [e.target.name]: e.target.value }));
    if (error) setError("");
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form.name || !form.email || !form.use_case) {
      setError("Please fill in all required fields.");
      return;
    }

    setLoading(true);
    setError("");

    try {
      const res = await fetch(`${API_URL}/v1/leads`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...form, use_case: form.use_case || "contact" }),
      });

      if (!res.ok) throw new Error("Failed to submit");
      setSuccess(true);
    } catch {
      // If API fails, open mailto as fallback
      const subject = encodeURIComponent(`${form.use_case === "trial" ? "Trial Request" : "Contact Inquiry"} from ${form.name}`);
      const body = encodeURIComponent(
        `Name: ${form.name}\nEmail: ${form.email}\nCompany: ${form.company || "N/A"}\nUse Case: ${form.use_case}\n\nMessage:\n${form.message || "N/A"}`
      );
      const mailtoLink = `mailto:hello@cognitivtrust.com?subject=${subject}&body=${body}`;

      // Try to open mailto
      const a = document.createElement("a");
      a.href = mailtoLink;
      a.click();

      // Show success anyway since we're opening email
      setSuccess(true);
    } finally {
      setLoading(false);
    }
  };

  const selectedUseCase = USE_CASES.find(uc => uc.value === form.use_case);

  const isTrial = intent === "trial" || intent === "startup";

  return (
    <div className="landing-page" style={{ background: "var(--bg)", color: "var(--text)", minHeight: "100vh" }}>
      <CustomCursor />
      <Navigation showBackButton backHref="/" backLabel="Home" />

      {/* Page content */}
      <section style={{ padding: "140px 48px 100px" }}>
        <div style={{ maxWidth: 1100, margin: "0 auto", display: "grid", gridTemplateColumns: "1fr 1.2fr", gap: 80, alignItems: "start" }}>

          {/* Left: info */}
          <div>
            <div className="section-label" style={{ marginBottom: 16 }}>
              <MessageSquare size={16} /> Contact Us
            </div>
            <h1 style={{ fontFamily: "var(--font-display)", fontSize: 48, fontWeight: 800, letterSpacing: -2, lineHeight: 1.1, marginBottom: 20 }}>
              Let&apos;s talk<br />security.
            </h1>
            <p style={{ fontSize: 17, color: "var(--text2)", lineHeight: 1.65, marginBottom: 48 }}>
              Whether you&apos;re evaluating CognitivTrust, have a technical question, or want to explore a partnership — we&apos;d love to hear from you.
            </p>

            <div style={{ display: "flex", flexDirection: "column", gap: 24 }}>
              {[
                {
                  icon: Mail,
                  color: "var(--accent2)",
                  bg: "var(--accent-glow)",
                  title: "Email us",
                  value: "hello@cognitivtrust.com",
                  href: "mailto:hello@cognitivtrust.com",
                },
                {
                  icon: Calendar,
                  color: "var(--emerald)",
                  bg: "var(--emerald-glow)",
                  title: "Schedule a demo",
                  value: "Book a 30-min call",
                  href: "https://calendly.com/cognitivtrust/check-fit",
                },
                {
                  icon: MapPin,
                  color: "var(--violet)",
                  bg: "var(--violet-glow)",
                  title: "Headquarters",
                  value: "San Francisco, CA",
                  href: undefined,
                },
              ].map((item) => {
                const Icon = item.icon;
                return (
                  <div key={item.title} style={{ display: "flex", gap: 16, alignItems: "center" }}>
                    <div style={{ width: 52, height: 52, borderRadius: 14, background: item.bg, display: "flex", alignItems: "center", justifyContent: "center", flexShrink: 0, border: "1px solid var(--border)" }}>
                      <Icon size={24} style={{ color: item.color }} />
                    </div>
                    <div>
                      <div style={{ fontSize: 11, fontWeight: 600, textTransform: "uppercase", letterSpacing: 1.2, color: "var(--text3)", marginBottom: 4 }}>
                        {item.title}
                      </div>
                      {item.href ? (
                        <a href={item.href} target={item.href.startsWith("http") ? "_blank" : undefined} rel="noopener noreferrer" style={{ fontSize: 16, fontWeight: 600, color: "var(--text)", textDecoration: "none", transition: "color .2s" }}
                          onMouseEnter={(e) => (e.currentTarget.style.color = item.color)}
                          onMouseLeave={(e) => (e.currentTarget.style.color = "var(--text)")}
                        >
                          {item.value}
                        </a>
                      ) : (
                        <span style={{ fontSize: 16, fontWeight: 600 }}>{item.value}</span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>

            {/* Quick action cards */}
            <div style={{ marginTop: 48, display: "grid", gap: 12 }}>
              <Link href="/#pricing" className="contact-quick-card" style={{
                display: "flex",
                alignItems: "center",
                gap: 12,
                padding: "16px 20px",
                background: "var(--surface)",
                border: "1px solid var(--border)",
                borderRadius: 12,
                textDecoration: "none",
                color: "var(--text)",
                transition: "all .2s",
              }}>
                <Sparkles size={18} style={{ color: "var(--accent2)" }} />
                <span style={{ flex: 1, fontWeight: 500 }}>View pricing plans</span>
                <ArrowRight size={16} style={{ color: "var(--text3)" }} />
              </Link>
              <Link href="/docs" className="contact-quick-card" style={{
                display: "flex",
                alignItems: "center",
                gap: 12,
                padding: "16px 20px",
                background: "var(--surface)",
                border: "1px solid var(--border)",
                borderRadius: 12,
                textDecoration: "none",
                color: "var(--text)",
                transition: "all .2s",
              }}>
                <MessageSquare size={18} style={{ color: "var(--cyan)" }} />
                <span style={{ flex: 1, fontWeight: 500 }}>Read documentation</span>
                <ArrowRight size={16} style={{ color: "var(--text3)" }} />
              </Link>
            </div>
          </div>

          {/* Right: form */}
          <div className="contact-form-card" style={{
            background: "linear-gradient(180deg, var(--surface) 0%, var(--bg2) 100%)",
            border: "1px solid var(--border)",
            borderRadius: 24,
            padding: "44px 40px",
            boxShadow: "0 4px 24px rgba(0,0,0,.3), 0 0 0 1px rgba(255,255,255,.02) inset",
          }}>
            {success ? (
              <div className="success-state" style={{ padding: "40px 0", textAlign: "center" }}>
                <div className="success-icon" style={{
                  width: 72,
                  height: 72,
                  borderRadius: "50%",
                  background: "var(--emerald-glow)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  margin: "0 auto 20px",
                }}>
                  <CheckCircle size={36} style={{ color: "var(--emerald)" }} />
                </div>
                <h3 style={{ fontFamily: "var(--font-display)", fontSize: 26, fontWeight: 700, marginBottom: 12 }}>Message received!</h3>
                <p style={{ fontSize: 15, color: "var(--text2)", lineHeight: 1.6, marginBottom: 28 }}>
                  Thanks for reaching out. We&apos;ll get back to you within 1 business day.
                </p>
                <div style={{ display: "flex", gap: 12, justifyContent: "center", flexWrap: "wrap" }}>
                  <Link href="/" className="hero-secondary" style={{ display: "inline-flex" }}>
                    Back to home
                  </Link>
                  <Link href="/docs/" className="hero-primary" style={{ display: "inline-flex" }}>
                    Explore docs <ArrowRight size={16} />
                  </Link>
                </div>
              </div>
            ) : (
              <form onSubmit={handleSubmit}>
                <h2 style={{ fontFamily: "var(--font-display)", fontSize: 28, fontWeight: 700, marginBottom: 8 }}>
                  {isTrial ? "Start Your Free Trial" : "Send us a message"}
                </h2>
                <p style={{ fontSize: 15, color: "var(--text2)", marginBottom: 32, lineHeight: 1.6 }}>
                  {isTrial
                    ? "Tell us about your team and we'll set you up with full access. No credit card required."
                    : "Fill out the form below and we'll get back to you within 1 business day."
                  }
                </p>

                {/* Use case selection */}
                <div className="form-group" style={{ marginBottom: 24 }}>
                  <label style={{ display: "block", marginBottom: 10, fontSize: 13, fontWeight: 600, color: "var(--text2)" }}>
                    What can we help you with? *
                  </label>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(2, 1fr)", gap: 10 }}>
                    {USE_CASES.map((uc) => {
                      const Icon = uc.icon;
                      const isSelected = form.use_case === uc.value;
                      return (
                        <button
                          key={uc.value}
                          type="button"
                          onClick={() => setForm(prev => ({ ...prev, use_case: uc.value }))}
                          style={{
                            display: "flex",
                            alignItems: "center",
                            gap: 10,
                            padding: "14px 16px",
                            background: isSelected ? "var(--accent-glow)" : "var(--bg)",
                            border: isSelected ? "1.5px solid var(--accent2)" : "1px solid var(--border)",
                            borderRadius: 12,
                            color: isSelected ? "var(--accent2)" : "var(--text2)",
                            fontSize: 13,
                            fontWeight: 500,
                            cursor: "pointer",
                            transition: "all .2s",
                            textAlign: "left",
                          }}
                        >
                          <Icon size={16} />
                          {uc.label}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="form-row" style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
                  <div className="form-group">
                    <label htmlFor="name">Name *</label>
                    <input
                      id="name"
                      name="name"
                      type="text"
                      placeholder="Jane Smith"
                      value={form.name}
                      onChange={handleChange}
                      required
                      style={{
                        width: "100%",
                        padding: "14px 16px",
                        background: "var(--bg)",
                        border: "1px solid var(--border)",
                        borderRadius: 10,
                        color: "var(--text)",
                        fontSize: 15,
                        outline: "none",
                        transition: "border-color .2s",
                      }}
                    />
                  </div>
                  <div className="form-group">
                    <label htmlFor="email">Work Email *</label>
                    <input
                      id="email"
                      name="email"
                      type="email"
                      placeholder="jane@company.com"
                      value={form.email}
                      onChange={handleChange}
                      required
                      style={{
                        width: "100%",
                        padding: "14px 16px",
                        background: "var(--bg)",
                        border: "1px solid var(--border)",
                        borderRadius: 10,
                        color: "var(--text)",
                        fontSize: 15,
                        outline: "none",
                        transition: "border-color .2s",
                      }}
                    />
                  </div>
                </div>

                <div className="form-group">
                  <label htmlFor="company">Company</label>
                  <input
                    id="company"
                    name="company"
                    type="text"
                    placeholder="Acme Corp"
                    value={form.company}
                    onChange={handleChange}
                    style={{
                      width: "100%",
                      padding: "14px 16px",
                      background: "var(--bg)",
                      border: "1px solid var(--border)",
                      borderRadius: 10,
                      color: "var(--text)",
                      fontSize: 15,
                      outline: "none",
                      transition: "border-color .2s",
                    }}
                  />
                </div>

                <div className="form-group">
                  <label htmlFor="message">
                    {selectedUseCase?.value === "trial" ? "Tell us about your team (optional)" : "Message (optional)"}
                  </label>
                  <textarea
                    id="message"
                    name="message"
                    rows={4}
                    placeholder={
                      selectedUseCase?.value === "trial"
                        ? "Team size, tech stack, current security tools..."
                        : "How can we help you?"
                    }
                    value={form.message}
                    onChange={handleChange}
                    style={{
                      resize: "vertical",
                      width: "100%",
                      padding: "14px 16px",
                      background: "var(--bg)",
                      border: "1px solid var(--border)",
                      borderRadius: 10,
                      color: "var(--text)",
                      fontSize: 15,
                      outline: "none",
                      transition: "border-color .2s",
                      fontFamily: "inherit",
                    }}
                  />
                </div>

                {error && (
                  <p style={{ color: "var(--rose)", fontSize: 13, marginBottom: 12, padding: "10px 14px", background: "var(--rose-glow)", borderRadius: 8 }}>
                    {error}
                  </p>
                )}

                <button
                  type="submit"
                  className="form-submit"
                  disabled={loading}
                  style={{
                    width: "100%",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    gap: 8,
                    padding: "16px 24px",
                    background: "var(--accent)",
                    border: "none",
                    borderRadius: 12,
                    color: "#fff",
                    fontSize: 15,
                    fontWeight: 600,
                    cursor: loading ? "not-allowed" : "pointer",
                    opacity: loading ? 0.7 : 1,
                    transition: "all .2s",
                  }}
                >
                  {loading ? (
                    <>
                      <Loader size={18} className="animate-spin" />
                      Sending...
                    </>
                  ) : (
                    <>
                      {selectedUseCase?.value === "trial" ? "Request Trial Access" : "Send Message"}
                      <ArrowRight size={18} />
                    </>
                  )}
                </button>

                <p style={{ fontSize: 12, color: "var(--text3)", textAlign: "center", marginTop: 16, lineHeight: 1.6 }}>
                  We&apos;ll only use this information to respond to your inquiry and coordinate next steps.
                </p>
              </form>
            )}
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="land-footer">
        <div className="footer-bottom" style={{ borderTop: "1px solid var(--border)", paddingTop: 24 }}>
          <span>&copy; 2026 CognitivTrust, Inc. All rights reserved.</span>
          <div className="footer-socials">
            <Link href="/">Home</Link>
            <Link href="/#pricing">Pricing</Link>
            <Link href="/docs/">Docs</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}

export default function ContactPage() {
  return (
    <Suspense fallback={
      <div style={{ background: "var(--bg)", color: "var(--text)", minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center" }}>
        <Loader size={32} className="animate-spin" style={{ color: "var(--accent2)" }} />
      </div>
    }>
      <ContactPageContent />
    </Suspense>
  );
}
