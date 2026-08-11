import { brainApi } from '../httpClient.js';
import { ListAtomsArgs } from './types.js';

export const atomsListTool = {
  name: 'brain.atoms.list',
  description: 'List atoms with optional filters (type, change_id, paginated).',
  inputSchema: {
    type: 'object',
    properties: {
      org_id: { type: 'integer' },
      type: { type: 'string' },
      change_id: { type: 'string' },
      limit: { type: 'integer', maximum: 500 },
      offset: { type: 'integer' },
    },
    required: ['org_id'],
  },
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = ListAtomsArgs.parse(args);
    const params = new URLSearchParams();
    params.set('org_id', String(parsed.org_id));
    if (parsed.type) params.set('type', parsed.type);
    if (parsed.change_id) params.set('change_id', parsed.change_id);
    params.set('limit', String(parsed.limit ?? 50));
    params.set('offset', String(parsed.offset ?? 0));
    return brainApi.get(`/v1/atoms?${params.toString()}`, { jwt });
  },
};
