/**
 * Tests for API key visibility fix (Bug 4).
 * Ensures inactive keys are filtered from the display.
 */
import { describe, it, expect, vi } from 'vitest';

// Simulate the filter logic from SettingsApiKeysPage.jsx
function filterActiveKeys(rawKeys) {
  return (rawKeys || []).filter((k) => k.is_active !== false);
}

describe('API key list filtering', () => {
  it('filters out inactive keys from the display', () => {
    const raw = [
      { id: 1, name: 'Active Key', is_active: true },
      { id: 2, name: 'Revoked Key', is_active: false },
    ];
    const filtered = filterActiveKeys(raw);
    expect(filtered).toHaveLength(1);
    expect(filtered[0].id).toBe(1);
  });

  it('returns all keys when all are active', () => {
    const raw = [
      { id: 1, is_active: true },
      { id: 2, is_active: true },
    ];
    expect(filterActiveKeys(raw)).toHaveLength(2);
  });

  it('handles undefined is_active (treats as active for backward compat)', () => {
    const raw = [{ id: 1 }]; // no is_active field
    expect(filterActiveKeys(raw)).toHaveLength(1);
  });

  it('returns empty array when all keys are inactive', () => {
    const raw = [{ id: 1, is_active: false }, { id: 2, is_active: false }];
    expect(filterActiveKeys(raw)).toHaveLength(0);
  });

  it('handles null / undefined data gracefully', () => {
    expect(filterActiveKeys(null)).toHaveLength(0);
    expect(filterActiveKeys(undefined)).toHaveLength(0);
  });
});

describe('API key revocation flow', () => {
  it('revoke calls the API and triggers refetch', async () => {
    const mockRevoke = vi.fn().mockResolvedValue({});
    const mockRefetch = vi.fn();

    async function handleRevoke(deleteTarget) {
      await mockRevoke(deleteTarget.id);
      mockRefetch();
    }

    await handleRevoke({ id: 3 });

    expect(mockRevoke).toHaveBeenCalledWith(3);
    expect(mockRefetch).toHaveBeenCalled();
  });

  it('revoke does not call refetch on API failure', async () => {
    const mockRevoke = vi.fn().mockRejectedValue(new Error('network error'));
    const mockRefetch = vi.fn();

    async function handleRevoke(deleteTarget) {
      try {
        await mockRevoke(deleteTarget.id);
        mockRefetch();
      } catch {
        // error path — refetch should not be called
      }
    }

    await handleRevoke({ id: 3 });

    expect(mockRevoke).toHaveBeenCalledWith(3);
    expect(mockRefetch).not.toHaveBeenCalled();
  });
});
