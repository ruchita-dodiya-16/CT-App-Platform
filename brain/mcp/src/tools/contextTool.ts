import { brainApi } from '../httpClient.js';
import { ContextArgs } from './types.js';

export const contextTool = {
  name: 'brain.context',
  description:
    'Assemble a context bundle for a strategy (pr_review | ide_guidance | phase3_drift | governance | slack_qa | change_view | agent_verify).',
  inputSchema: {
    type: 'object',
    properties: {
      strategy: { type: 'string' },
      org_id: { type: 'integer' },
      change_id: { type: 'string' },
      pr_id: { type: 'string' },
      query: { type: 'string' },
      files: { type: 'array', items: { type: 'string' } },
      budget_tokens: { type: 'integer' },
    },
    required: ['strategy', 'org_id'],
  },
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = ContextArgs.parse(args);
    return brainApi.post('/v1/context', parsed, { jwt });
  },
};
