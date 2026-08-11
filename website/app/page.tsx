"use client";

import React, { useState, useEffect, useRef, useCallback } from "react";
import Link from "next/link";
import Image from "next/image";
import {
  Shield, ShieldCheck, ShieldAlert, Lock, GitBranch, GitPullRequest, MessageSquare,
  Terminal, LayoutDashboard, Search, FileText, AlertTriangle, Zap,
  Brain, Network, Eye, BarChart3, Key, Layers, ArrowRight, Check,
  CheckCircle, Clock, Target, Siren, Scan, Globe,
  Fingerprint, Menu, X, Laptop, Code2, Rocket,
} from "lucide-react";

const MORPH_WORDS = ["Slack", "GitHub", "CI/CD", "JIRA", "IDE"];

const FLOAT_WORDS = [
  "STRIDE", "THREAT_MODEL", "CVE-2025", "SAST", "DAST", "SCA", "SBOM",
  "ZERO_TRUST", "PROVENANCE", "CONTEXT_GRAPH", "SEC_VERIFY", "RBAC",
  "SSO", "OAUTH2", "WEBHOOK", "PR_CHECK", "INLINE_REVIEW", "AI_TRIAGE",
  "SOC2", "SHIFT_LEFT", "DEVSECOPS", "SEMGREP", "SNYK", "TRIVY",
  "ISO27001", "OWASP", "MITRE_ATT&CK", "ENCRYPTION", "AUDIT_LOG",
];

const TRUST_ITEMS: { name: string; src: string; logoClass: string }[] = [
  { name: "Meta", src: "/trust/meta.svg", logoClass: "trust-logo--mono" },
  { name: "Google", src: "/trust/google.svg", logoClass: "trust-logo--color" },
  { name: "Deloitte", src: "/trust/deloitte.svg", logoClass: "trust-logo--brand" },
  { name: "Netskope", src: "/trust/netskope.svg", logoClass: "trust-logo--brand" },
  { name: "Splunk", src: "/trust/splunk.svg", logoClass: "trust-logo--mono" },
  { name: "GE", src: "/trust/ge.svg", logoClass: "trust-logo--mono" },
];

const INTEGRATIONS = [
  { icon: MessageSquare, title: "Slack & Teams", desc: "Conversational security bot. Slash commands, thread replies, proactive alerts.", color: "accent", live: true },
  { icon: GitPullRequest, title: "GitHub & GitLab", desc: "PR check runs, inline review comments, security status checks. Auto-generated security summaries.", color: "emerald", live: true },
  { icon: Terminal, title: "VS Code & Cursor", desc: "Real-time inline markers, hover vulnerability details, one-click Secure Code generation.", color: "cyan", live: true },
  { icon: LayoutDashboard, title: "GitHub Actions & CI/CD", desc: "One-line setup. Security gate in your pipeline. Supports GitHub Actions, GitLab CI, Jenkins.", color: "violet", live: true },
  { icon: Layers, title: "JIRA & Linear", desc: "Bidirectional sync. Security stories auto-created from findings. Status flows back automatically.", color: "amber", live: true },
  { icon: Scan, title: "10+ Scanners", desc: "Unified ingestion for Semgrep, Snyk, SonarQube, Trivy, CodeQL, Checkmarx, and more.", color: "rose", live: true },
  { icon: FileText, title: "Confluence & Notion", desc: "Design doc scanning. Auto-extract security requirements and generate threat considerations.", color: null, live: false },
  { icon: Siren, title: "PagerDuty & OpsGenie", desc: "Incident enrichment. Auto-correlate production alerts with known vulnerabilities.", color: null, live: false },
];

const FEATURES = [
  { icon: Shield, title: "Threat Modeling as Code", desc: "Our Threat Modeling Agent generates and updates threat models automatically from your architecture. STRIDE-based analysis that evolves with every PR.", color: "accent" },
  { icon: LayoutDashboard, title: "One-Line CI/CD Gate", desc: "Drop a single line into your pipeline config. CognitivTrust becomes a security gate that blocks critical issues and fast-tracks clean builds.", color: "cyan" },
  { icon: BarChart3, title: "Executive Dashboards", desc: "When leadership needs the big picture, it's there. Risk scores, trends, agent activity, and board-ready PDF exports.", color: "emerald" },
  { icon: Search, title: "Unified Scanner Triage", desc: "Ingest results from 10+ scanners into one intelligent triage view. AI-powered deduplication and risk-based prioritization.", color: "violet" },
  { icon: Network, title: "SDLC Security Memory", desc: "A living intelligence layer connecting code changes, discussions, tickets, deployments, and incidents. Full provenance trail.", color: "amber" },
  { icon: Lock, title: "Zero Trust by Default", desc: "SOC 2 Type II compliant. SSO/SAML, RBAC, audit logs, and data residency options. Built for regulated industries from day one.", color: "rose" },
];

const PRICING = [
  {
    name: "Early Stage", amount: "Free", period: "For fast moving engineering teams",
    features: ["Up to 5 users", "Up to 50 repositories", "CT MCP Server in IDE", "Code Assessment", "GitHub integration", "Per-user usage limits", "Email support"],
    cta: "Contact Sales", featured: false,
  },
  {
    name: "Growth", amount: "$5000", amountSuffix: "/month", period: "For growing teams with advanced needs",
    features: ["Up to 20 users", "500 repositories", "All Agentic SDLC Agents", "Custom roles & RBAC", "Flexible Per-user usage limits", "Priority support", "API access"],
    cta: "Contact Sales", featured: true,
  },
  {
    name: "Enterprise", amount: "Custom", period: "For large organizations",
    features: ["Unlimited users", "Unlimited repositories", "All Agentic SDLC Agents", "SSO integration", "Custom usage limits", "Dedicated support", "SLA guarantee"],
    cta: "Contact Sales", featured: false,
  },
];


function useScrollReveal() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const obs = new IntersectionObserver(
      ([entry]) => { if (entry.isIntersecting) { el.classList.add("visible"); obs.disconnect(); } },
      { threshold: 0.05 }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, []);
  return ref;
}

function Reveal({ children, className = "", delay = 0 }: { children: React.ReactNode; className?: string; delay?: number }) {
  const ref = useScrollReveal();
  const delayClass = delay ? `reveal-delay-${delay}` : "";
  return <div ref={ref} className={`reveal ${delayClass} ${className}`}>{children}</div>;
}

function WordMorph() {
  const [index, setIndex] = useState(0);
  const [state, setState] = useState<"active" | "exit" | "enter">("active");
  const containerRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const interval = setInterval(() => {
      setState("exit");
      setTimeout(() => {
        setIndex((i) => (i + 1) % MORPH_WORDS.length);
        setState("enter");
        requestAnimationFrame(() => {
          requestAnimationFrame(() => setState("active"));
        });
      }, 400);
    }, 2800);
    return () => clearInterval(interval);
  }, []);

  return (
    <span className="word-morph" ref={containerRef}>
      <span className={`wm-word ${state}`}>{MORPH_WORDS[index]}</span>
    </span>
  );
}

function HeroFloatingWords() {
  const layerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const layer = layerRef.current;
    if (!layer) return;
    const container = layer;
    const colors = ["var(--accent)", "var(--cyan)", "var(--emerald)", "var(--violet)", "var(--amber)"];

    function spawn() {
      const el = document.createElement("span");
      el.className = "float-word";
      el.textContent = FLOAT_WORDS[Math.floor(Math.random() * FLOAT_WORDS.length)];
      el.style.left = Math.random() * 90 + "%";
      el.style.top = Math.random() * 80 + 10 + "%";
      el.style.fontSize = (10 + Math.random() * 6) + "px";
      el.style.animationDuration = (8 + Math.random() * 12) + "s";
      el.style.animationDelay = Math.random() * 2 + "s";
      el.style.color = colors[Math.floor(Math.random() * colors.length)];
      container.appendChild(el);
      setTimeout(() => el.remove(), 22000);
    }

    for (let i = 0; i < 15; i++) setTimeout(spawn, i * 400);
    const id = setInterval(spawn, 1800);
    return () => clearInterval(id);
  }, []);

  return <div className="hero-float-layer" ref={layerRef} />;
}

const FT_COLORS = [
  { text: "+ Threat Blocked",  rgb: [251,113,133] },
  { text: "+ Risk Mitigated",  rgb: [52,211,153]  },
  { text: "+ Context Added",   rgb: [34,211,238]  },
  { text: "+ Vuln Patched",    rgb: [167,139,250] },
  { text: "+ Dep Verified",    rgb: [251,191,36]  },
  { text: "+ CVE Resolved",    rgb: [99,102,241]  },
  { text: "+ SBOM Validated",  rgb: [56,189,248]  },
];

interface ShieldRefsType {
  svgEl: SVGSVGElement | null;
  groupEl: SVGGElement | null;
  glowOuter: HTMLDivElement | null;
  glowRing: HTMLDivElement | null;
}

