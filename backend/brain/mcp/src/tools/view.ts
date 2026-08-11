/**
 * Tool-side view-model shaping.
 *
 *  - resolveChangeId({repo, pr}) → looks up the canonical change_id via
 *    brain-api `GET /v1/changes/by-pr`. Lets MCP tools accept human-friendly
 *    (repo, pr) tuples and hide the opaque chg_… ids from users.
 *  - projectAtom / projectTimelineItem / projectChange add a top-level
 *    `display` block (PR#, title, repo, url) so the agent — and Cursor's
 *    chat UI — has a clean string to show without ever surfacing the
 *    underlying change_id / atom_id (which stay in the JSON but are clearly
 *    secondary).
 *
 * The agent's system prompt + each tool's `description` already tells it not
 * to render raw change_id / atom_id. The projection here is the belt to that
 * suspenders: even if the agent ignores the guidance, the most prominent
 * field is the friendly headline.
 */

import { brainApi } from '../httpClient.js';

export interface ResolveRefArgs {
  change_id?: string;
  repo?: string;
  pr?: number;
}

export async function resolveChangeId(
  args: ResolveRefArgs,
  jwt: string,
  orgId: number,
): Promise<string> {
  if (args.change_id) return args.change_id;
  if (!args.repo || !args.pr) {
    throw new Error('change_id OR (repo, pr) is required');
  }
  const params = new URLSearchParams({
    repo: args.repo,
    pr: String(args.pr),
  });
  const res = (await brainApi.get(
    `/v1/changes/by-pr?${params.toString()}`,
    { jwt, orgId },
  )) as { id?: string; display?: unknown };
  if (!res || typeof res !== 'object' || !res.id) {
    throw new Error(`no change found for ${args.repo} PR #${args.pr}`);
  }
  return String(res.id);
}

// ── Display block builders ──────────────────────────────────────────────

interface AnyAtom {
  id?: unknown;
  atom_id?: unknown;
  type?: unknown;
  name?: unknown;
  summary?: unknown;
  payload?: Record<string, unknown> | string;
}

function readPayload(item: AnyAtom): Record<string, unknown> {
  const p = item.payload;
  if (p && typeof p === 'object') return p as Record<string, unknown>;
  if (typeof p === 'string') {
    try {
      const decoded = JSON.parse(p);
      return decoded && typeof decoded === 'object' ? decoded : {};
    } catch {
      return {};
    }
  }
  return {};
}

function coalesce<T>(...vals: (T | undefined | null | '')[]): T | undefined {
  for (const v of vals) if (v !== undefined && v !== null && v !== '') return v as T;
  return undefined;
}

export function buildChangeDisplay(item: AnyAtom): Record<string, unknown> {
  const payload = readPayload(item);
  const prRaw = coalesce(payload['pr_number'], (item as Record<string, unknown>)['pr_number']) as
    | string
    | number
    | undefined;
  const pr =
    typeof prRaw === 'number'
      ? prRaw
      : typeof prRaw === 'string' && /^\d+$/.test(prRaw)
        ? Number(prRaw)
        : undefined;
  const repo = coalesce(payload['repo_name'], payload['repo']) as string | undefined;
  const repoUrl = coalesce(payload['repo_url'], payload['repository_url']) as string | undefined;
  const title = coalesce(payload['title'], payload['display_title'], item.summary) as
    | string
    | undefined;
  const owner = coalesce(payload['primary_owner'], payload['owner'], payload['author']) as
    | string
    | undefined;

  let prUrl: string | undefined;
  if (pr && repoUrl) prUrl = `${String(repoUrl).replace(/\/+$/, '')}/pull/${pr}`;
  else if (pr && repo && String(repo).includes('/'))
    prUrl = `https://github.com/${repo}/pull/${pr}`;

  let headline: string;
  if (pr && repo) headline = `PR #${pr} · ${repo}`;
  else if (pr) headline = `PR #${pr}`;
  else if (title) headline = title;
  else headline = '(untitled change)';

  return {
    headline,
    title: title ?? headline,
    pr_number: pr,
    pr_url: prUrl,
    repo,
    owner,
  };
}

