

```
# ============================================================
# False Positive Justification Template
# ============================================================
# Instructions:
#   - Fill in ALL required fields (marked with [REQUIRED])
#   - Optional fields may be left as null
#   - One YAML document per finding
#   - Save as: fp-records/FP-<YYYY-MM-DD>-<finding_id>.yaml
# ============================================================

# ── Meta ─────────────────────────────────────────────────────
meta:
  finding_id:       "[REQUIRED] e.g. SCAN-016-FP or A1"
  finding_title:    "[REQUIRED] Exact title from the security report"
  tool:             "[REQUIRED] e.g. static_analysis_scanner, Semgrep, Bandit, Manual Review"
  scan_date:        "[REQUIRED] YYYY-MM-DD"
  review_date:      "[REQUIRED] YYYY-MM-DD"
  reviewer:         "[REQUIRED] Full name and role, e.g. Jane Doe – Security Engineer"
  reviewer_email:   null  # optional
  approved_by:      null  # second reviewer sign-off, fill if escalated
  status:           "[REQUIRED] One of: CONFIRMED_FP | UNDER_REVIEW | ESCALATED | REVERTED"

# ── Finding Location ─────────────────────────────────────────
location:
  files:
    - path:     "[REQUIRED] e.g. backend/auth.py"
      lines:    "[REQUIRED] e.g. 12-14  or  12"
      snippet:  |
        [REQUIRED] Paste the exact code snippet the tool flagged.
        Use literal block scalar (keep this pipe character).
  additional_files:   # list more files if the finding spans multiple
    - path: null
      lines: null

# ── Reported Vulnerability ───────────────────────────────────
reported:
  severity:         "[REQUIRED] critical | high | medium | low | informational"
  category:         "[REQUIRED] e.g. auth, crypto, idor, xss, csrf, race, dos"
  cwe_id:           null  # e.g. CWE-352  (optional but recommended)
  cvss_score:       null  # e.g. 7.5      (optional)
  attack_path:      |
    [REQUIRED] Copy the attack path as described by the scanner, verbatim.

# ── Step 1: Reproduction ─────────────────────────────────────
reproduction:
  method:           "[REQUIRED] How did you try to reproduce? e.g. curl request, browser DevTools, unit test"
  command:          |
    # Paste the exact command / request / script used to test
    # e.g:
    # curl -X POST http://localhost:8000/api/auth/login \
    #   -H "Content-Type: application/json" \
    #   -d '{"email":"test@x.com","password":"wrong"}'
    null
  result:           "[REQUIRED] What happened? e.g. HTTP 401 returned, no exploit succeeded"
  reproduced:       false   # true if the attack worked as described

# ── Step 2: Context Analysis ─────────────────────────────────
context:
  data_source:      "[REQUIRED] user_controlled | system_generated | trusted_internal | mixed"
  auth_required:    "[REQUIRED] true | false | partial"
  auth_mechanism:   null   # e.g. Bearer token, API key, session cookie
  upstream_guards:
    - "[List any middleware, decorators, validators found before the flagged code]"
    - null
  framework_protections:
    - "[List any automatic framework/library protections that apply]"
    - null
  dead_code:        false   # true if the flagged code has no callers in production
  notes:            null    # any additional context observations

# ── Step 3: Exploitability (PERIL Score) ─────────────────────
#
#  P — Prerequisites  (None=3, Needs Auth=2, Needs Admin=1, Internal Only=0)
#  E — Entry Point    (Direct internet=3, Indirect=2, Internal network=1, Unreachable=0)
#  R — Reliability    (Always=3, Mostly=2, Sometimes=1, Rarely/Never=0)
#  I — Impact         (Auth bypass / critical data=3, Sensitive data=2, Info disclosure=1, None=0)
#  L — Likelihood     (Known active TTP=3, Documented attack=2, Theoretical=1, Implausible=0)
#
#  Total 0-3:  FALSE POSITIVE
#  Total 4-6:  BORDERLINE — escalate or investigate further
#  Total 7-15: TRUE POSITIVE — do not suppress
#
peril_score:
  prerequisites:    null   # 0-3
  entry_point:      null   # 0-3
  reliability:      null   # 0-3
  impact:           null   # 0-3
  likelihood:       null   # 0-3
  total:            null   # sum — calculated manually

disqualifiers_applied:
  # Check all that apply:
  duplicate_of_higher_finding:   false   # finding's attack covered by a TP with higher severity
  dead_code_no_callers:          false   # code path never reached in production
  vulnerability_class_inapplicable: false  # e.g. CSRF + Bearer auth, SQLi + ORM
  framework_auto_prevents:       false   # framework handles this automatically
  prerequisite_is_another_vuln:  false   # attack only works if a separate unrelated vuln is also present
  self_acknowledged_in_report:   false   # the scanner report itself flags the finding as low/no risk

# ── Step 4: Decision ─────────────────────────────────────────
decision:
  classification:   "[REQUIRED] FALSE_POSITIVE | TRUE_POSITIVE | BORDERLINE"
  justification:    |
    [REQUIRED] 2–5 sentences.
    State: (1) what the scanner thought the issue was,
           (2) why the stated attack cannot succeed in this codebase,
           (3) what mitigating factor makes it a FP.
    Be specific — reference file names, line numbers, mechanism names.

  re_evaluation_trigger: |
    [REQUIRED] Describe the specific condition that would turn this FP into a real vulnerability.
    e.g. "Reassess if auth method changes from Bearer header to cookie-based storage."
    e.g. "Reassess if bcrypt is replaced with a weaker algorithm."
    e.g. "Reassess if this endpoint is exposed publicly without the require_role() guard."

  suppress_in_future_scans:  false   # true only after second-reviewer approval
  suppression_rule:          null    # e.g. "finding.cwe == 352 AND auth.type == bearer_header"
  ticket_reference:          null    # e.g. JIRA-1234 or GitHub Issue #42
  linked_true_positives:     []      # IDs of related TP findings this overlaps with

# ── Sign-off ─────────────────────────────────────────────────
signoff:
  reviewer_signature:   "[Reviewer initials + date, e.g. JD / 2026-03-31]"
  approver_signature:   null   # Required if suppress_in_future_scans: true
  next_review_date:     null   # Recommended: next major release or 90 days

```