function HeroCanvas({ shieldRefs }: { shieldRefs: React.MutableRefObject<ShieldRefsType> }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const nodesRef = useRef<Array<{
    x: number; y: number; vx: number; vy: number;
    homeX: number; homeY: number; r: number; baseR: number;
    cluster: number; dead: boolean; color: string;
  }>>([]);
  const mouseRef = useRef({ x: -1000, y: -1000 });
  const shieldPowerRef = useRef(0);
  const renderedPowerRef = useRef(0);
  const floatTextsRef = useRef<Array<{ x: number; y: number; alpha: number; text: string; rgb: number[] }>>([]);
  const ripplesRef = useRef<Array<{ x: number; y: number; radius: number; maxRadius: number; color: string }>>([]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    let animId: number;

    function resize() {
      if (!canvas) return;
      const parent = canvas.parentElement;
      if (!parent) return;
      canvas.width = parent.offsetWidth;
      canvas.height = parent.offsetHeight;
    }
    resize();
    window.addEventListener("resize", resize);

    const galaxies = [
      { x: 0.12, y: 0.25, label: "Threats" },
      { x: 0.88, y: 0.22, label: "Vulns" },
      { x: 0.15, y: 0.78, label: "Risks" },
      { x: 0.85, y: 0.75, label: "CVEs" },
      { x: 0.5,  y: 0.12, label: "Bugs" },
      { x: 0.5,  y: 0.88, label: "Deps" },
    ];

    function createNodes() {
      if (!canvas) return;
      const nodes: typeof nodesRef.current = [];
      const perCluster = Math.max(6, Math.min(12, Math.floor(window.innerWidth / 160)));
      galaxies.forEach((g, ci) => {
        const cx = canvas.width * g.x;
        const cy = canvas.height * g.y;
        for (let i = 0; i < perCluster; i++) {
          const angle = Math.random() * Math.PI * 2;
          const dist = 30 + Math.random() * 80;
          const sr = Math.random();
          const r = sr < 0.3 ? 1 + Math.random() * 0.8 : sr < 0.7 ? 1.8 + Math.random() * 1.2 : 3 + Math.random() * 1.5;
          nodes.push({
            x: cx + Math.cos(angle) * dist, y: cy + Math.sin(angle) * dist,
            vx: (Math.random() - 0.5) * 0.15, vy: (Math.random() - 0.5) * 0.15,
            homeX: cx, homeY: cy, r, baseR: r, cluster: ci, dead: false,
            color: ["#ef4444", "#f97316", "#f43f5e", "#fbbf24"][Math.floor(Math.random() * 4)],
          });
        }
      });
      nodesRef.current = nodes;
    }
    createNodes();

    function updateShieldDOM(p: number) {
      const { svgEl, groupEl, glowOuter, glowRing } = shieldRefs.current || {};
      if (!svgEl || !groupEl) return;

      const scaleVal = 1 + p * 0.45;
      groupEl.setAttribute("transform", `translate(50,48) scale(${1.8 * scaleVal})`);

      const glowR = 18 + p * 90;
      const glowA = Math.min(p * 0.6, 0.55);
      const eMix = Math.min(p * 0.85, 0.8);
      const r = Math.round(99 + (52 - 99) * eMix);
      const g = Math.round(102 + (211 - 102) * eMix);
      const b = Math.round(241 + (153 - 241) * eMix);

      svgEl.style.filter =
        `drop-shadow(0 0 ${glowR}px rgba(${r},${g},${b},${glowA}))` +
        ` drop-shadow(0 0 ${glowR * 0.5}px rgba(${r},${g},${b},${glowA * 0.6}))` +
        ` drop-shadow(0 0 ${glowR * 1.8}px rgba(${r},${g},${b},${glowA * 0.25}))`;

      if (glowOuter) {
        glowOuter.style.background = `radial-gradient(ellipse at 50% 40%, rgba(${r},${g},${b},${0.06 + p * 0.2}) 0%, rgba(${r},${g},${b},${p * 0.05}) 50%, transparent 75%)`;
        glowOuter.style.inset = `${-50 - p * 60}px`;
      }
      if (glowRing) {
        glowRing.style.borderColor = `rgba(${r},${g},${b},${0.05 + p * 0.25})`;
        glowRing.style.inset = `${-25 - p * 35}px`;
        glowRing.style.boxShadow =
          `0 0 ${12 + p * 50}px rgba(${r},${g},${b},${p * 0.18}),` +
          ` inset 0 0 ${8 + p * 30}px rgba(${r},${g},${b},${p * 0.08})`;
      }

      if (p < 0.01) {
        const breathe = 1 + Math.sin(Date.now() * 0.0008) * 0.025;
        groupEl.setAttribute("transform", `translate(50,48) scale(${1.8 * breathe})`);
        svgEl.style.filter = "drop-shadow(0 0 16px rgba(99,102,241,.08))";
      }
    }

    function draw() {
      if (!canvas || !ctx) return;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const nodes = nodesRef.current;
      const m = mouseRef.current;
      const floatTexts = floatTextsRef.current;
      const ripples = ripplesRef.current;
      const GRAVITY_RANGE = 120;
      const EVENT_HORIZON = 18;

      galaxies.forEach((g) => {
        const cx = canvas.width * g.x;
        const cy = canvas.height * g.y;
        const grad = ctx.createRadialGradient(cx, cy, 10, cx, cy, 110);
        grad.addColorStop(0, "rgba(239,68,68,.025)");
        grad.addColorStop(1, "transparent");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.arc(cx, cy, 110, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = "rgba(239,68,68,.05)";
        ctx.font = '600 9px "JetBrains Mono", monospace';
        ctx.textAlign = "center";
        ctx.fillText(g.label, cx, cy - 85);
        ctx.textAlign = "start";
      });

      for (let i = 0; i < nodes.length; i++) {
        const n = nodes[i];
        const homeX = canvas.width * galaxies[n.cluster].x;
        const homeY = canvas.height * galaxies[n.cluster].y;
        n.homeX = homeX; n.homeY = homeY;

        if (n.dead) {
          const hd = Math.hypot(m.x - homeX, m.y - homeY);
          if (hd > 130) {
            const a = Math.random() * Math.PI * 2;
            const sd = 35 + Math.random() * 65;
            n.x = homeX + Math.cos(a) * sd;
            n.y = homeY + Math.sin(a) * sd;
            n.r = n.baseR; n.dead = false;
            n.vx = (Math.random() - 0.5) * 0.12;
            n.vy = (Math.random() - 0.5) * 0.12;
          }
          continue;
        }

        const dx = n.x - m.x, dy = n.y - m.y;
        const dist = Math.sqrt(dx * dx + dy * dy);
        const hdx = homeX - n.x, hdy = homeY - n.y;
        const hDist = Math.sqrt(hdx * hdx + hdy * hdy);
        if (hDist > 90) {
          const p = (hDist - 90) * 0.0006;
          n.vx += (hdx / hDist) * p;
          n.vy += (hdy / hDist) * p;
        }

        if (dist < GRAVITY_RANGE && dist > 1) {
          const ndx = dx / dist, ndy = dy / dist;
          const t = 1 - dist / GRAVITY_RANGE;
          const gravity = 0.5 + t * 3.0;
          const orbital = 0.8 + t * 2.5;
          n.vx += -ndx * gravity + -ndy * orbital;
          n.vy += -ndy * gravity + ndx * orbital;
          const spd = Math.sqrt(n.vx * n.vx + n.vy * n.vy);
          const maxSpd = 4 + (1 - t) * 3;
          if (spd > maxSpd) { n.vx = (n.vx / spd) * maxSpd; n.vy = (n.vy / spd) * maxSpd; }
          n.vx *= 0.95 - t * 0.04;
          n.vy *= 0.95 - t * 0.04;
          n.r = n.baseR * (1 - t * 0.7);

          if (dist < EVENT_HORIZON) {
            shieldPowerRef.current = Math.min(shieldPowerRef.current + 0.2, 1.0);
            if (floatTexts.length < 3) {
              const pick = FT_COLORS[Math.floor(Math.random() * FT_COLORS.length)];
              const yOff = floatTexts.length * -18;
              floatTexts.push({ x: n.x + 16, y: n.y - 14 + yOff, alpha: 1.4, text: pick.text, rgb: pick.rgb });
            }
            n.r = 0; n.dead = true; continue;
          }
        }

        if (n.dead) continue;

        n.x += n.vx; n.y += n.vy;
        n.vx *= 0.97; n.vy *= 0.97;
        n.vx += (Math.random() - 0.5) * 0.02;
        n.vy += (Math.random() - 0.5) * 0.02;
        if (n.x < 0 || n.x > canvas.width) n.vx *= -1;
        if (n.y < 0 || n.y > canvas.height) n.vy *= -1;

        for (let j = i + 1; j < nodes.length; j++) {
          const o = nodes[j];
          if (o.dead || o.cluster !== n.cluster) continue;
          const cd = Math.hypot(n.x - o.x, n.y - o.y);
          if (cd < 100) {
            ctx.beginPath(); ctx.moveTo(n.x, n.y); ctx.lineTo(o.x, o.y);
            ctx.strokeStyle = `rgba(239,68,68,${(1 - cd / 100) * 0.1})`;
            ctx.lineWidth = 0.5; ctx.stroke();
          }
        }

        if (dist < GRAVITY_RANGE && dist > EVENT_HORIZON) {
          const speed = Math.sqrt(n.vx * n.vx + n.vy * n.vy);
          const proximity = 1 - dist / GRAVITY_RANGE;
          const streakLen = Math.min(speed * (3 + proximity * 18), 35);
          const angle = Math.atan2(n.vy, n.vx);
          const tailX = n.x - Math.cos(angle) * streakLen;
          const tailY = n.y - Math.sin(angle) * streakLen;
          const sGrad = ctx.createLinearGradient(tailX, tailY, n.x, n.y);
          sGrad.addColorStop(0, "rgba(0,0,0,0)");
          sGrad.addColorStop(1, n.color);
          ctx.beginPath(); ctx.moveTo(tailX, tailY); ctx.lineTo(n.x, n.y);
          ctx.strokeStyle = sGrad;
          ctx.globalAlpha = 0.4 + proximity * 0.5;
          ctx.lineWidth = Math.max(n.r * 1.2, 0.6);
          ctx.stroke();
          ctx.beginPath();
          ctx.arc(n.x, n.y, Math.max(n.r, 0.5), 0, Math.PI * 2);
          ctx.fillStyle = n.color;
          ctx.globalAlpha = 0.6 + proximity * 0.4;
          ctx.fill();
          ctx.globalAlpha = 1;
        } else {
          const brightness = Math.min(n.r / n.baseR, 1);
          ctx.beginPath();
          ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2);
          ctx.fillStyle = n.color;
          ctx.globalAlpha = 0.3 + brightness * 0.4;
          ctx.fill();
          if (n.r > 2) {
            ctx.beginPath();
            ctx.arc(n.x, n.y, n.r + 3, 0, Math.PI * 2);
            ctx.fillStyle = n.color;
            ctx.globalAlpha = 0.06;
            ctx.fill();
          }
          ctx.globalAlpha = 1;
        }
      }

      const nearbyCount = nodes.filter(n => !n.dead && Math.hypot(n.x - m.x, n.y - m.y) < GRAVITY_RANGE).length;
      if (nearbyCount > 0) {
        const intensity = Math.min(nearbyCount / 8, 1);
        const diskGrad = ctx.createRadialGradient(m.x, m.y, 2, m.x, m.y, 50);
        diskGrad.addColorStop(0, `rgba(0,0,0,${0.3 * intensity})`);
        diskGrad.addColorStop(0.3, `rgba(99,102,241,${0.08 * intensity})`);
        diskGrad.addColorStop(0.7, `rgba(239,68,68,${0.04 * intensity})`);
        diskGrad.addColorStop(1, "transparent");
        ctx.fillStyle = diskGrad;
        ctx.beginPath();
        ctx.arc(m.x, m.y, 50, 0, Math.PI * 2);
        ctx.fill();
      }

      for (let i = floatTexts.length - 1; i >= 0; i--) {
        const ft = floatTexts[i];
        const a = Math.min(ft.alpha, 1);
        const [cr, cg, cb] = ft.rgb;
        ctx.fillStyle = `rgba(${cr},${cg},${cb},${a})`;
        ctx.font = '600 13px "JetBrains Mono", monospace';
        ctx.fillText(ft.text, ft.x, ft.y);
        ft.y -= 0.6;
        ft.alpha -= 0.018;
        if (ft.alpha <= 0) floatTexts.splice(i, 1);
      }

      for (let i = ripples.length - 1; i >= 0; i--) {
        const rp = ripples[i];
        rp.radius += 4;
        if (rp.radius > rp.maxRadius) { ripples.splice(i, 1); continue; }
        ctx.beginPath();
        ctx.arc(rp.x, rp.y, rp.radius, 0, Math.PI * 2);
        ctx.strokeStyle = rp.color;
        ctx.globalAlpha = (1 - rp.radius / rp.maxRadius) * 0.4;
        ctx.lineWidth = 2;
        ctx.stroke();
        ctx.globalAlpha = 1;
        nodes.forEach(n => {
          if (n.dead) return;
          const rdx = n.x - rp.x, rdy = n.y - rp.y;
          const rd = Math.sqrt(rdx * rdx + rdy * rdy);
          if (Math.abs(rd - rp.radius) < 20 && rd > 0) {
            n.vx += (rdx / rd) * 2.5;
            n.vy += (rdy / rd) * 2.5;
          }
        });
      }

      const ocx = canvas.width / 2, ocy = canvas.height / 2;
      const orbitBase = Math.max(window.innerWidth * 0.35, Math.min(ocx, ocy) * 0.95);
      ctx.beginPath();
      ctx.ellipse(ocx, ocy, orbitBase, orbitBase * 0.55, 0, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(99,102,241,0.05)";
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 8]);
      ctx.stroke();
      ctx.setLineDash([]);

      shieldPowerRef.current = Math.max(shieldPowerRef.current - 0.0015, 0);
      renderedPowerRef.current += (shieldPowerRef.current - renderedPowerRef.current) * 0.05;
      updateShieldDOM(renderedPowerRef.current);

      animId = requestAnimationFrame(draw);
    }
    draw();

    return () => {
      cancelAnimationFrame(animId);
      window.removeEventListener("resize", resize);
    };
  }, [shieldRefs]);

  const handleMouseMove = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = canvasRef.current?.parentElement?.getBoundingClientRect();
    if (rect) {
      mouseRef.current = { x: e.clientX - rect.left, y: e.clientY - rect.top };
    }
  }, []);

  const handleClick = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return;
    const cx = e.clientX - rect.left;
    const cy = e.clientY - rect.top;
    const colors = ["#6366f1", "#22d3ee", "#34d399"];
    ripplesRef.current.push({ x: cx, y: cy, radius: 0, maxRadius: 300, color: colors[Math.floor(Math.random() * 3)] });
    shieldPowerRef.current = Math.min(shieldPowerRef.current + 0.15, 1.0);
  }, []);

  return <canvas ref={canvasRef} className="hero-canvas" onMouseMove={handleMouseMove} onClick={handleClick} />;
}

