import { brainApi } from '../httpClient.js';
import { ListAtomsArgs } from './types.js';
import { projectAtom, projectListResponse, resolveChangeId } from './view.js';

export const atomsListTool = {
  name: 'brain.atoms.list',
  description:
    'List atoms with optional filters. Use type="decision" + repo/pr (or change_id) to scope to one PR. Each item has a `display.headline` (e.g. "PR #3 · jimil-ct/Test-repo"). Surface that to users; treat change_id / atom_id as internal identifiers only.',
  inputSchema: {
    type: 'object',
    properties: {
      org_id: { type: 'integer' },
      type: { type: 'string' },
      change_id: { type: 'string', description: 'Internal id; prefer (repo, pr) for user-facing inputs.' },
      repo: { type: 'string', description: 'GitHub owner/repo (e.g. jimil-ct/Test-repo).' },
      pr: { type: 'integer', description: 'Pull request number.' },
      limit: { type: 'integer', maximum: 500 },
      offset: { type: 'integer' },
    },
    required: ['org_id'],
  },
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = ListAtomsArgs.parse(args);
    let changeId = parsed.change_id;
    if (!changeId && parsed.repo && parsed.pr) {
      changeId = await resolveChangeId(
        { repo: parsed.repo, pr: parsed.pr },
        jwt,
        parsed.org_id,
      );
    }
    const params = new URLSearchParams();
    params.set('org_id', String(parsed.org_id));
    if (parsed.type) params.set('type', parsed.type);
    if (changeId) params.set('change_id', changeId);
    params.set('limit', String(parsed.limit ?? 50));
    params.set('offset', String(parsed.offset ?? 0));
    const res = await brainApi.get(`/v1/atoms?${params.toString()}`, { jwt });
    return projectListResponse(res, projectAtom);
  },
};
