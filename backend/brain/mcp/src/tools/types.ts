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
  // PR-first alternate input — either change_id OR (repo, pr) must be set
  // for change-scoped strategies. The MCP server resolves repo+pr to a
  // change_id before forwarding to brain-api.
  repo: z.string().optional(),
  pr: z.number().int().positive().optional(),
  query: z.string().optional(),
  files: z.array(z.string()).optional(),
  budget_tokens: z.number().int().positive().max(64000).optional(),
});

export const ListAtomsArgs = z.object({
  org_id: z.number().int().positive(),
  type: z.string().optional(),
  change_id: z.string().optional(),
  repo: z.string().optional(),
  pr: z.number().int().positive().optional(),
  limit: z.number().int().positive().max(500).optional(),
  offset: z.number().int().nonnegative().optional(),
});

export const ChangeTimelineArgs = z
  .object({
    change_id: z.string().min(1).optional(),
    repo: z.string().optional(),
    pr: z.number().int().positive().optional(),
    org_id: z.number().int().positive(),
  })
  .refine((v) => v.change_id || (v.repo && v.pr), {
    message: 'Provide either change_id OR (repo, pr).',
  });

export const ChangeVerifyArgs = z
  .object({
    change_id: z.string().min(1).optional(),
    repo: z.string().optional(),
    pr: z.number().int().positive().optional(),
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
  })
  .refine((v) => v.change_id || (v.repo && v.pr), {
    message: 'Provide either change_id OR (repo, pr).',
  });

export const ReadinessGetArgs = z.object({
  change_id: z.string().min(1),
  org_id: z.number().int(),
});

export const ReadinessExplainArgs = z.object({
  change_id: z.string().min(1),
  org_id: z.number().int(),
});

export const ReadinessHistoryArgs = z.object({
  change_id: z.string().min(1),
  org_id: z.number().int(),
  limit: z.number().int().min(1).max(200).optional(),
  before: z.string().datetime().optional(),
});

export const ReadinessPreviewArgs = z.object({
  change_id: z.string().min(1),
  org_id: z.number().int(),
  agent: z.object({
    id: z.string(),
    kind: z.enum(['cursor', 'claude_code', 'antigravity', 'custom', 'human']),
    human_in_the_loop: z.boolean().optional(),
  }),
  proposed_action: z.object({
    kind: z.string(),
    summary: z.string(),
    diff_unified: z.string().optional(),
    files: z.array(z.string()).default([]),
    target_env: z.enum(['prod', 'staging']).nullable().optional(),
  }),
});
