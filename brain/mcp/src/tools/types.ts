import { z } from 'zod';

export const QueryArgs = z.object({
  query: z.string().min(1),
  org_id: z.number().int().positive().optional(),
  limit: z.number().int().positive().max(200).optional(),
});

export const ContextArgs = z.object({
  strategy: z.enum([
    'pr_review',
    'ide_guidance',
    'phase3_drift',
    'governance',
    'slack_qa',
    'change_view',
    'agent_verify',
  ]),
  org_id: z.number().int().positive(),
  change_id: z.string().optional(),
  pr_id: z.string().optional(),
  query: z.string().optional(),
  files: z.array(z.string()).optional(),
  budget_tokens: z.number().int().positive().max(64000).optional(),
});

export const ListAtomsArgs = z.object({
  org_id: z.number().int().positive(),
  type: z.string().optional(),
  change_id: z.string().optional(),
  limit: z.number().int().positive().max(500).optional(),
  offset: z.number().int().nonnegative().optional(),
});

export const ChangeTimelineArgs = z.object({
  change_id: z.string().min(1),
  org_id: z.number().int().positive(),
});

export const ChangeVerifyArgs = z.object({
  change_id: z.string().min(1),
  org_id: z.number().int().positive(),
  agent: z.object({
    id: z.string(),
    kind: z.enum(['cursor', 'claude_code', 'antigravity', 'custom']),
    version: z.string().optional(),
    prompt_version: z.string().optional(),
    human_in_the_loop: z.boolean().optional(),
  }),
  proposed_action: z.object({
    kind: z.enum([
      'code_edit',
      'shell_command',
      'pr_merge',
      'deploy',
      'policy_write',
      'custom',
    ]),
    summary: z.string(),
    diff_unified: z.string().optional(),
    files: z.array(z.string()).optional(),
    commands: z.array(z.string()).optional(),
    target_env: z.enum(['prod', 'staging']).nullable().optional(),
    evidence: z.string().optional(),
  }),
  explain: z.boolean().optional(),
});
