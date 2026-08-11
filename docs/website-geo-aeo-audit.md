# Website GEO/AEO Audit

Date: 2026-05-30
Scope: `https://cognitivtrust.com/` public marketing website

## Audit Summary

The live public site currently exposes four primary crawlable marketing routes:

- `/`
- `/docs/`
- `/pricing/`
- `/contact/`

The most important production issue discovered during the audit was that machine-readable assets such as `robots.txt`, `sitemap.xml`, and `llms.txt` were effectively returning the homepage because the website container used a single-page-app fallback for all unknown routes. That behavior also caused missing routes like `/privacy/` to look like valid pages, which is harmful for both search engines and LLM retrieval systems.

## Current Gaps

### AI Discoverability Issues

- `robots.txt`, `sitemap.xml`, and `llms.txt` were not reliably served as their declared asset types on the live host.
- No `llms-full.txt` or structured entity file existed.
- No public machine-readable entity graph or ontology-style summary existed.
- Public docs content was mostly a placeholder shell with dead `#` links, which weakens retrieval quality and answer precision.

### Search Discoverability Issues

- Unknown URLs resolved to the homepage instead of a 404, which can pollute crawl indexes and canonical understanding.
- The contact page linked to a nonexistent `/privacy/` route.
- The site lacked page-level metadata for key non-home pages.
- No custom 404 page was present to guide crawlers and users back to valid content.

### Structured Data Issues

- No JSON-LD structured data was present.
- No `Organization`, `WebSite`, `BreadcrumbList`, or `FAQPage` schema was emitted.
- The pricing FAQ content existed, but there was no structured representation for it.

## Changes Added In This Update

### Critical Fixes

- Replaced the website nginx fallback behavior so missing routes return 404 instead of the homepage.
- Added explicit serving rules for `robots.txt`, `llms.txt`, `llms-full.txt`, `sitemap.xml`, `ai-sitemap.xml`, and `site-entities.json`.
- Added a branded `404` page for stale or invalid URLs.
- Removed the broken `/privacy/` internal link from the contact page.

### Search and AI Assets

- Regenerated `website/public/llms.txt`
- Added `website/public/llms-full.txt`
- Regenerated `website/public/robots.txt`
- Regenerated `website/public/sitemap.xml`
- Added `website/public/ai-sitemap.xml`
- Added `website/public/site-entities.json`

### Metadata and Structured Data

- Added `metadataBase` and canonical metadata support in the global layout.
- Added `Organization` and `WebSite` JSON-LD in the global layout.
- Added `BreadcrumbList` JSON-LD to the docs and pricing pages.
- Added `FAQPage` JSON-LD to pricing.
- Added page-specific metadata for docs and pricing.

### Content Alignment

- Replaced placeholder docs tiles and dead `#` links with real public documentation-overview content tied to live product messaging.
- Kept all public references aligned with the current live site narrative:
  - public integrations
  - public pricing
  - public documentation boundaries
  - enterprise trust language

## Remaining Recommendations

### Critical

- Deploy these changes so the live host stops serving HTML for machine-readable asset URLs.
- Validate production responses for:
  - `/robots.txt`
  - `/sitemap.xml`
  - `/llms.txt`
  - `/llms-full.txt`
  - `/ai-sitemap.xml`
  - `/site-entities.json`

### High Impact

- Add page-level metadata for the contact page as a future cleanup.
- Add a dedicated public security overview page.
- Add an integrations index page with one section per supported integration.
- Add a public FAQ page that consolidates high-value answer-engine content.

### Medium Impact

- Add a glossary for recurring terms such as threat modeling, provenance, SDLC security memory, and prompt-time guardrails.
- Add comparison pages for categories such as secure AI coding workflows, CI/CD security gates, and scanner triage.
- Add public use-case pages for engineering leadership, platform teams, and AppSec teams.

### Nice to Have

- Add public blog, changelog, or release notes for freshness signals.
- Add Open Graph image assets tailored to the homepage and pricing page.
- Add a public architecture overview page and product ontology page.

## Prioritized Roadmap

### Critical

1. Ship the nginx/static-export fix so invalid routes return 404 and discovery assets resolve correctly.
2. Publish the new `llms.txt`, `llms-full.txt`, sitemap files, and entity graph.
3. Re-crawl the live site and verify search-console style behavior with direct HTTP checks.

### High Impact

1. Publish public security, integrations, and FAQ overview pages.
2. Add metadata and structured data coverage to the remaining key pages.
3. Expand internal linking from the homepage into deeper public knowledge pages.

### Medium Impact

1. Build a glossary and terminology reference.
2. Add public use-case and solution pages.
3. Create a support/troubleshooting knowledge base for recurring questions.

### Nice to Have

1. Add comparison content and architecture explainers.
2. Add a public changelog or release notes feed.
3. Add richer social preview assets and further schema coverage where new pages justify it.
