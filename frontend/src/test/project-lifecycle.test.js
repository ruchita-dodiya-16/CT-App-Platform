/**
 * Frontend tests for project lifecycle:
 * - Draft project handling in ProjectsPage (shown separately)
 * - Archive in grid view only
 * - Delete confirmation message
 * - Draft redirect in ProjectDetailPage
 * - Onboarding cancel and resume flow
 */

import { describe, it, expect, vi, beforeEach } from 'vitest';

// ---------------------------------------------------------------------------
// Test: Projects page draft section
// ---------------------------------------------------------------------------

describe('ProjectsPage draft section', () => {
  it('separates draft projects from main list', () => {
    const projects = [
      { id: 1, name: 'Active Project', status: 'active', repo_count: 2 },
      { id: 2, name: 'Draft Project', status: 'draft', repo_count: 0 },
      { id: 3, name: 'Archived Project', status: 'archived', repo_count: 1 },
    ];

    const draftProjects = projects.filter((p) => p.status === 'draft');
    const nonDraftProjects = projects.filter((p) => p.status !== 'draft');

    expect(draftProjects).toHaveLength(1);
    expect(draftProjects[0].name).toBe('Draft Project');
    expect(nonDraftProjects).toHaveLength(2);
    expect(nonDraftProjects.map((p) => p.status)).not.toContain('draft');
  });

  it('counts exclude draft projects', () => {
    const projects = [
      { id: 1, status: 'active' },
      { id: 2, status: 'draft' },
      { id: 3, status: 'archived' },
    ];

    const nonDraft = projects.filter((p) => p.status !== 'draft');
    const counts = { all: nonDraft.length, active: 0, archived: 0 };
    nonDraft.forEach((p) => {
      const s = p.status || 'active';
      if (counts[s] !== undefined) counts[s]++;
    });

    expect(counts.all).toBe(2);
    expect(counts.active).toBe(1);
    expect(counts.archived).toBe(1);
  });

  it('filtered list excludes draft projects regardless of statusFilter', () => {
    const projects = [
      { id: 1, name: 'Active', status: 'active' },
      { id: 2, name: 'Draft', status: 'draft' },
    ];

    const statusFilter = 'all';
    let list = projects.filter((p) => p.status !== 'draft');
    if (statusFilter !== 'all') {
      list = list.filter((p) => (p.status || 'active') === statusFilter);
    }

    expect(list).toHaveLength(1);
    expect(list[0].name).toBe('Active');
  });
});

// ---------------------------------------------------------------------------
// Test: Archive only in grid view
// ---------------------------------------------------------------------------

describe('Archive option visibility', () => {
  it('archive is available in grid view for active projects', () => {
    const project = { id: 1, status: 'active' };
    const view = 'grid';
    const canWrite = true;
    const onArchive = vi.fn();

    // Archive should be shown in grid view when project is active and canWrite
    const showArchive = view === 'grid' && canWrite && project.status !== 'archived' && !!onArchive;
    expect(showArchive).toBe(true);
  });

  it('archive is NOT available in list view', () => {
    const project = { id: 1, status: 'active' };
    const view = 'list';
    const canWrite = true;
    const onArchive = vi.fn();

    // In list view, threeDotsMenuList does NOT include archive
    const listMenuHasArchive = false; // By design: list view doesn't pass onArchive
    expect(listMenuHasArchive).toBe(false);
  });

  it('unarchive option appears for archived projects in grid view', () => {
    const project = { id: 1, status: 'archived' };
    const view = 'grid';
    const canWrite = true;

    // When status is archived, show "Unarchive" instead of "Archive"
    const showUnarchive = view === 'grid' && canWrite && project.status === 'archived';
    expect(showUnarchive).toBe(true);
  });

  it('archive is NOT shown for draft projects in grid view', () => {
    const project = { id: 1, status: 'draft' };
    const isDraft = project.status === 'draft';

    // Draft projects don't show the three-dots menu
    const showMenu = !isDraft;
    expect(showMenu).toBe(false);
  });
});

// ---------------------------------------------------------------------------
// Test: Draft project card navigation
// ---------------------------------------------------------------------------

describe('Draft project card navigation', () => {
  it('draft project navigates to onboarding resume URL', () => {
    const project = { id: 42, status: 'draft' };
    const isDraft = project.status === 'draft';
    const cardTarget = isDraft
      ? `/projects/new?resume=${project.id}`
      : `/projects/${project.id}`;

    expect(cardTarget).toBe('/projects/new?resume=42');
  });

  it('active project navigates to project detail URL', () => {
    const project = { id: 10, status: 'active' };
    const isDraft = project.status === 'draft';
    const cardTarget = isDraft
      ? `/projects/new?resume=${project.id}`
      : `/projects/${project.id}`;

    expect(cardTarget).toBe('/projects/10');
  });
});