function CustomCursor() {
  const dotRef = useRef<HTMLDivElement>(null);
  const ringRef = useRef<HTMLDivElement>(null);
  const glowRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const isTouch = window.matchMedia("(max-width: 1024px)").matches || "ontouchstart" in window;
    if (isTouch) return;

    const dotEl = dotRef.current;
    const ringEl = ringRef.current;
    const glowElRef = glowRef.current;
    if (!dotEl || !ringEl || !glowElRef) return;

    // Create stable non-null aliases for closures
    const dot = dotEl;
    const ring = ringEl;
    const glowEl = glowElRef;

    let mouseX = 0, mouseY = 0, ringX = 0, ringY = 0, glowX = 0, glowY = 0;
    let animId: number;
    let isClicking = false;

    const onMove = (e: MouseEvent) => {
      mouseX = e.clientX; mouseY = e.clientY;
      dot.style.left = mouseX - 4 + "px";
      dot.style.top = mouseY - 4 + "px";
    };

    const onClick = () => {
      isClicking = true;
      dot.style.transform = "scale(0.6)";
      ring.style.transform = "translate(-50%, -50%) scale(0.85)";

      setTimeout(() => {
        isClicking = false;
        dot.style.transform = "scale(1)";
        ring.style.transform = "translate(-50%, -50%) scale(1)";
      }, 150);

      const ripple = document.createElement("div");
      ripple.style.cssText = `
        position: fixed;
        width: 4px;
        height: 4px;
        border-radius: 50%;
        background: var(--accent2);
        pointer-events: none;
        z-index: 9997;
        left: ${mouseX}px;
        top: ${mouseY}px;
        transform: translate(-50%, -50%);
        animation: cursorRipple 0.6s ease-out forwards;
      `;
      document.body.appendChild(ripple);
      setTimeout(() => ripple.remove(), 600);
    };

    function animate() {
      ringX += (mouseX - ringX) * 0.15;
      ringY += (mouseY - ringY) * 0.15;
      glowX += (mouseX - glowX) * 0.08;
      glowY += (mouseY - glowY) * 0.08;
      ring.style.left = ringX + "px";
      ring.style.top = ringY + "px";
      if (!isClicking) {
        ring.style.transform = "translate(-50%, -50%)";
      }
      glowEl.style.left = glowX - 100 + "px";
      glowEl.style.top = glowY - 100 + "px";
      animId = requestAnimationFrame(animate);
    }

    document.addEventListener("mousemove", onMove);
    document.addEventListener("click", onClick);
    animate();

    const hoverables = document.querySelectorAll("a, button, .int-card, .feat-card, .how-step, .price-card, .problem-item, .devex-feat, .metric-card");
    const enterFn = () => {
      ring.classList.add("hover");
      dot.style.transform = "scale(1.5)";
      dot.style.background = "var(--cyan)";
    };
    const leaveFn = () => {
      ring.classList.remove("hover");
      if (!isClicking) {
        dot.style.transform = "scale(1)";
      }
      dot.style.background = "var(--accent2)";
    };
    hoverables.forEach((el) => {
      el.addEventListener("mouseenter", enterFn);
      el.addEventListener("mouseleave", leaveFn);
    });

    const style = document.createElement("style");
    style.textContent = `
      @keyframes cursorRipple {
        0% { opacity: 1; transform: translate(-50%, -50%) scale(1); }
        100% { opacity: 0; transform: translate(-50%, -50%) scale(25); }
      }
    `;
    document.head.appendChild(style);

    return () => {
      cancelAnimationFrame(animId);
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("click", onClick);
      hoverables.forEach((el) => {
        el.removeEventListener("mouseenter", enterFn);
        el.removeEventListener("mouseleave", leaveFn);
      });
      style.remove();
    };
  }, []);

  return (
    <>
      <div className="cursor-dot" ref={dotRef} />
      <div className="cursor-ring" ref={ringRef} />
      <div className="cursor-glow" ref={glowRef} />
    </>
  );
}

const ORBIT_TOOLS = [
  { icon: GitBranch, label: "Git" },
  { icon: MessageSquare, label: "Chat" },
  { icon: Terminal, label: "Cursor" },
  { icon: LayoutDashboard, label: "CI/CD" },
  { icon: FileText, label: "JIRA" },
  { icon: Scan, label: "Scanners" },
];

