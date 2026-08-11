"use client";

import { useState } from "react";
import Link from "next/link";
import Image from "next/image";
import { ArrowRight, ArrowLeft, Menu, X } from "lucide-react";

interface NavigationProps {
  showBackButton?: boolean;
  backHref?: string;
  backLabel?: string;
  onStartTrial?: () => void;
}


export default function Navigation({
  showBackButton = false,
  backHref = "/",
  backLabel = "Back to Home",
  onStartTrial
}: NavigationProps) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const handleStartTrial = () => {
    if (onStartTrial) {
      onStartTrial();
    } else {
      window.location.href = "/contact?intent=trial";
    }
  };

  return (
    <nav className="land-nav scrolled">
      <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
        {showBackButton && (
          <Link
            href={backHref}
            className="nav-back-btn"
            style={{
              display: "flex",
              alignItems: "center",
              gap: 6,
              padding: "8px 14px",
              borderRadius: 8,
              background: "var(--surface)",
              border: "1px solid var(--border)",
              color: "var(--text2)",
              fontSize: 13,
              fontWeight: 500,
              textDecoration: "none",
              transition: "all .2s",
            }}
          >
            <ArrowLeft size={14} />
            <span className="back-label">{backLabel}</span>
          </Link>
        )}
        <Link href="/" className="land-nav-logo">
          <div className="mark">
            <Image src="/ct_logo_icon.svg" alt="CT" width={36} height={36} />
          </div>
          <span className="wordmark">CognitivTrust</span>
        </Link>
      </div>

      <div className="land-nav-links">
        <Link href="/#how">How It Works</Link>
        <Link href="/#integrations">Integrations</Link>
        <Link href="/#features">Features</Link>
        <Link href="/#pricing">Pricing</Link>
        <Link href="/docs">Docs</Link>
      </div>

      <div className="land-nav-right">
        <button className="nav-cta" onClick={handleStartTrial}>
          Start Trial <ArrowRight size={14} />
        </button>
        <button
          className="mobile-menu-btn"
          onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
          aria-label="Toggle menu"
        >
          {mobileMenuOpen ? <X size={24} /> : <Menu size={24} />}
        </button>
      </div>

      {/* Mobile Menu */}
      {mobileMenuOpen && (
        <div className="mobile-menu">
          <Link href="/#how" onClick={() => setMobileMenuOpen(false)}>How It Works</Link>
          <Link href="/#integrations" onClick={() => setMobileMenuOpen(false)}>Integrations</Link>
          <Link href="/#features" onClick={() => setMobileMenuOpen(false)}>Features</Link>
          <Link href="/#pricing" onClick={() => setMobileMenuOpen(false)}>Pricing</Link>
          <Link href="/docs" onClick={() => setMobileMenuOpen(false)}>Docs</Link>
          <Link href="/contact" onClick={() => setMobileMenuOpen(false)}>Contact</Link>
        </div>
      )}
    </nav>
  );
}
