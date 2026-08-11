import { brainApi } from '../httpClient.js';
import { ChangeTimelineArgs } from './types.js';
import {
  projectListResponse,
  projectTimelineItem,
  resolveChangeId,
} from './view.js';

export const changeTimelineTool = {
  name: 'brain.change.timeline',
  description:
    'Return the full timeline for a Change (Intent → Decisions → PRs → CI → Deploys → Incidents → Feedback) plus the readiness tile. Prefer (repo, pr) as input from users; change_id is supported for internal callers. Each timeline item has a `display.headline` to show to humans — do not display change_id / atom_id to end users.',
  inputSchema: {
    type: 'object',
    properties: {
      change_id: { type: 'string', description: 'Internal id; prefer (repo, pr).' },
      repo: { type: 'string', description: 'GitHub owner/repo (e.g. jimil-ct/Test-repo).' },
      pr: { type: 'integer', description: 'Pull request number.' },
      org_id: { type: 'integer' },
    },
    required: ['org_id'],
  },
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = ChangeTimelineArgs.parse(args);
    const changeId = await resolveChangeId(
      { change_id: parsed.change_id, repo: parsed.repo, pr: parsed.pr },
      jwt,
      parsed.org_id,
    );
    const params = new URLSearchParams({ org_id: String(parsed.org_id) });
    const res = await brainApi.get(
      `/v1/changes/${encodeURIComponent(changeId)}/timeline?${params.toString()}`,
      { jwt },
    );
    return projectListResponse(res, projectTimelineItem);
  },
};