function OrbitIcons({ heroRef }: { heroRef: React.RefObject<HTMLElement | null> }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const iconRefs = useRef<(HTMLDivElement | null)[]>([]);

  useEffect(() => {
    const container = containerRef.current;
    const hero = heroRef.current;
    if (!container || !hero) return;

    let cx = window.innerWidth / 2;
    let cy = window.innerHeight / 2;
    let baseRadius = Math.max(window.innerWidth * 0.35, Math.min(cx, cy) * 0.95);
    let omx = cx, omy = cy;
    let animId: number;

    const orbitData = iconRefs.current.map((_, i) => ({
      angle: (i / ORBIT_TOOLS.length) * Math.PI * 2,
      radiusX: baseRadius,
      radiusY: baseRadius * 0.55,
      speed: 0.0006,
      mx: 0, my: 0, scale: 1,
    }));

    const onMove = (e: MouseEvent) => {
      const rect = hero.getBoundingClientRect();
      omx = e.clientX - rect.left;
      omy = e.clientY - rect.top;
    };
    hero.addEventListener("mousemove", onMove);

    function animate() {
      orbitData.forEach((d, i) => {
        const el = iconRefs.current[i];
        if (!el) return;
        d.angle += d.speed;
        const bx = cx + Math.cos(d.angle) * d.radiusX;
        const by = cy + Math.sin(d.angle) * d.radiusY;
        const dx = omx - bx, dy = omy - by;
        const dist = Math.sqrt(dx * dx + dy * dy);
        const pull = Math.max(0, 1 - dist / 250);
        d.mx += (dx * pull * 0.15 - d.mx) * 0.08;
        d.my += (dy * pull * 0.15 - d.my) * 0.08;
        const targetScale = el.matches(":hover") ? 1.3 : 1;
        d.scale += (targetScale - d.scale) * 0.15;
        el.style.transform = `translate(${bx + d.mx - 22}px, ${by + d.my - 22}px) scale(${d.scale})`;
        el.style.opacity = String(0.7 + pull * 0.3);
      });
      animId = requestAnimationFrame(animate);
    }
    animate();

    const onResize = () => {
      cx = window.innerWidth / 2;
      cy = window.innerHeight / 2;
      baseRadius = Math.max(window.innerWidth * 0.35, Math.min(cx, cy) * 0.95);
      orbitData.forEach((d) => { d.radiusX = baseRadius; d.radiusY = baseRadius * 0.55; });
    };
    window.addEventListener("resize", onResize);

    return () => {
      cancelAnimationFrame(animId);
      hero.removeEventListener("mousemove", onMove);
      window.removeEventListener("resize", onResize);
    };
  }, [heroRef]);

  return (
    <div className="hero-orbit" ref={containerRef}>
      {ORBIT_TOOLS.map((tool, i) => {
        const Icon = tool.icon;
        return (
          <div
            key={tool.label}
            className="orbit-icon"
            ref={(el) => { iconRefs.current[i] = el; }}
            style={{ opacity: 0 }}
          >
            <Icon size={22} />
            <span className="oi-label">{tool.label}</span>
          </div>
        );
      })}
    </div>
  );
}

