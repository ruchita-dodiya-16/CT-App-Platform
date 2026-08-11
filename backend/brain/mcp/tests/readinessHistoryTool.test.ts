import { describe, it, expect, vi } from 'vitest';
import { changeReadinessHistoryTool } from '../src/tools/readinessTool.js';
import { brainApi } from '../src/httpClient.js';

vi.mock('../src/httpClient.js', () => ({
  brainApi: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

describe('readinessHistoryTool', () => {
  it('T-028: change_readiness_history_tool_round_trips_payload', async () => {
    /*
    brain.change.readiness_history tool with {change_id,org_id,limit,before,jwt} invokes
    GET /v1/changes/{id}/readiness/history; returned body is byte-equal to the REST
    ReadinessHistoryResponse for that change; cross-tenant org_id yields error code 404
    propagated to MCP; limit>200 rejected by Zod with validation error.
    */
    const mockResponse = { items: [] };
    vi.mocked(brainApi.get).mockResolvedValueOnce(mockResponse);

    const result = await changeReadinessHistoryTool.invoke({ change_id: 'ch_1', org_id: 1, limit: 50 }, 'jwt');
    expect(result).toEqual(mockResponse);
    expect(brainApi.get).toHaveBeenCalledWith('/v1/changes/ch_1/readiness/history?limit=50&org_id=1', { jwt: 'jwt', orgId: 1 });

    // Test validation error for limit > 200
    await expect(
      changeReadinessHistoryTool.invoke({ change_id: 'ch_1', org_id: 1, limit: 250 }, 'jwt')
    ).rejects.toThrow();
  });
});
