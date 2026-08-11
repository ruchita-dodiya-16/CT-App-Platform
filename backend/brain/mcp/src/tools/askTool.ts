import { z } from 'zod';
import { platformApi } from '../httpClient.js';

const AskArgs = z.object({
  question: z.string().min(2).max(4000),
  intent_hint: z.string().max(64).optional(),
  context: z
    .object({
      repo: z.string().max(512).optional(),
      pr: z.number().int().positive().optional(),
      change_id: z.string().max(128).optional(),
      channel: z.string().max(128).optional(),
      thread_id: z.string().max(128).optional(),
      files: z.array(z.string().max(512)).max(64).optional(),
    })
    .partial()
    .optional(),
  budget_tokens: z.number().int().positive().max(32000).optional(),
  explain: z.boolean().optional(),
});

/**
 * brain.ask
 *
 * Plan §4.7: universal Q&A surface. Routes the natural-language question
 * to the right fusion strategy (ship-now, design-history, incident-
 * response, expert-finder, org-context, pr-value, slack-qa, compliance)
 * and returns a sourced, audit-stamped answer.
 *
 * IMPORTANT: This tool calls the **Platform** `/v1/brain/ask` endpoint,
 * not Brain directly. The Platform owns the intent router, repo-RBAC
 * citation filter, PII safety net, soft rate limit, and audit-chain
 * stamping. Going direct to Brain here would bypass all of those.
 */
export const askTool = {
  name: 'brain.ask',
  description:
    'Ask the Brain a free-text question. Returns a sourced answer with typed citations and an audit-chain receipt. Prefer this over brain.query for natural-language asks.',
  inputSchema: {
    type: 'object',
    properties: {
      question: { type: 'string', description: 'Natural-language question.' },
      intent_hint: {
        type: 'string',
        description:
          "Override the auto router; use a strategy id like 'ship_now', 'design_history', 'incident_response', 'expert_finder', 'org_context', 'pr_value', 'slack_qa', 'compliance'.",
      },
      context: {
        type: 'object',
        properties: {
          repo: { type: 'string' },
          pr: { type: 'integer' },
          change_id: { type: 'string' },
          channel: { type: 'string' },
          thread_id: { type: 'string' },
          files: { type: 'array', items: { type: 'string' } },
        },
      },
      budget_tokens: { type: 'integer' },
      explain: { type: 'boolean' },
    },
    required: ['question'],
  },
  async invoke(args: unknown, jwt: string): Promise<unknown> {
    const parsed = AskArgs.parse(args);
    const body: Record<string, unknown> = {
      question: parsed.question,
      context: parsed.context ?? {},
      ...(parsed.intent_hint ? { intent_hint: parsed.intent_hint } : {}),
      ...(parsed.budget_tokens ? { budget_tokens: parsed.budget_tokens } : {}),
      ...(parsed.explain ? { explain: parsed.explain } : {}),
    };
    return await platformApi.post('/v1/brain/ask', body, { jwt });
  },
};