function TerminalTypewriter() {
  const [typed, setTyped] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const obs = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) { setTyped(true); obs.disconnect(); }
    }, { threshold: 0.3 });
    obs.observe(el);
    return () => obs.disconnect();
  }, []);

  const lines = [
    { vi: "CT Security Review", dim: " — automated analysis" },
    null,
    { ok: "✓", tx: " Threat model updated for payment flow changes" },
    { ok: "✓", tx: " Dependency audit passed (0 new CVEs)" },
    { wr: "⚠", tx: " SQL injection risk in ", cy: "src/handlers/charge.go:47" },
    { dim: "   Parameterized query recommended. Auto-fix available." },
    null,
    { ok: "✓", tx: " Provenance Enforcement verified all changes" },
    { ok: "✓", tx: " No AI-generated code without human review detected" },
    null,
    { vi: "Agent Actions:" },
    { dim: "  • Created JIRA SEC-1284 for SQL injection finding" },
    { dim: "  • Posted inline comment on charge.go:47" },
    { dim: "  • Notified @security-team in #payments-security" },
    null,
    { pr: "Overall:", wr: " 1 issue requires attention" },
    { dim: "View full analysis →", cursor: true },
  ];

  return (
    <div className="devex-terminal" ref={ref}>
      <div className="term-bar">
        <div className="term-dots">
          <div className="term-dot r" />
          <div className="term-dot y" />
          <div className="term-dot g" />
        </div>
        <span className="term-title">
          <GitPullRequest size={14} />
          your-org/payments-service — Pull Request #482
        </span>
      </div>
      <div className="term-body">
        {lines.map((line, i) => {
          if (!line) return <br key={i} />;
          const delay = i * 180;
          return (
            <div
              key={i}
              className={`ln ${typed ? "typed" : ""}`}
              style={typed ? { transitionDelay: `${delay}ms` } : undefined}
            >
              {line.vi && <span className="vi">{line.vi}</span>}
              {line.pr && <span className="pr">{line.pr}</span>}
              {line.ok && <span className="ok">{line.ok}</span>}
              {line.wr && <span className="wr">{line.wr}</span>}
              {line.tx && <span className="tx">{line.tx}</span>}
              {line.cy && <span className="cy">{line.cy}</span>}
              {line.dim && <span className="dim">{line.dim}</span>}
              {line.cursor && <span className="blink-cursor" />}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function LandingPage() {
  const [navScrolled, setNavScrolled] = useState(false);
  const [scrollProgress, setScrollProgress] = useState(0);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const heroRef = useRef<HTMLElement>(null);
  const heroContentRef = useRef<HTMLDivElement>(null);
  const shieldRefs = useRef<ShieldRefsType>({ svgEl: null, groupEl: null, glowOuter: null, glowRing: null });

  useEffect(() => {
    function onScroll() {
      setNavScrolled(window.scrollY > 40);
      const top = window.scrollY;
      const h = document.documentElement.scrollHeight - window.innerHeight;
      setScrollProgress(h > 0 ? (top / h) * 100 : 0);
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    function initTilt() {
      document.querySelectorAll<HTMLElement>(".tilt-card").forEach((card) => {
        const move = (e: MouseEvent) => {
          const rect = card.getBoundingClientRect();
          const x = (e.clientX - rect.left) / rect.width;
          const y = (e.clientY - rect.top) / rect.height;
          card.style.transform = `perspective(1000px) rotateX(${(0.5 - y) * 12}deg) rotateY(${(x - 0.5) * 12}deg) scale(1.02)`;
        };
        const leave = () => {
          card.style.transform = "perspective(1000px) rotateX(0) rotateY(0) scale(1)";
        };
        card.addEventListener("mousemove", move);
        card.addEventListener("mouseleave", leave);
        (card as HTMLElement & { _cleanup?: () => void })._cleanup = () => {
          card.removeEventListener("mousemove", move);
          card.removeEventListener("mouseleave", leave);
        };
      });
    }

    const timer = setTimeout(initTilt, 500);
    return () => {
      clearTimeout(timer);
      document.querySelectorAll<HTMLElement>(".tilt-card").forEach((c) => (c as HTMLElement & { _cleanup?: () => void })._cleanup?.());
    };
  }, []);

  useEffect(() => {
    const hero = heroRef.current;
    const content = heroContentRef.current;
    if (!hero || !content) return;
    const onMove = (e: MouseEvent) => {
      const rect = hero.getBoundingClientRect();
      const x = (e.clientX - rect.left) / rect.width - 0.5;
      const y = (e.clientY - rect.top) / rect.height - 0.5;
      content.style.transform = `translate(${x * -12}px, ${y * -8}px)`;
    };
    hero.addEventListener("mousemove", onMove);
    return () => hero.removeEventListener("mousemove", onMove);
  }, []);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      const target = e.target as HTMLElement;
      const href = target.closest("a")?.getAttribute("href");
      if (href?.startsWith("#") && href.length > 1) {
        const el = document.querySelector(href);
        if (el) {
          e.preventDefault();
          el.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      }
    };
    document.addEventListener("click", handler);
    return () => document.removeEventListener("click", handler);
  }, []);

  useEffect(() => {
    const buttons = document.querySelectorAll<HTMLElement>(".magnetic-btn, .hero-primary, .hero-secondary, .price-btn, .nav-cta");

    const handlers: Array<{ btn: HTMLElement; onMove: (e: MouseEvent) => void; onEnter: () => void; onLeave: () => void }> = [];

    buttons.forEach((btn) => {
      let btnX = 0, btnY = 0;
      let currentX = 0, currentY = 0;
      let animId: number | null = null;

      const onMove = (e: MouseEvent) => {
        const rect = btn.getBoundingClientRect();
        const centerX = rect.left + rect.width / 2;
        const centerY = rect.top + rect.height / 2;
        const distX = e.clientX - centerX;
        const distY = e.clientY - centerY;
        const distance = Math.sqrt(distX * distX + distY * distY);
        const maxDistance = 100;

        if (distance < maxDistance) {
          const strength = (1 - distance / maxDistance) * 0.35;
          btnX = distX * strength;
          btnY = distY * strength;
        } else {
          btnX = 0;
          btnY = 0;
        }
      };

      const animate = () => {
        currentX += (btnX - currentX) * 0.15;
        currentY += (btnY - currentY) * 0.15;

        if (Math.abs(currentX - btnX) > 0.01 || Math.abs(currentY - btnY) > 0.01) {
          btn.style.transform = `translate(${currentX}px, ${currentY}px)`;
          animId = requestAnimationFrame(animate);
        } else {
          btn.style.transform = `translate(${btnX}px, ${btnY}px)`;
        }
      };

      const onEnter = () => {
        document.addEventListener("mousemove", onMove);
        animate();
      };

      const onLeave = () => {
        document.removeEventListener("mousemove", onMove);
        btnX = 0;
        btnY = 0;
        animate();
        if (animId) cancelAnimationFrame(animId);
      };

      btn.addEventListener("mouseenter", onEnter);
      btn.addEventListener("mouseleave", onLeave);

      handlers.push({ btn, onMove, onEnter, onLeave });
    });

    return () => {
      handlers.forEach(({ btn, onMove, onEnter, onLeave }) => {
        btn.removeEventListener("mouseenter", onEnter);
        btn.removeEventListener("mouseleave", onLeave);
        document.removeEventListener("mousemove", onMove);
      });
    };
  }, []);

  const goToContact = useCallback((intent?: string) => {
    if (intent) {
      window.location.href = `/contact?intent=${intent}`;
    } else {
      window.location.href = "/contact?intent=trial";
    }
  }, []);

  const handlePricingCTA = (plan: typeof PRICING[0]) => {
    if (plan.name === "Enterprise") {
      goToContact("enterprise");
    } else {
      goToContact("sales");
    }
  };

  return (
    <div className="landing-page min-h-screen" style={{ background: "var(--bg)", color: "var(--text)", fontFamily: "'Outfit', sans-serif" }}>
      <CustomCursor />
      <div className="scroll-progress" style={{ width: `${scrollProgress}%` }} />

      {/* ═══ NAV ═══ */}
      <nav className={`land-nav ${navScrolled ? "scrolled" : ""}`}>
        <Link href="/" className="land-nav-logo">
          <div className="mark">
            <Image src="/ct_logo_icon.svg" alt="CT" width={36} height={36} />
          </div>
          <span className="wordmark">CognitivTrust</span>
        </Link>
        <div className="land-nav-links">
          <a href="#how">How It Works</a>
          <a href="#integrations">Integrations</a>
          <a href="#features">Features</a>
          <a href="#pricing">Pricing</a>
          <Link href="/docs" style={{ color: "var(--text)" }}>Docs</Link>
        </div>
        <div className="land-nav-right">
          <button className="nav-cta" onClick={() => goToContact()}>
            Start Free <ArrowRight size={14} />
          </button>
          <button className="mobile-nav-toggle" onClick={() => setMobileMenuOpen(!mobileMenuOpen)} aria-label="Toggle menu">
            {mobileMenuOpen ? <X size={22} /> : <Menu size={22} />}
          </button>
        </div>
      </nav>

      {mobileMenuOpen && (
        <div className="mobile-nav-menu open">
          <a href="#how" onClick={() => setMobileMenuOpen(false)}>How It Works</a>
          <a href="#integrations" onClick={() => setMobileMenuOpen(false)}>Integrations</a>
          <a href="#features" onClick={() => setMobileMenuOpen(false)}>Features</a>
          <a href="#pricing" onClick={() => setMobileMenuOpen(false)}>Pricing</a>
          <button className="nav-cta" style={{ justifyContent: "center" }} onClick={() => { setMobileMenuOpen(false); goToContact(); }}>
            Start Free
          </button>
        </div>
      )}

      {/* ═══ HERO ═══ */}
      <section className="land-hero" ref={heroRef}>
        <div className="hero-bg">
          <HeroCanvas shieldRefs={shieldRefs} />
          <div className="grid-overlay" />
          <div className="hero-scan-line" />
          <div className="hero-shield-pulse">
            <div className="shield-glow-outer" ref={(el) => { shieldRefs.current.glowOuter = el; }} />
            <div className="shield-glow-ring" ref={(el) => { shieldRefs.current.glowRing = el; }} />
            <svg ref={(el) => { shieldRefs.current.svgEl = el; }} viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg" style={{ width: "100%", height: "100%", overflow: "visible", filter: "drop-shadow(0 0 16px rgba(99,102,241,.08))" }}>
              <defs>
                <linearGradient id="shieldFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#818cf8" stopOpacity=".12" />
                  <stop offset="35%" stopColor="#6366f1" stopOpacity=".04" />
                  <stop offset="65%" stopColor="#6366f1" stopOpacity=".06" />
                  <stop offset="100%" stopColor="#818cf8" stopOpacity=".14" />
                </linearGradient>
                <linearGradient id="shieldStroke" x1="0" y1="0" x2="1" y2="1">
                  <stop offset="0%" stopColor="#a78bfa" stopOpacity=".5" />
                  <stop offset="50%" stopColor="#6366f1" stopOpacity=".2" />
                  <stop offset="100%" stopColor="#22d3ee" stopOpacity=".4" />
                </linearGradient>
                <linearGradient id="shieldHighlight" x1=".3" y1="0" x2=".7" y2=".4">
                  <stop offset="0%" stopColor="#fff" stopOpacity=".08" />
                  <stop offset="100%" stopColor="#fff" stopOpacity="0" />
                </linearGradient>
              </defs>
              <g ref={(el) => { shieldRefs.current.groupEl = el; }} transform="translate(50,48) scale(1.8)">
                <path d="M0-18 L-15-10 L-15 4 C-15 14 0 22 0 22 C0 22 15 14 15 4 L15-10 Z" fill="url(#shieldFill)" stroke="url(#shieldStroke)" strokeWidth=".6" strokeLinejoin="round" />
                <path d="M-10-8 Q0-16 10-8 L10 0 Q0-4 -10 0 Z" fill="url(#shieldHighlight)" stroke="none" />
              </g>
            </svg>
          </div>
          <HeroFloatingWords />
          <div className="fade-bottom" />
        </div>

        <OrbitIcons heroRef={heroRef} />

        <div className="hero-content" ref={heroContentRef}>
          {/* ── OLD HERO COPY (commented out) ──
          <h1>
            The Trust Layer for<br />
            <span className="gradient">Autonomous Software Delivery</span>
          </h1>
          <p className="hero-sub">
          CognitivTrust embeds continuous verification directly into{" "}
          <WordMorph />
          <br />
          Close the productivity gap – no context switching, no alerts to triage – just ship enterprise-ready code at AI speed.
          </p>
          ── END OLD HERO COPY ── */}
          <h1>
            Ship AI-generated code <span className="gradient">you can trust.</span>
          </h1>
          <p className="hero-sub">
            Enforce standards at the prompt, not the PR.
            Prevent vulnerabilities at generation, not after merge.
            Ship faster without creating security debt.
          </p>
          <div className="hero-actions">
            <button className="hero-primary" onClick={() => goToContact()}>
              Get Started Free <ArrowRight size={16} />
            </button>
            <a href="#how" className="hero-secondary">See How It Works</a>
          </div>
        </div>
      </section>

      {/* ═══ TRUST MARQUEE ═══ */}
      <div className="trust-marquee">
        <p className="trust-headline">
          Built by Engineers who know what it takes to run enterprise-grade platforms with work
          experience at
        </p>
        <div className="marquee-track">
          {[...TRUST_ITEMS, ...TRUST_ITEMS].map((item, i) => (
            <span key={i} className="trust-item" aria-label={item.name}>
              <img
                className={`trust-logo ${item.logoClass}`}
                src={item.src}
                alt=""
                width={120}
                height={32}
                loading="lazy"
              />
              <span className="trust-name" aria-hidden="true">
                {item.name}
              </span>
            </span>
          ))}
        </div>
      </div>

      {/* ═══ THE PROBLEM ═══ */}
      <section className="land-section problem section-with-wm" id="problem">
        <div className="section-wm wm-top-right wm-rotate">
          <div className="wm-text">DESIGN</div>
        </div>
        <div className="wm-value wm-drift" style={{ top: 20, right: 48 }}>
          <div
            className="wm-value-text wm-value-icon flicker-bulb"
            data-tooltip="Every architectural decision is captured in your security memory. No security-relevant discussion is lost."
          >
            <Shield size={18} style={{ color: "var(--rose)" }} />
            <span>&quot;Context over alerts&quot;</span>
          </div>
        </div>
        <div className="section-wm" style={{ bottom: 20, right: 48 }}>
          <div className="wm-text-sm">THREAT MODEL • STRIDE • REQUIREMENTS • ARCHITECTURE • RISK ASSESSMENT</div>
        </div>
        <Reveal>
          <div className="section-label"><AlertTriangle size={16} /> The Problem</div>
          {/* <h2 className="section-title">Three teams. Three realities. Zero shared context.</h2> */}
          <h2 className="section-title">AI made code cheap. Shipping got expensive.</h2>
          <p className="section-desc">
            Senior engineers are babysitting AI output instead of building.
            PRs are growing. Confidence isn&apos;t.
            Every sprint: more triage, more manual reviews, more fixes.
          </p>

          {/* ── Dev Pipeline Visual ── */}
          <div style={{ marginTop: 40, marginBottom: 8 }}>
            {/* Pipeline row */}
            <div style={{
              display: "flex",
              alignItems: "center",
              gap: 0,
              flexWrap: "wrap",
              rowGap: 16,
            }}>
              {([
                { label: "More Code", Icon: Code2, color: "var(--accent2)", glow: "rgba(129,140,248,.15)", tag: "AI Output" },
                { label: "More PRs", Icon: GitPullRequest, color: "var(--cyan)", glow: "rgba(34,211,238,.12)", tag: "Review Queue" },
                { label: "More Fixes", Icon: AlertTriangle, color: "var(--amber)", glow: "rgba(251,191,36,.14)", tag: "Rework Cycle" },
              ] as { label: string; Icon: React.ElementType; color: string; glow: string; tag: string }[]).map((step) => (
                <React.Fragment key={step.label}>
                  {/* Stage card */}
                  <div style={{
                    flex: "1 1 160px",
                    background: "var(--surface)",
                    border: `1px solid ${step.color}33`,
                    borderRadius: 14,
                    padding: "18px 20px 16px",
                    position: "relative",
                    boxShadow: `0 0 28px ${step.glow}`,
                    minWidth: 140,
                  }}>
                    <div style={{
                      position: "absolute", top: -20, right: -20,
                      width: 60, height: 60, borderRadius: "50%",
                      background: step.color, filter: "blur(36px)", opacity: .25,
                    }} aria-hidden="true" />
                    <div style={{
                      display: "inline-flex", alignItems: "center", justifyContent: "center",
                      width: 48, height: 48, borderRadius: 12,
                      background: `${step.color}18`,
                      border: `1px solid ${step.color}40`,
                      marginBottom: 16,
                    }}>
                      <step.Icon size={22} style={{ color: step.color }} strokeWidth={1.75} />
                    </div>
                    <div style={{
                      fontFamily: "var(--font-display)", fontWeight: 800,
                      fontSize: 19, color: "var(--text)", letterSpacing: "-.3px",
                      marginBottom: 8,
                      lineHeight: 1.2,
                    }}>{step.label}</div>
                    <span style={{
                      fontFamily: "var(--font-mono)", fontSize: 12,
                      fontWeight: 600, letterSpacing: "1.2px",
                      textTransform: "uppercase",
                      padding: "3px 9px", borderRadius: 999,
                      background: `${step.color}12`,
                      color: step.color,
                      border: `1px solid ${step.color}28`,
                    }}>{step.tag}</span>
                  </div>

                  {/* Arrow connector */}
                  <div style={{
                    display: "flex",
                    alignItems: "center", justifyContent: "center",
                    flex: "0 0 44px",
                  }} aria-hidden="true">
                    <div style={{
                      width: 36, height: 2,
                      background: "linear-gradient(90deg, var(--border), var(--border-h))",
                      borderRadius: 2, position: "relative",
                    }}>
                      <div style={{
                        position: "absolute", right: -1, top: "50%",
                        transform: "translateY(-50%)",
                        width: 0, height: 0,
                        borderTop: "5px solid transparent",
                        borderBottom: "5px solid transparent",
                        borderLeft: "7px solid var(--border-h)",
                      }} />
                    </div>
                  </div>
                </React.Fragment>
              ))}

              {/* Final danger card — "Slower Shipping" */}
              <div style={{
                flex: "1 1 170px",
                background: "linear-gradient(135deg, rgba(251,113,133,.08) 0%, rgba(239,68,68,.04) 100%)",
                border: "1.5px solid rgba(251,113,133,.32)",
                borderRadius: 14,
                padding: "18px 20px 16px",
                position: "relative",
                boxShadow: "0 0 40px rgba(251,113,133,.10)",
                minWidth: 150,
              }}>
                <div style={{
                  position: "absolute", top: -20, right: -20,
                  width: 70, height: 70, borderRadius: "50%",
                  background: "var(--rose)", filter: "blur(44px)", opacity: .22,
                }} aria-hidden="true" />
                <div style={{
                  display: "inline-flex", alignItems: "center", justifyContent: "center",
                  width: 48, height: 48, borderRadius: 12,
                  background: "rgba(251,113,133,.14)",
                  border: "1px solid rgba(251,113,133,.28)",
                  marginBottom: 16,
                }}>
                  <Clock size={22} style={{ color: "var(--rose)" }} strokeWidth={1.75} />
                </div>
                <div style={{
                  fontFamily: "var(--font-display)", fontWeight: 800,
                  fontSize: 19, color: "var(--rose)", letterSpacing: "-.3px",
                  marginBottom: 8,
                  lineHeight: 1.2,
                }}>Slower Shipping</div>
                <span style={{
                  fontFamily: "var(--font-mono)", fontSize: 12,
                  fontWeight: 600, letterSpacing: "1.2px",
                  textTransform: "uppercase",
                  padding: "3px 9px", borderRadius: 999,
                  background: "rgba(251,113,133,.08)",
                  color: "var(--rose)",
                  border: "1px solid rgba(251,113,133,.22)",
                }}>RESULT</span>
              </div>
            </div>

            {/* Bottom caption */}
            <p style={{
              fontFamily: "var(--font-mono)", fontSize: 12,
              color: "var(--text3)", marginTop: 18,
              letterSpacing: ".5px",
            }}>
              <span style={{ color: "var(--rose)", marginRight: 6 }}>!</span>
              You&apos;re generating more code. Shipping isn&apos;t keeping pace.
            </p>
          </div>
        </Reveal>
        {/* <Reveal delay={1}>
          <div className="problem-teams">
            <div className="problem-teams-row">
              {[
                { title: "Developers", pill: "Prompt / IDE", desc: "Ship fast, fix later. Developers generate code with AI copilots but have zero visibility into what\u2019s secure \u2014 until a scanner breaks the build days later.", Icon: () => (
                  <span className="pt-icon-stack"><Laptop size={20} strokeWidth={1.75} /><Code2 size={12} strokeWidth={2.25} className="pt-icon-sub" /></span>
                )},
                { title: "Security", pill: "Scan and Review", desc: "Drowning in alerts. Security teams run scans, file tickets, and chase developers across Slack \u2014 only to find the PR already merged without a fix.", Icon: () => <ShieldAlert size={22} strokeWidth={1.75} /> },
                { title: "Deployment", pill: "CI/CD / Release", desc: "Deploy and pray. Release pipelines have no memory of what was flagged, what was fixed, or what was deliberately accepted. Every deploy is a fresh gamble.", Icon: () => <Rocket size={22} strokeWidth={1.75} /> },
              ].map((team, i) => (
                <React.Fragment key={team.title}>
                  {i > 0 && (
                    <div className="pt-zap" aria-hidden="true">
                      <Zap size={18} strokeWidth={2.5} />
                    </div>
                  )}
                  <div className="pt-card">
                    <div className="pt-icon-ring">
                      <team.Icon />
                    </div>
                    <h3 className="pt-name">{team.title}</h3>
                    <span className="pt-pill">{team.pill}</span>
                    <p className="pt-desc">{team.desc}</p>
                  </div>
                </React.Fragment>
              ))}
            </div>
          </div>
        </Reveal> */}
      </section>

      {/* ═══ FIX BEFORE PR ═══ */}
      <section className="land-section section-with-wm" id="fix-before-pr">
        <div className="section-wm wm-top-right wm-rotate">
          <div className="wm-text">GUARDRAIL</div>
        </div>
        <div className="section-wm" style={{ bottom: 20, left: 48 }}>
          <div className="wm-text-sm">SHIFT-LEFT • GUARDRAILS • PRE-GENERATION • INLINE • ZERO REWORK</div>
        </div>
        <Reveal>
          <div className="section-label"><ShieldCheck size={16} /> Fix Before PR</div>
          <h2 className="section-title">Fix code before it hits the PR</h2>
          <p className="section-desc">
            Stop the fix-regenerate loop. CognitivTrust enforces guardrails before code is written.
          </p>
        </Reveal>

          <div className="how-steps">
          <Reveal delay={1}>
            <div className="how-step tilt-card">
              <div className="how-num">01</div>
              <div className="how-step-icon" style={{ background: "var(--accent-glow)" }}>
                <Zap size={20} style={{ color: "var(--accent2)" }} strokeWidth={1.75} />
              </div>
              <h3>Plug in. No workflow changes.</h3>
              <p>Connects to your IDE, repos, CI/CD in minutes. Your team keeps working the same way.</p>
            </div>
          </Reveal>

          <Reveal delay={2}>
            <div className="how-step tilt-card">
              <div className="how-num">02</div>
              <div className="how-step-icon" style={{ background: "var(--cyan-glow)" }}>
                <Brain size={20} style={{ color: "var(--cyan)" }} strokeWidth={1.75} />
              </div>
              <h3>Your AI stops guessing. Starts following your standards.</h3>
              <p>Engineering patterns and security rules get used when code is generated.</p>
            </div>
          </Reveal>

          <Reveal delay={3}>
            <div className="how-step tilt-card">
              <div className="how-num">03</div>
              <div className="how-step-icon" style={{ background: "var(--emerald-glow)" }}>
                <ShieldCheck size={20} style={{ color: "var(--emerald)" }} strokeWidth={1.75} />
              </div>
              <h3>Vulnerable code never makes it into a PR.</h3>
              <p>Guardrails run before generation, not after merge.</p>
            </div>
          </Reveal>
        </div>

        <Reveal delay={4}>
          <p className="section-desc" style={{ marginTop: 24, fontSize: 14 }}>
            No dashboards. No context switching. Works inside your IDE, GitHub, Slack, CI/CD.
          </p>
        </Reveal>
      </section>

      {/* ═══ HOW IT WORKS ═══ */}
      <section className="land-section section-with-wm" id="how" style={{ background: "var(--bg2)", borderTop: "1px solid var(--border)", borderBottom: "1px solid var(--border)" }}>
        <div className="section-wm wm-top-left wm-rotateR">
          <div className="wm-text">ONBOARD</div>
        </div>
        <div className="wm-value wm-drift" style={{ top: 20, right: 48 }}>
          <div
            className="wm-value-text wm-value-icon flicker-bulb"
            data-tooltip="From sign-up to full protection in under 3 minutes. One OAuth flow, automatic repo detection, zero YAML."
          >
            <Zap size={18} style={{ color: "var(--accent2)" }} />
            <span>&quot;Zero friction, full coverage&quot;</span>
          </div>
        </div>
        <div className="section-wm" style={{ bottom: 20, left: 48 }}>
          <div className="wm-text-sm">OAUTH • GITHUB APP • AUTO-DETECT • SECURITY CONTEXT • ZERO CONFIG</div>
        </div>
        <Reveal>
          <div className="section-label"><Zap size={16} /> How It Works</div>
          <div className="section-title">Three clicks. Fully armed.</div>
          <div className="section-desc">CognitivTrust installs in under 3 minutes and starts protecting your codebase immediately. No agents to deploy, no YAML to write.</div>
        </Reveal>
        <div className="how-steps">
          <Reveal delay={1}>
            <div className="how-step tilt-card">
              <div className="how-num">01</div>
              <div className="how-step-icon" style={{ background: "var(--accent-glow)" }}>
                <Key size={20} style={{ color: "var(--accent2)" }} />
              </div>
              <h3>Connect via OAuth</h3>
              <p>Sign in with GitHub or Google. One click. We never store your credentials — just scoped OAuth tokens.</p>
              <div className="how-code">
                <div className="line"><span className="prompt">$</span><span className="cmd">cognitivtrust login --github</span></div>
                <div className="line"><span className="success">✓ Authenticated as @yourorg</span></div>
              </div>
            </div>
          </Reveal>
          <Reveal delay={2}>
            <div className="how-step tilt-card">
              <div className="how-num">02</div>
              <div className="how-step-icon" style={{ background: "var(--cyan-glow)" }}>
                <GitBranch size={20} style={{ color: "var(--cyan)" }} />
              </div>
              <h3>Install GitHub App</h3>
              <p>Authorize the CognitivTrust GitHub App. We auto-detect all repositories and start building your security intelligence.</p>
              <div className="how-code">
                <div className="line"><span className="success">✓</span><span className="cmd"> 47 repos detected</span></div>
                <div className="line"><span className="success">✓</span><span className="cmd"> Context graph building...</span></div>
                <div className="line"><span className="success">✓</span><span className="cmd"> PR checks enabled</span></div>
              </div>
            </div>
          </Reveal>
          <Reveal delay={3}>
            <div className="how-step tilt-card">
              <div className="how-num">03</div>
              <div className="how-step-icon" style={{ background: "var(--emerald-glow)" }}>
                <ShieldCheck size={20} style={{ color: "var(--emerald)" }} />
              </div>
              <h3>You&apos;re Protected</h3>
              <p>CognitivTrust is now active across GitHub, Slack, your IDE, and CI/CD. Security findings appear where your team already works.</p>
              <div className="how-code">
                <div className="line"><span className="comment"># No dashboard needed.</span></div>
                <div className="line"><span className="comment"># We review every PR,</span></div>
                <div className="line"><span className="comment"># respond in Slack,</span></div>
                <div className="line"><span className="comment"># and flag risks in your IDE.</span></div>
              </div>
              <div className="time-badge"><Clock size={14} /> Average setup: 2 min 14 sec</div>
            </div>
          </Reveal>
        </div>
      </section>

      {/* ═══ WHAT YOU GET ═══ */}
      <section className="land-section features section-with-wm" id="what-you-get" style={{ background: "var(--bg)", borderTop: "1px solid var(--border)", borderBottom: "1px solid var(--border)" }}>
        <div className="section-wm wm-top-right wm-rotate">
          <div className="wm-text">OUTCOMES</div>
        </div>
        <div className="section-wm" style={{ bottom: 20, left: 48 }}>
          <div className="wm-text-sm">SHIP-READY • FASTER REVIEWS • ZERO DEBT • FEWER FIXES</div>
        </div>
        <Reveal>
          <div className="section-label"><CheckCircle size={16} /> What You Get</div>
          <h2 className="section-title">What you get:</h2>
          <p className="section-desc" style={{ maxWidth: "none", whiteSpace: "nowrap" }}>
            Every sprint ships faster. Every PR lands cleaner. Every engineer does less triage.
          </p>
        </Reveal>

        <div
          className="feat-grid"
          style={{
            gridTemplateColumns: "repeat(4, 1fr)",
          }}
        >
          {([
            {
              title: "Ship-ready PRs",
              desc: "Code hits review already matching your standards, not flagged after the fact.",
              color: "var(--accent2)",
              glow: "var(--accent-glow)",
              Icon: Rocket,
            },
            {
              title: "Faster reviews",
              desc: "Less time fixing AI output, more time building.",
              color: "var(--cyan)",
              glow: "var(--cyan-glow)",
              Icon: Zap,
            },
            {
              title: "Fewer fix cycles",
              desc: "Vulnerabilities caught at generation, not three sprints later.",
              color: "var(--emerald)",
              glow: "var(--emerald-glow)",
              Icon: ShieldCheck,
            },
            {
              title: "Zero-debt generation",
              desc: "Compliance evidence gets generated automatically, not tracked down later.",
              color: "var(--violet)",
              glow: "var(--violet-glow)",
              Icon: Lock,
            },
          ] as { title: string; desc: string; color: string; glow: string; Icon: React.ElementType }[]).map((item, i) => (
            <Reveal key={item.title} delay={i + 1}>
              <div
                className="feat-card tilt-card"
                style={{
                  display: "flex",
                  flexDirection: "column",
                  justifyContent: "flex-start",
                  padding: "24px 20px",
                  gap: 12,
                  height: "100%",
                  width: "100%",
                }}
              >
                <div className="fc-icon" style={{ background: item.glow }} aria-hidden="true">
                  <item.Icon size={22} style={{ color: item.color }} strokeWidth={1.75} />
                </div>
                <h3 style={{ fontSize: 20, fontWeight: 800, letterSpacing: "-.3px", marginBottom: 0 }}>{item.title}</h3>
                <p style={{ margin: 0, fontSize: 14, lineHeight: 1.65 }}>{item.desc}</p>
              </div>
            </Reveal>
          ))}
        </div>
      </section>

      {/* ═══ INTEGRATIONS ═══ */}
      <section className="land-section integrations section-with-wm" id="integrations">
        <div className="section-wm wm-top-right wm-rotate">
          <div className="wm-text">BUILD</div>
        </div>
        <div className="wm-value wm-drift" style={{ top: 20, left: 48 }}>
          <div
            className="wm-value-text wm-value-icon flicker-bulb"
            data-tooltip="Deep bidirectional integrations that push and pull security context. Not just notifications — real intelligence."
          >
            <Terminal size={18} style={{ color: "var(--cyan)" }} />
            <span>&quot;Native, not bolted on&quot;</span>
          </div>
        </div>
        <div className="section-wm" style={{ bottom: 20, left: 48 }}>
          <div className="wm-text-sm">SLACK • GITHUB • GITLAB • JIRA • LINEAR • VS CODE • CURSOR • CI/CD</div>
        </div>
        <Reveal className="int-header">
          <div>
            <div className="section-label"><Layers size={16} /> Integration Ecosystem</div>
            <div className="section-title">Lives where you live</div>
            <div className="section-desc">Bidirectional integrations across every phase of the SDLC. We&apos;re not another tool — we&apos;re a layer inside your existing tools.</div>
          </div>
        </Reveal>
        <div className="int-grid">
          {INTEGRATIONS.map((intg, i) => {
            const Icon = intg.icon;
            const colorVar = intg.color ? `var(--${intg.color})` : "var(--text2)";
            const glowVar = intg.color ? `var(--${intg.color}-glow)` : "var(--surface2)";
            const delay = Math.min(Math.floor(i / 2) + 1, 4);
            return (
              <Reveal key={intg.title} delay={delay}>
                <div className="int-card tilt-card">
                  <div className="ic-icon" style={{ background: glowVar }}>
                    <Icon size={24} style={{ color: colorVar }} />
                  </div>
                  <span className={`ic-status ${intg.live ? "ic-live" : "ic-soon"}`}>
                    {intg.live ? "Live" : "Coming"}
                  </span>
                  <h4>{intg.title}</h4>
                  <p>{intg.desc}</p>
                </div>
              </Reveal>
            );
          })}
        </div>
      </section>

      {/* ═══ DEVELOPER EXPERIENCE ═══ */}
      <section className="land-section section-with-wm" id="devex">
        <div className="section-wm wm-top-left wm-rotateR">
          <div className="wm-text">TEST</div>
        </div>
        <div className="wm-value wm-drift" style={{ top: 20, right: 48 }}>
          <div
            className="wm-value-text wm-value-icon flicker-bulb"
            data-tooltip="AI that understands your codebase context, not just pattern matching. Feels like a security-expert teammate."
          >
            <Brain size={18} style={{ color: "var(--emerald)" }} />
            <span>&quot;Intelligence, not just scanning&quot;</span>
          </div>
        </div>
        <div className="section-wm" style={{ bottom: 20, right: 48 }}>
          <div className="wm-text-sm">PROVENANCE • TRIAGE • THREAT MODEL • PRIORITIZATION • ORCHESTRATION</div>
        </div>
        <Reveal>
          <div className="section-label"><Terminal size={16} /> Developer Experience</div>
          <div className="section-title">Context that ships with every commit</div>
          <div className="section-desc">Our agents don&apos;t just scan code — they carry your architecture decisions, compliance rules, and institutional knowledge into every line before it&apos;s written.</div>
        </Reveal>
        <div className="devex-split">
          <Reveal delay={1}>
            <TerminalTypewriter />
          </Reveal>
          <Reveal delay={2} className="devex-features">
            {[
              { icon: Brain, color: "accent", title: "Multiple Specialized AI Agents", desc: "Agents for provenance, Code Analysis, Threat Modeling, Prioritization, and Orchestration." },
              { icon: Network, color: "cyan", title: "Living Security Memory", desc: "Every commit, PR, discussion, and deployment builds a living security memory. We understand relationships, not just files." },
              { icon: Zap, color: "emerald", title: "Proactive, Not Reactive", desc: "We don't wait to be asked. We monitor your SDLC and surface risks before they become incidents." },
              { icon: Fingerprint, color: "violet", title: "AI Code Provenance", desc: "Track every line of AI-generated code. Know what Copilot wrote, what humans reviewed, and what was verified." },
            ].map((feat) => {
              const Icon = feat.icon;
              return (
                <div key={feat.title} className="devex-feat">
                  <div className="df-icon" style={{ background: `var(--${feat.color}-glow)` }}>
                    <Icon size={22} style={{ color: `var(--${feat.color === "accent" ? "accent2" : feat.color})` }} />
                  </div>
                  <div>
                    <h4>{feat.title}</h4>
                    <p>{feat.desc}</p>
                  </div>
                </div>
              );
            })}
          </Reveal>
        </div>
      </section>

      {/* ═══ FEATURES ═══ */}
      <section className="land-section features section-with-wm" id="features">
        <div className="section-wm wm-top-right wm-rotate">
          <div className="wm-text">DEPLOY</div>
        </div>
        <div className="wm-value wm-drift" style={{ top: 20, right: 48 }}>
          <div
            className="wm-value-text wm-value-icon flicker-bulb"
            data-tooltip="Enterprise-grade security that deploys in minutes, not months. No agents, no YAML, no complexity."
          >
            <Lock size={18} style={{ color: "var(--violet)" }} />
            <span>&quot;Ship fast, stay secure&quot;</span>
          </div>
        </div>
        <div className="section-wm" style={{ bottom: 20, left: 48 }}>
          <div className="wm-text-sm">SOC2 • SSO • RBAC • AUDIT LOGS • DATA RESIDENCY • ZERO TRUST</div>
        </div>
        <Reveal className="feat-header">
          <div className="section-label"><Shield size={16} /> Core Capabilities</div>
          <div className="section-title">Enterprise security,<br />startup speed</div>
          <div className="section-desc">Built for teams that ship fast and need security that keeps up. Not slows down.</div>
        </Reveal>
        <div className="feat-grid">
          {FEATURES.map((feat, i) => {
            const Icon = feat.icon;
            const colorVar = `var(--${feat.color === "accent" ? "accent2" : feat.color})`;
            const glowVar = `var(--${feat.color}-glow)`;
            const delay = (i % 3) + 1;
            return (
              <Reveal key={feat.title} delay={delay}>
                <div className="feat-card tilt-card">
                  <div className="fc-glow" style={{ background: `var(--${feat.color})` }} />
                  <div className="fc-icon" style={{ background: glowVar }}>
                    <Icon size={26} style={{ color: colorVar }} />
                  </div>
                  <h3>{feat.title}</h3>
                  <p>{feat.desc}</p>
                  <a href="#" className="fc-link">Learn more <ArrowRight size={14} /></a>
                </div>
              </Reveal>
            );
          })}
        </div>
      </section>

      {/* ═══ METRICS BAND ═══ */}
      <div className="metrics-band section-with-wm">
        <div className="wm-value wm-drift" style={{ top: 20, left: 48 }}>
          <div
            className="wm-value-text wm-value-icon flicker-bulb"
            data-tooltip="Real metrics from real teams. These aren't aspirational — they're what we measure every day."
          >
            <BarChart3 size={18} style={{ color: "var(--amber)" }} />
            <span>&quot;Measured, not promised&quot;</span>
          </div>
        </div>
        <div className="metrics-grid">
          {[
            { icon: Target, num: "40%", cls: "c1", color: "accent", label: "Reduction in false-positive\ntriage time" },
            { icon: Zap, num: "3", cls: "c2", color: "cyan", label: "Clicks to fully onboard\nyour organization" },
            { icon: Eye, num: "80%", cls: "c3", color: "emerald", label: "Of security interactions\noutside the web UI" },
            { icon: Fingerprint, num: "100%", cls: "c4", color: "violet", label: "Code provenance coverage\nfor AI-generated code" },
          ].map((m, i) => {
            const Icon = m.icon;
            return (
              <Reveal key={m.num + m.label} delay={i + 1}>
                <div className="metric-card">
                  <div className="metric-icon" style={{ background: `var(--${m.color}-glow)` }}>
                    <Icon size={24} style={{ color: `var(--${m.color === "accent" ? "accent2" : m.color})` }} />
                  </div>
                  <div className={`metric-num ${m.cls}`}>{m.num}</div>
                  <div className="metric-label" style={{ whiteSpace: "pre-line" }}>{m.label}</div>
                </div>
              </Reveal>
            );
          })}
        </div>
      </div>

      {/* ═══ PRICING ═══ */}
      <section className="land-section pricing" id="pricing">
        <Reveal className="feat-header">
          <div className="section-label"><Layers size={16} /> Pricing</div>
          <div className="section-title">Simple pricing. Scale as you grow.</div>
          <div className="section-desc">Choose the plan that fits your team. Every plan includes core integrations from day one.</div>
        </Reveal>
        <div className="price-grid">
          {PRICING.map((plan, i) => (
            <Reveal key={plan.name} delay={i + 1}>
              <div className={`price-card tilt-card ${plan.featured ? "featured" : ""}`}>
                <div className="price-name">{plan.name}</div>
                <div className="price-amount">
                  {plan.amount}
                  {plan.amountSuffix && <span style={{ fontSize: 18, fontWeight: 400, color: "var(--text2)" }}>{plan.amountSuffix}</span>}
                </div>
                <div className="price-period">{plan.period}</div>
                <ul className="price-list">
                  {plan.features.map((f) => {
                    const hasTag = f.includes("||");
                    const [label, tag] = hasTag ? f.split("||") : [f, null];
                    return (
                      <li key={f}><Check size={16} /> {label}{tag && <span className="feature-tag">{tag}</span>}</li>
                    );
                  })}
                </ul>
                <button className="price-btn magnetic-btn" onClick={() => handlePricingCTA(plan)}>{plan.cta}</button>
              </div>
            </Reveal>
          ))}
        </div>

        {/* ═══ STARTUP PROGRAM (compact bar) ═══ */}
        <Reveal className="startup-program">
          <div className="startup-card">
            <div className="startup-card-main">
              <div className="startup-icon" aria-hidden>
                <Zap size={18} strokeWidth={2} />
              </div>
              <div className="startup-body">
                <span className="startup-label">Startup program</span>
                <p className="startup-text">
                  Startups, individual vibe coders, managed service providers, and ideating entrepreneurs under{" "}
                  <span className="startup-emph">30 employees:</span>{" "}
                  <span className="startup-emph">We got you!</span>{" "}
                  Reach out at{" "}
                  <a href="mailto:hello@cognitivtrust.com" className="startup-email">hello@cognitivtrust.com</a>
                  . We&apos;d love to learn what you&apos;re building and how we can help on the way to your first 15 customers.
                </p>
              </div>
            </div>
            <button type="button" className="startup-contact-btn magnetic-btn" onClick={() => goToContact("startup")}>
              Contact us
            </button>
          </div>
        </Reveal>
      </section>

      {/* ═══ FINAL CTA ═══ */}
      <section className="final-cta">
        <div className="orb-bg" />
        <Reveal className="final-cta-content">
          <h2>Stop building security portals.<br />Start <span style={{ color: "var(--accent2)" }}>shipping secure code.</span></h2>
          <p>Join the teams that replaced dashboards with an invisible security layer. Three clicks. Full coverage. Zero context switches.</p>
          <div className="final-cta-actions">
            <button className="hero-primary" onClick={() => goToContact()}>
              Get Started Free <ArrowRight size={16} />
            </button>
            <Link href="/contact" className="hero-secondary">Schedule a Demo</Link>
          </div>
          <div className="trust-row">
            <span><Lock size={16} /> SOC 2 Type II</span>
            <span><Shield size={16} /> Enterprise SSO</span>
            <span><Globe size={16} /> Data Residency</span>
            <span><CheckCircle size={16} /> No credit card required</span>
          </div>
        </Reveal>
      </section>

      {/* ═══ FOOTER ═══ */}
      <footer className="land-footer">
        <div className="footer-grid">
          <div className="footer-brand">
            <div className="f-logo">
              <div className="mark">
                <Image src="/ct_logo_icon.svg" alt="CT" width={28} height={28} />
              </div>
              CognitivTrust
            </div>
            <p>The invisible security layer for modern engineering teams. Security that lives where you already work.</p>
          </div>
          <div className="footer-col">
            <h4>Product</h4>
            <a href="#integrations">Integrations</a>
            <a href="#features">Features</a>
            <a href="#pricing">Pricing</a>
            <a href="#">Changelog</a>
            <a href="#">Roadmap</a>
          </div>
          <div className="footer-col">
            <h4>Developers</h4>
            <Link href="/docs">Documentation</Link>
            <Link href="/docs">API Reference</Link>
            <a href="#">Status</a>
            <a href="https://github.com/cognitivtrust" target="_blank" rel="noopener noreferrer">GitHub</a>
          </div>
          <div className="footer-col">
            <h4>Company</h4>
            <a href="#">About</a>
            <a href="#">Blog</a>
            <a href="#">Careers</a>
            <Link href="/contact">Contact</Link>
            <a href="#">Press Kit</a>
          </div>
          <div className="footer-col">
            <h4>Legal</h4>
            <a href="#">Privacy Policy</a>
            <a href="#">Terms of Service</a>
            <a href="#">Security</a>
            <a href="#">Compliance</a>
            <a href="#">DPA</a>
          </div>
        </div>
        <div className="footer-bottom">
          <span>&copy; 2026 CognitivTrust, Inc. All rights reserved.</span>
          <div className="footer-socials">
            <a href="#">Twitter</a>
            <a href="https://github.com/cognitivtrust" target="_blank" rel="noopener noreferrer">GitHub</a>
            <a href="#">LinkedIn</a>
            <a href="#">Discord</a>
          </div>
        </div>
      </footer>

    </div>
  );
}