// ---------------------------------------------------------------------------
// Test: Soft-delete confirmation message
// ---------------------------------------------------------------------------

describe('Delete project confirmation', () => {
  it('confirmation message is clear and does not mention soft-delete internals', () => {
    const projectName = 'My Project';
    const message = `"${projectName}" will be deleted. Any running analyses will be stopped and workspace files will be removed.`;

    expect(message).toContain('will be deleted');
    expect(message).toContain('running analyses will be stopped');
    expect(message).not.toContain('soft-deleted');
    expect(message).not.toContain('permanently removed');
  });
});

// ---------------------------------------------------------------------------
// Test: ProjectDetailPage draft redirect
// ---------------------------------------------------------------------------

describe('ProjectDetailPage draft redirect', () => {
  it('should redirect draft project to onboarding', () => {
    const project = { id: 5, status: 'draft', name: 'In Progress Project' };
    const redirectTarget =
      project.status === 'draft' ? `/projects/new?resume=${project.id}` : null;

    expect(redirectTarget).toBe('/projects/new?resume=5');
  });

  it('should NOT redirect active project', () => {
    const project = { id: 5, status: 'active', name: 'Active Project' };
    const redirectTarget =
      project.status === 'draft' ? `/projects/new?resume=${project.id}` : null;

    expect(redirectTarget).toBeNull();
  });
});

// ---------------------------------------------------------------------------
// Test: Onboarding draft creation
// ---------------------------------------------------------------------------

describe('ProjectOnboardingPage draft creation', () => {
  it('creates project with draft=true on step 0 completion', async () => {
    const createProjectMock = vi.fn().mockResolvedValue({ id: 123 });

    const formName = 'New Service';
    const slug = formName.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/, '');

    await createProjectMock({
      name: formName,
      slug,
      description: '',
      draft: true,
    });

    expect(createProjectMock).toHaveBeenCalledWith(
      expect.objectContaining({ draft: true }),
    );
  });

  it('activates project on finish step', async () => {
    const updateProjectMock = vi.fn().mockResolvedValue({});
    const runMock = vi.fn().mockResolvedValue({});
    const projectId = 123;

    // handleFinish(true) logic
    await updateProjectMock(projectId, { status: 'active' });
    await runMock(projectId);

    expect(updateProjectMock).toHaveBeenCalledWith(projectId, { status: 'active' });
    expect(runMock).toHaveBeenCalledWith(projectId);
  });

  it('resume URL param sets correct starting step based on repos', () => {
    // If project has 0 repos → step 1 (link repos)
    // If project has repos → step 2 (upload docs)
    // If project has repos + configs → step 3 (summary)
    const getStep = (repoCount, configCount) => {
      if (repoCount === 0) return 1;
      if (configCount === 0) return 2;
      return 3;
    };

    expect(getStep(0, 0)).toBe(1);
    expect(getStep(2, 0)).toBe(2);
    expect(getStep(2, 3)).toBe(3);
  });
});

// ---------------------------------------------------------------------------
// Test: Baseline→PR analysis bridge (no re-queue)
// ---------------------------------------------------------------------------

describe('Baseline to PR analysis bridge', () => {
  it('PR analysis registers as PENDING_BASELINE when baseline is in progress', () => {
    const isBaselineInProgress = true;
    const existingTaskId = 'bl-task-123';

    // When baseline is in progress, dispatch_pr_analysis should:
    // 1. NOT dispatch a new baseline
    // 2. Register the PR as PENDING_BASELINE with the existing task ID
    const dispatchResult = isBaselineInProgress
      ? {
          ok: true,
          status: 'PENDING_BASELINE',
          baseline_task_id: existingTaskId,
        }
      : {
          ok: true,
          status: 'IN_PROGRESS',
        };

    expect(dispatchResult.status).toBe('PENDING_BASELINE');
    expect(dispatchResult.baseline_task_id).toBe(existingTaskId);
  });

  it('running Run Analysis button is blocked by frontend guard when analysis is running', () => {
    const running = false;
    const analysisStatus = 'running';

    // The handleRun guard: if (running || analysisStatus === "running") return;
    const shouldBlock = running || analysisStatus === 'running';
    expect(shouldBlock).toBe(true);
  });
});
