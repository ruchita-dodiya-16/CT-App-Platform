"use client";

import { useState } from "react";
import { X, ArrowRight, CheckCircle, Loader } from "lucide-react";

interface LeadFormData {
  name: string;
  email: string;
  company: string;
  use_case: string;
  message: string;
}

interface LeadCaptureModalProps {
  isOpen: boolean;
  onClose: () => void;
  defaultPlan?: string;
}

const USE_CASES = [
  { value: "devsecops", label: "DevSecOps / Shift-Left Security" },
  { value: "security-review", label: "Automated Security Reviews" },
  { value: "compliance", label: "Compliance (SOC2, ISO27001)" },
  { value: "threat-modeling", label: "Threat Modeling at Scale" },
  { value: "scanner-triage", label: "Unified Scanner Triage" },
  { value: "other", label: "Other" },
];

const API_URL =
  process.env.NEXT_PUBLIC_API_URL || "/api";

export default function LeadCaptureModal({
  isOpen,
  onClose,
  defaultPlan,
}: LeadCaptureModalProps) {
  const [form, setForm] = useState<LeadFormData>({
    name: "",
    email: "",
    company: "",
    use_case: "",
    message: defaultPlan ? `Interested in ${defaultPlan} plan` : "",
  });
  const [loading, setLoading] = useState(false);
  const [success, setSuccess] = useState(false);
  const [error, setError] = useState("");

  if (!isOpen) return null;

  const handleChange = (
    e: React.ChangeEvent<
      HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement
    >
  ) => {
    setForm((prev) => ({ ...prev, [e.target.name]: e.target.value }));
    if (error) setError("");
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form.name || !form.email || !form.company || !form.use_case) {
      setError("Please fill in all required fields.");
      return;
    }

    setLoading(true);
    setError("");

    try {
      const res = await fetch(`${API_URL}/v1/leads`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(form),
      });

      if (!res.ok) {
        throw new Error("Failed to submit");
      }

      setSuccess(true);
    } catch {
      setError(
        "Something went wrong. Please try again or email us at hello@cognitivtrust.com"
      );
    } finally {
      setLoading(false);
    }
  };

  const handleOverlayClick = (e: React.MouseEvent) => {
    if (e.target === e.currentTarget) onClose();
  };

  return (
    <div className="modal-overlay" onClick={handleOverlayClick}>
      <div className="modal-box">
        <button className="modal-close" onClick={onClose} aria-label="Close">
          <X size={20} />
        </button>

        {success ? (
          <div className="success-state">
            <div className="success-icon">
              <CheckCircle size={32} />
            </div>
            <h3>You&apos;re on the list!</h3>
            <p>
              Thanks for your interest. Our team will reach out within 1 business
              day to set up your trial.
            </p>
            <button
              className="form-submit"
              style={{ marginTop: 24 }}
              onClick={onClose}
            >
              Close
            </button>
          </div>
        ) : (
          <form onSubmit={handleSubmit}>
            <h2 className="modal-title">Start Your Trial</h2>
            <p className="modal-subtitle">
              Tell us about your team and we&apos;ll set you up with full access.
              No credit card required.
            </p>

            <div className="form-row">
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
                />
              </div>
            </div>

            <div className="form-group">
              <label htmlFor="company">Company *</label>
              <input
                id="company"
                name="company"
                type="text"
                placeholder="Acme Corp"
                value={form.company}
                onChange={handleChange}
                required
              />
            </div>

            <div className="form-group">
              <label htmlFor="use_case">Primary Use Case *</label>
              <select
                id="use_case"
                name="use_case"
                value={form.use_case}
                onChange={handleChange}
                required
              >
                <option value="">Select a use case...</option>
                {USE_CASES.map((uc) => (
                  <option key={uc.value} value={uc.value}>
                    {uc.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="form-group">
              <label htmlFor="message">Anything else? (optional)</label>
              <textarea
                id="message"
                name="message"
                rows={3}
                placeholder="Tell us about your team size, stack, or security challenges..."
                value={form.message}
                onChange={handleChange}
                style={{ resize: "vertical" }}
              />
            </div>

            {error && (
              <p
                style={{
                  color: "var(--rose)",
                  fontSize: 13,
                  marginBottom: 12,
                }}
              >
                {error}
              </p>
            )}

            <button type="submit" className="form-submit" disabled={loading}>
              {loading ? (
                <>
                  <Loader size={16} className="animate-spin" />
                  Submitting...
                </>
              ) : (
                <>
                  Request Trial Access
                  <ArrowRight size={16} />
                </>
              )}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
