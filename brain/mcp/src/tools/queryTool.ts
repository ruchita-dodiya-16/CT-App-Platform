import { brainApi } from '../httpClient.js';
import { QueryArgs } from './types.js';

export const queryTool = {
  name: 'brain.query',
  description:
    'Run a structured Brain query (NL or DSL). Returns matching atoms with provenance.',
  inputSchema: {
    type: 'object',
    properties: {
      query: { type: 'string', description: 'Natural-language or DSL query' },
      org_id: { type: 'integer' },
      limit: { type: 'integer', maximum: 200 },
    },
    required: ['query'],
  },
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = QueryArgs.parse(args);
    return brainApi.post('/v1/query', parsed, { jwt });
  },
};
