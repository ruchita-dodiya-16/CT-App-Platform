import { describe, it, expect, vi } from 'vitest';
import { changeReadinessPreviewTool } from '../src/tools/readinessTool.js';
import { brainApi } from '../src/httpClient.js';

vi.mock('../src/httpClient.js', () => ({
  brainApi: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

describe('readinessPreviewTool', () => {
  it('T-029: change_readiness_preview_tool_round_trips_payload', async () => {
    /*
    brain.change.readiness_preview tool with {change_id,org_id,agent,proposed_action,jwt} invokes
    POST /v1/changes/{id}/readiness/preview; returned body is byte-equal to ReadinessReadResponse
    with snapshot_atom_id=null and triggering_event_kind='preview'; identical body within 600s
    returns the cached idempotent response and increments brain_readiness_preview_idempotent_hits_total.
    */
    const mockResponse = { score: 85, band: 'ready', snapshot_atom_id: null, triggering_event_kind: 'preview' };
    vi.mocked(brainApi.post).mockResolvedValueOnce(mockResponse);

    const args = {
      change_id: 'ch_1',
      org_id: 1,
      agent: { id: 'ag_1', kind: 'custom' },
      proposed_action: { kind: 'code_edit', summary: 'test' }
    };

    const result = await changeReadinessPreviewTool.invoke(args, 'jwt');
    expect(result).toEqual(mockResponse);
    expect(brainApi.post).toHaveBeenCalledWith(
      '/v1/changes/ch_1/readiness/preview?org_id=1',
      { agent: args.agent, proposed_action: { ...args.proposed_action, files: [] } },
      { jwt: 'jwt', orgId: 1 }
    );
  });
});
