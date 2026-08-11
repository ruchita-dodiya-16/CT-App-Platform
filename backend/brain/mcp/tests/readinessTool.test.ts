import { describe, it, expect, vi } from 'vitest';
import { changeReadinessTool, changeReadinessExplainTool } from '../src/tools/readinessTool.js';
import { brainApi } from '../src/httpClient.js';

vi.mock('../src/httpClient.js', () => ({
  brainApi: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

describe('readinessTool', () => {
  it('T-016: change_readiness_tool_round_trips_payload', async () => {
    /*
    brain.change.readiness tool with {change_id,org_id,jwt} returns exactly the body of GET /v1/changes/{id}/readiness;
    brain.change.readiness.explain returns the body of GET .../explain (narrative populated);
    cross-tenant org_id yields 404 propagated to MCP error.
    */
    const mockResponse = { score: 85, band: 'ready' };
    vi.mocked(brainApi.get).mockResolvedValueOnce(mockResponse);

    const result = await changeReadinessTool.invoke({ change_id: 'ch_1', org_id: 1 }, 'jwt');
    expect(result).toEqual(mockResponse);
    expect(brainApi.get).toHaveBeenCalledWith('/v1/changes/ch_1/readiness?org_id=1', { jwt: 'jwt', orgId: 1 });

    const mockExplainResponse = { score: 85, band: 'ready', narrative: 'test' };
    vi.mocked(brainApi.get).mockResolvedValueOnce(mockExplainResponse);

    const explainResult = await changeReadinessExplainTool.invoke({ change_id: 'ch_1', org_id: 1 }, 'jwt');
    expect(explainResult).toEqual(mockExplainResponse);
    expect(brainApi.get).toHaveBeenCalledWith('/v1/changes/ch_1/readiness/explain?org_id=1', { jwt: 'jwt', orgId: 1 });
  });
});
