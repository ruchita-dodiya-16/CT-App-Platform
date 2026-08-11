import { brainApi } from '../httpClient.js';
import { ChangeVerifyArgs } from './types.js';

export const changeVerifyTool = {
  name: 'brain.change.verify',
  description:
    'Customer-side agent verification (addendum §1). Returns verdict + score + reasons + precedent. Optional LLM narrative when explain=true.',
  inputSchema: {
    type: 'object',
    properties: {
      change_id: { type: 'string' },
      org_id: { type: 'integer' },
      agent: { type: 'object' },
      proposed_action: { type: 'object' },
      explain: { type: 'boolean' },
    },
    required: ['change_id', 'org_id', 'agent', 'proposed_action'],
  },
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = ChangeVerifyArgs.parse(args);
    const path = `/v1/changes/${encodeURIComponent(parsed.change_id)}/verify${
      parsed.explain ? '?explain=true' : ''
    }`;
    return brainApi.post(
      path,
      {
        org_id: parsed.org_id,
        agent: parsed.agent,
        proposed_action: parsed.proposed_action,
      },
      { jwt },
    );
  },
};
