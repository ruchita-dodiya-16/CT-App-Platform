import { brainApi } from '../httpClient.js';
import { ChangeTimelineArgs } from './types.js';

export const changeTimelineTool = {
  name: 'brain.change.timeline',
  description:
    'Return the full timeline for a Change (Intent → Plan-checks → Decisions → PRs → CI → Deploys → Incidents → Feedback) plus the readiness tile.',
  inputSchema: {
    type: 'object',
    properties: {
      change_id: { type: 'string' },
      org_id: { type: 'integer' },
    },
    required: ['change_id', 'org_id'],
  },
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = ChangeTimelineArgs.parse(args);
    const params = new URLSearchParams({ org_id: String(parsed.org_id) });
    return brainApi.get(
      `/v1/changes/${encodeURIComponent(parsed.change_id)}/timeline?${params.toString()}`,
      { jwt },
    );
  },
};