export function buildTimelineItemDisplay(item: AnyAtom): Record<string, unknown> {
  const payload = readPayload(item);
  const atype = String(item.type || '').toLowerCase();
  const atomId = String(item.atom_id ?? item.id ?? '');

  if (atype === 'decision') {
    const pr = coalesce(payload['pr_number']) as number | undefined;
    const repo = coalesce(payload['repo_name'], payload['repo']) as string | undefined;
    const title = coalesce(payload['title'], item.summary) as string | undefined;
    let url = coalesce(payload['pr_url']) as string | undefined;
    if (!url && pr && repo && String(repo).includes('/')) {
      url = `https://github.com/${repo}/pull/${pr}`;
    }
    let headline: string;
    if (pr && repo) headline = `PR #${pr} · ${repo}`;
    else if (pr) headline = `PR #${pr}`;
    else headline = title || repo || atomId;
    return {
      headline,
      title,
      pr_number: pr,
      pr_url: url,
      repo,
      actor: coalesce(payload['actor'], payload['author']),
    };
  }

  if (atype === 'code') {
    const path = coalesce(payload['path'], payload['file_path'], payload['file']) as
      | string
      | undefined;
    return { headline: path || String(item.summary || atomId), title: path, file: path };
  }

  if (atype === 'function') {
    const name = coalesce(payload['name'], payload['function_name']) as string | undefined;
    const path = coalesce(payload['path'], payload['file_path'], payload['file']) as
      | string
      | undefined;
    const line = coalesce(payload['line'], payload['start_line'], payload['line_number']) as
      | number
      | undefined;
    const bits: string[] = [];
    if (name) bits.push(name);
    if (path) bits.push(`(${path})`);
    if (line) bits.push(`line ${line}`);
    return {
      headline: bits.join(' ') || String(item.summary || atomId),
      title: name,
      file: path,
      line,
    };
  }

  if (atype === 'agent') {
    const kind = coalesce(payload['kind'], payload['agent_id']) as string | undefined;
    const version = coalesce(payload['version']) as string | undefined;
    const headline = version ? `agent: ${kind} v${version}` : `agent: ${kind ?? 'unknown'}`;
    return {
      headline,
      title: kind,
      agent_kind: kind,
      agent_version: version,
      human_in_the_loop: payload['human_in_the_loop'],
    };
  }

  if (atype === 'review' || atype === 'verification') {
    const verdict = coalesce(payload['verdict'], payload['decision']) as string | undefined;
    const score = coalesce(payload['score'], (item as Record<string, unknown>)['score']) as
      | number
      | undefined;
    const action = coalesce(
      payload['proposed_action_summary'],
      payload['summary'],
      item.summary,
      payload['title'],
    ) as string | undefined;
    const parts: string[] = [atype];
    if (verdict) parts.push(verdict);
    if (typeof score === 'number') parts.push(`(${score.toFixed(2)})`);
    let headline = parts.join(' ');
    if (action) headline = `${headline} — ${action}`;
    return {
      headline,
      title: action ?? atype,
      verdict,
      score,
      reviewer: coalesce(payload['reviewer'], payload['actor']),
    };
  }

  if (atype === 'policy' || atype === 'policy_violation') {
    return {
      headline: String(payload['name'] || item.summary || atomId),
      title: coalesce(payload['name'], item.summary),
      severity: coalesce(payload['severity']),
    };
  }

  if (atype === 'provenance') {
    const actor = (coalesce(payload['agent_id'], payload['agent_kind']) as string) || 'agent';
    const kind = coalesce(payload['agent_kind']) as string | undefined;
    const outKind = coalesce(payload['output_kind'], payload['retrieval_strategy']) as string | undefined;
    const summary = coalesce(payload['output_summary'], item.summary, payload['trigger']) as string | undefined;
    const parts: string[] = ['audit receipt'];
    const who = actor + (kind && kind !== actor ? ` (${kind})` : '');
    if (who) parts.push(`· ${who}`);
    if (outKind) parts.push(`· ${outKind}`);
    let headline = parts.join(' ');
    if (summary) headline = `${headline} — ${summary}`;
    return {
      headline,
      title: summary || outKind || 'audit receipt',
      actor,
      agent_kind: kind,
      verdict: coalesce(payload['human_verdict']),
      oversight: coalesce(payload['oversight_model']),
    };
  }

  return {
    headline: String(item.summary || payload['title'] || payload['name'] || atomId),
    title: coalesce(item.summary, payload['title']),
  };
}

export function projectChange<T extends Record<string, unknown>>(item: T): T & {
  display: Record<string, unknown>;
} {
  return { ...item, display: buildChangeDisplay(item as AnyAtom) };
}

export function projectTimelineItem<T extends Record<string, unknown>>(item: T): T & {
  display: Record<string, unknown>;
} {
  return { ...item, display: buildTimelineItemDisplay(item as AnyAtom) };
}

export function projectAtom<T extends Record<string, unknown>>(item: T): T & {
  display: Record<string, unknown>;
} {
  const atype = String((item as AnyAtom).type || '').toLowerCase();
  if (atype === 'change') return { ...item, display: buildChangeDisplay(item as AnyAtom) };
  return { ...item, display: buildTimelineItemDisplay(item as AnyAtom) };
}

// ── Wrapper helpers used by tool modules ────────────────────────────────

export function projectListResponse(
  res: unknown,
  projector: (i: Record<string, unknown>) => Record<string, unknown>,
): unknown {
  if (!res || typeof res !== 'object') return res;
  const obj = res as Record<string, unknown>;
  const items = obj.items;
  if (Array.isArray(items)) {
    obj.items = items.map((it) =>
      it && typeof it === 'object' ? projector(it as Record<string, unknown>) : it,
    );
  }
  return obj;
}
