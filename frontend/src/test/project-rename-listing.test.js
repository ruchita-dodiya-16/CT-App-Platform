/**
 * Tests for project rename from listing page (Bug 7).
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';

// Simulate the rename handler logic extracted from ProjectsPage
function makeHandleRename({ apiUpdate, refetch, setToast }) {
  return async function handleRename(projectId, newName) {
    try {
      await apiUpdate(projectId, { name: newName });
      refetch();
      setToast({ type: 'success', msg: `Renamed to "${newName}"` });
    } catch (err) {
      setToast({ type: 'error', msg: err.message || 'Failed to rename project' });
    }
  };
}

// Simulate the inline rename form submit logic
function makeHandleRenameSubmit({ originalName, newName, onRename, projectId, setRenaming }) {
  return function handleRenameSubmit() {
    const trimmed = newName.trim();
    if (!trimmed || trimmed === originalName) {
      setRenaming(false);
      return;
    }
    onRename(projectId, trimmed);
    setRenaming(false);
  };
}

describe('handleRename in ProjectsPage', () => {
  let mockApiUpdate;
  let mockRefetch;
  let mockSetToast;

  beforeEach(() => {
    mockApiUpdate = vi.fn().mockResolvedValue({});
    mockRefetch = vi.fn();
    mockSetToast = vi.fn();
  });

  it('calls updateProject API with projectId and new name', async () => {
    const handleRename = makeHandleRename({
      apiUpdate: mockApiUpdate,
      refetch: mockRefetch,
      setToast: mockSetToast,
    });

    await handleRename(5, 'Updated Name');

    expect(mockApiUpdate).toHaveBeenCalledWith(5, { name: 'Updated Name' });
  });

  it('calls refetch after successful rename', async () => {
    const handleRename = makeHandleRename({
      apiUpdate: mockApiUpdate,
      refetch: mockRefetch,
      setToast: mockSetToast,
    });

    await handleRename(5, 'Updated Name');

    expect(mockRefetch).toHaveBeenCalled();
  });

  it('shows success toast on successful rename', async () => {
    const handleRename = makeHandleRename({
      apiUpdate: mockApiUpdate,
      refetch: mockRefetch,
      setToast: mockSetToast,
    });

    await handleRename(5, 'Updated Name');

    expect(mockSetToast).toHaveBeenCalledWith({
      type: 'success',
      msg: 'Renamed to "Updated Name"',
    });
  });

  it('shows error toast on API failure', async () => {
    mockApiUpdate = vi.fn().mockRejectedValue(new Error('Conflict'));
    const handleRename = makeHandleRename({
      apiUpdate: mockApiUpdate,
      refetch: mockRefetch,
      setToast: mockSetToast,
    });

    await handleRename(5, 'Updated Name');

    expect(mockSetToast).toHaveBeenCalledWith({
      type: 'error',
      msg: 'Conflict',
    });
    expect(mockRefetch).not.toHaveBeenCalled();
  });
});

describe('ProjectCard inline rename submit guard', () => {
  it('does not call onRename when name is unchanged', () => {
    const mockOnRename = vi.fn();
    const setRenaming = vi.fn();

    const submit = makeHandleRenameSubmit({
      originalName: 'My App',
      newName: 'My App',
      onRename: mockOnRename,
      projectId: 1,
      setRenaming,
    });
    submit();

    expect(mockOnRename).not.toHaveBeenCalled();
    expect(setRenaming).toHaveBeenCalledWith(false);
  });

  it('does not call onRename when name is empty', () => {
    const mockOnRename = vi.fn();
    const setRenaming = vi.fn();

    const submit = makeHandleRenameSubmit({
      originalName: 'My App',
      newName: '   ',
      onRename: mockOnRename,
      projectId: 1,
      setRenaming,
    });
    submit();

    expect(mockOnRename).not.toHaveBeenCalled();
  });

  it('calls onRename when name has changed', () => {
    const mockOnRename = vi.fn();
    const setRenaming = vi.fn();

    const submit = makeHandleRenameSubmit({
      originalName: 'My App',
      newName: 'My Better App',
      onRename: mockOnRename,
      projectId: 1,
      setRenaming,
    });
    submit();

    expect(mockOnRename).toHaveBeenCalledWith(1, 'My Better App');
    expect(setRenaming).toHaveBeenCalledWith(false);
  });
});
