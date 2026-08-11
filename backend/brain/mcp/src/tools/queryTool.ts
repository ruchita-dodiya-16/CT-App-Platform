import { brainApi } from '../httpClient.js';
import { QueryArgs } from './types.js';
import { projectListResponse, projectTimelineItem } from './view.js';

/**
 * brain.query
 *
 * Pure cosine-similarity vector search across every atom type (code, decision,
 * function, change, …). Routes to brain-api `POST /v1/search`, which embeds
 * the query via brain-embedder and runs an HNSW ANN scan over the
 * postgres-brain `embeddings` table (p95 ~120ms warm).
 *
 * This replaces the previous behaviour where `brain.query` hit /v1/query
 * (a structured DSL that silently ignored the free-text input and returned
 * the 50 most-recent atoms).
 */
export const queryTool = {
  name: 'brain.query',
  description:
    'Ask the Brain to find atoms most relevant to a topic / question. Pure semantic vector search across code, decisions, functions, discussions, changes. Returns ranked items with `display.headline` for rendering — never echo change_id / atom_id to users. Use `atom_types` to scope (e.g. ["code","function"]).',
  inputSchema: {
    type: 'object',
    properties: {
      query: { type: 'string', description: 'Natural-language query.' },
      org_id: { type: 'integer' },
      limit: {
        type: 'integer',
        maximum: 100,
        description: 'Max items to return (default 10).',
      },
      atom_types: {
        type: 'array',
        items: { type: 'string' },
        description:
          'Restrict matches to these atom types (e.g. ["code","decision","function"]).',
      },
    },
    required: ['query'],
  },
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = QueryArgs.parse(args);
    if (parsed.org_id === undefined) {
      throw new Error('org_id is required for brain.query');
    }
    const body: Record<string, unknown> = {
      query: parsed.query,
      org_id: parsed.org_id,
      limit: parsed.limit ?? 10,
    };
    // Pass atom_types through if the caller supplied them on the raw arg
    // bag (Zod schema strips unknown keys, so we look at the input directly).
    const raw = (args ?? {}) as Record<string, unknown>;
    if (Array.isArray(raw.atom_types) && raw.atom_types.length > 0) {
      body.atom_types = raw.atom_types;
    }
    const res = await brainApi.post('/v1/search', body, { jwt });
    return projectListResponse(res, projectTimelineItem);
  },
};
