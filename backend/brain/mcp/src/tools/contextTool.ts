import { brainApi } from '../httpClient.js';
import { ContextArgs } from './types.js';
import {
  projectListResponse,
  projectTimelineItem,
  resolveChangeId,
} from './view.js';

export const contextTool = {
  name: 'brain.context',
  description:
    'Assemble a context bundle for a strategy (pr_review | ide_guidance | phase3_drift | governance | slack_qa | change_view | agent_verify). Prefer (repo, pr) over change_id for any change-scoped strategy. Returned items carry a `display.headline` for the agent to render; do not echo change_id / atom_id back to users.',
  inputSchema: {
    type: 'object',
    properties: {
      strategy: { type: 'string' },
      org_id: { type: 'integer' },
      change_id: { type: 'string', description: 'Internal id; prefer (repo, pr).' },
      repo: { type: 'string', description: 'GitHub owner/repo.' },
      pr: { type: 'integer', description: 'Pull request number.' },
      pr_id: { type: 'string' },
      query: { type: 'string' },
      files: { type: 'array', items: { type: 'string' } },
      budget_tokens: { type: 'integer' },
    },
    required: ['strategy', 'org_id'],
  },
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = ContextArgs.parse(args);
    // Resolve human (repo, pr) → internal change_id for change-scoped strategies.
    let change_id = parsed.change_id;
    const needsChange =
      parsed.strategy === 'change_view' ||
      parsed.strategy === 'pr_review' ||
      parsed.strategy === 'agent_verify' ||
      parsed.strategy === 'phase3_drift';
    if (needsChange && !change_id && parsed.repo && parsed.pr) {
      change_id = await resolveChangeId(
        { repo: parsed.repo, pr: parsed.pr },
        jwt,
        parsed.org_id,
      );
    }
    const body: Record<string, unknown> = {
      strategy: parsed.strategy,
      org_id: parsed.org_id,
      inputs: {
        ...(change_id ? { change_id } : {}),
        ...(parsed.pr_id ? { pr_id: parsed.pr_id } : {}),
        ...(parsed.query ? { query: parsed.query, question: parsed.query } : {}),
        ...(parsed.files ? { files: parsed.files } : {}),
        ...(parsed.budget_tokens ? { budget_tokens: parsed.budget_tokens } : {}),
      },
    };
    const res = await brainApi.post('/v1/context', body, { jwt });
    return projectListResponse(res, projectTimelineItem);
  },
};
