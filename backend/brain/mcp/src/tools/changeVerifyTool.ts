import { brainApi } from '../httpClient.js';
import { ChangeVerifyArgs } from './types.js';
import { projectListResponse, projectTimelineItem, resolveChangeId } from './view.js';

export const changeVerifyTool = {
  name: 'brain.change.verify',
  description:
    'Customer-side agent verification (addendum §1). Returns verdict + score + reasons + precedent. Prefer (repo, pr) input — change_id is supported but should never be shown back to users. Each result item has a `display.headline` (e.g. "policy: SQL injection — severity high"); render those rather than raw atom_ids.',
  inputSchema: {
    type: 'object',
    properties: {
      change_id: { type: 'string', description: 'Internal id; prefer (repo, pr).' },
      repo: { type: 'string', description: 'GitHub owner/repo.' },
      pr: { type: 'integer', description: 'Pull request number.' },
      org_id: { type: 'integer' },
      agent: { type: 'object' },
      proposed_action: { type: 'object' },
      explain: { type: 'boolean' },
    },
    required: ['org_id', 'agent', 'proposed_action'],
  },
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = ChangeVerifyArgs.parse(args);
    const changeId = await resolveChangeId(
      { change_id: parsed.change_id, repo: parsed.repo, pr: parsed.pr },
      jwt,
      parsed.org_id,
    );
    const path = `/v1/changes/${encodeURIComponent(changeId)}/verify${
      parsed.explain ? '?explain=true' : ''
    }`;
    const res = await brainApi.post(
      path,
      {
        org_id: parsed.org_id,
        agent: parsed.agent,
        proposed_action: parsed.proposed_action,
      },
      { jwt },
    );
    return projectListResponse(res, projectTimelineItem);
  },
};
