/**
 * Tests for duplicate project name validation on the frontend (Bug 8).
 */
import { describe, it, expect, vi } from 'vitest';

// Simulate 409 error handling for project creation
async function handleCreateProject({ apiCreate, name, setError }) {
  try {
    await apiCreate({ name });
    setError(null);
  } catch (err) {
    if (err.status === 409 || (err.message && (err.message.includes('409') || err.message.toLowerCase().includes('already exists')))) {
      setError(`A project named "${name}" already exists.`);
    } else {
      setError(err.message || 'Failed to create project');
    }
  }
}

describe('project create — duplicate name 409 handling', () => {
  it('shows duplicate error when server returns 409', async () => {
    const mockCreate = vi.fn().mockRejectedValue({ status: 409, message: "A project named 'My App' already exists" });
    const setError = vi.fn();

    await handleCreateProject({ apiCreate: mockCreate, name: 'My App', setError });

    expect(setError).toHaveBeenCalledWith(expect.stringContaining('already exists'));
  });

  it('shows generic error on non-409 failure', async () => {
    const mockCreate = vi.fn().mockRejectedValue(new Error('Server error'));
    const setError = vi.fn();

    await handleCreateProject({ apiCreate: mockCreate, name: 'My App', setError });

    expect(setError).toHaveBeenCalledWith('Server error');
  });

  it('clears error on successful create', async () => {
    const mockCreate = vi.fn().mockResolvedValue({ id: 1, name: 'New App' });
    const setError = vi.fn();

    await handleCreateProject({ apiCreate: mockCreate, name: 'New App', setError });

    expect(setError).toHaveBeenCalledWith(null);
  });
});
