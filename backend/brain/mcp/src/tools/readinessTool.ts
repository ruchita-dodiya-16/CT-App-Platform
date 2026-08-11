import { brainApi } from '../httpClient.js';
import {
  ReadinessExplainArgs,
  ReadinessGetArgs,
  ReadinessHistoryArgs,
  ReadinessPreviewArgs,
} from './types.js';

export const changeReadinessTool = {
  name: 'brain.change.readiness',
  description: 'Returns the canonical per-change production readiness snapshot.',
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = ReadinessGetArgs.parse(args);
    return brainApi.get(
      `/v1/changes/${encodeURIComponent(parsed.change_id)}/readiness?org_id=${parsed.org_id}`,
      { jwt, orgId: parsed.org_id },
    );
  },
};

export const changeReadinessExplainTool = {
  name: 'brain.change.readiness.explain',
  description: 'Returns the readiness snapshot plus grounded narrative.',
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = ReadinessExplainArgs.parse(args);
    return brainApi.get(
      `/v1/changes/${encodeURIComponent(parsed.change_id)}/readiness/explain?org_id=${parsed.org_id}`,
      { jwt, orgId: parsed.org_id },
    );
  },
};

export const changeReadinessHistoryTool = {
  name: 'brain.change.readiness_history',
  description: 'Returns paginated readiness history for a change.',
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = ReadinessHistoryArgs.parse(args);
    const params = new URLSearchParams();
    if (parsed.limit !== undefined) params.set('limit', String(parsed.limit));
    if (parsed.before) params.set('before', parsed.before);
    params.set('org_id', String(parsed.org_id));
    const suffix = params.size ? `?${params.toString()}` : '';
    return brainApi.get(
      `/v1/changes/${encodeURIComponent(parsed.change_id)}/readiness/history${suffix}`,
      { jwt, orgId: parsed.org_id },
    );
  },
};

export const changeReadinessPreviewTool = {
  name: 'brain.change.readiness_preview',
  description: 'Returns a non-persistent readiness preview for a proposed action.',
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = ReadinessPreviewArgs.parse(args);
    return brainApi.post(
      `/v1/changes/${encodeURIComponent(parsed.change_id)}/readiness/preview?org_id=${parsed.org_id}`,
      {
        agent: parsed.agent,
        proposed_action: parsed.proposed_action,
      },
      { jwt, orgId: parsed.org_id },
    );
  },
};
