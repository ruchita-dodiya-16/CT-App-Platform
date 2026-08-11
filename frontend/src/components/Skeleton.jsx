import React from "react";
import { Skeleton as BoneSkeleton } from "boneyard-js/react";

/**
 * Reusable skeleton/loading components for consistent loading states.
 * BoneYardSkeleton wraps boneyard-js for auto-generated pixel-perfect skeletons.
 *
 * Usage: pass a `fixture` with mock JSX that mirrors your real component layout.
 * boneyard-js renders the fixture during capture to produce layout-accurate bones.
 * When no bones file exists yet, the fixture also serves as the visual fallback.
 */

export function BoneYardSkeleton({ name, loading, children, fixture, fallback, className, color }) {
  return (
    <BoneSkeleton
      name={name}
      loading={loading}
      className={className}
      animate="pulse"
      color={color || "var(--surface-2, #2a2d35)"}
      fixture={fixture}
      fallback={fallback}
    >
      {children}
    </BoneSkeleton>
  );
}

// Base skeleton block — uses theme tokens so it blends on dark/light backgrounds
export function Skeleton({ className = "", ...props }) {
  return (
    <div
      className={`animate-pulse rounded bg-surface-2 ${className}`}
      {...props}
    />
  );
}

// Spinner loader
export function Spinner({ size = "md", className = "" }) {
  const sizes = {
    sm: "h-4 w-4",
    md: "h-5 w-5",
    lg: "h-8 w-8",
    xl: "h-12 w-12",
  };

  return (
    <svg
      className={`animate-spin ${sizes[size]} ${className}`}
      fill="none"
      viewBox="0 0 24 24"
    >
      <circle
        className="opacity-25"
        cx="12"
        cy="12"
        r="10"
        stroke="currentColor"
        strokeWidth="4"
      />
      <path
        className="opacity-75"
        fill="currentColor"
        d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
      />
    </svg>
  );
}

// Loading state with spinner and message
export function LoadingState({ message = "Loading...", className = "" }) {
  return (
    <div className={`flex items-center justify-center py-8 ${className}`}>
      <div className="flex items-center gap-3 text-text-2">
        <Spinner />
        <span className="text-sm">{message}</span>
      </div>
    </div>
  );
}

// Repository card skeleton
export function RepoCardSkeleton() {
  return (
    <div className="rounded-2xl border border-border bg-surface p-4 shadow-sm">
      <div className="flex items-center justify-between gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <Skeleton className="h-5 w-5 rounded" />
            <Skeleton className="h-6 w-48" />
            <Skeleton className="h-5 w-16 rounded-full" />
          </div>
          <Skeleton className="mt-2 h-4 w-32" />
        </div>
        <div className="flex items-center gap-3">
          <Skeleton className="h-10 w-56 rounded-xl" />
          <Skeleton className="h-10 w-40 rounded-xl" />
          <Skeleton className="h-8 w-20 rounded-lg" />
        </div>
      </div>
    </div>
  );
}

// Repository list skeleton
export function RepoListSkeleton({ count = 3 }) {
  return (
    <div className="space-y-3">
      {Array.from({ length: count }).map((_, i) => (
        <RepoCardSkeleton key={i} />
      ))}
    </div>
  );
}

// Chat item skeleton for sidebar
export function ChatItemSkeleton() {
  return (
    <div className="rounded-lg px-3 py-2.5">
      <div className="flex items-start justify-between gap-2 mb-1">
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-3 w-12" />
      </div>
      <Skeleton className="h-3 w-full mt-1" />
      <Skeleton className="h-3 w-2/3 mt-1" />
    </div>
  );
}

// Chat list skeleton for sidebar
export function ChatListSkeleton({ count = 5 }) {
  return (
    <div className="space-y-1 px-3 pb-3">
      {Array.from({ length: count }).map((_, i) => (
        <ChatItemSkeleton key={i} />
      ))}
    </div>
  );
}

// Settings card skeleton
export function SettingsCardSkeleton() {
  return (
    <div className="rounded-lg border border-border p-4">
      <div className="flex items-start justify-between">
        <div className="flex items-center gap-3">
          <Skeleton className="h-6 w-6 rounded" />
          <div>
            <Skeleton className="h-5 w-32" />
            <Skeleton className="h-4 w-48 mt-1" />
          </div>
        </div>
        <Skeleton className="h-6 w-11 rounded-full" />
      </div>
    </div>
  );
}

// Notification settings skeleton
export function NotificationSettingsSkeleton({ count = 3 }) {
  return (
    <div className="space-y-4">
      {Array.from({ length: count }).map((_, i) => (
        <SettingsCardSkeleton key={i} />
      ))}
    </div>
  );
}

// Table row skeleton
export function TableRowSkeleton({ columns = 4 }) {
  return (
    <tr>
      {Array.from({ length: columns }).map((_, i) => (
        <td key={i} className="px-4 py-3">
          <Skeleton className="h-4 w-full" />
        </td>
      ))}
    </tr>
  );
}

// Table skeleton
export function TableSkeleton({ rows = 5, columns = 4 }) {
  return (
    <div className="overflow-hidden rounded-lg border border-border">
      <table className="w-full">
        <thead className="bg-surface-2">
          <tr>
            {Array.from({ length: columns }).map((_, i) => (
              <th key={i} className="px-4 py-3">
                <Skeleton className="h-4 w-20" />
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {Array.from({ length: rows }).map((_, i) => (
            <TableRowSkeleton key={i} columns={columns} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

// Full page loading overlay
export function PageLoader({ message = "Loading..." }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-bg/80 backdrop-blur-sm">
      <div className="flex flex-col items-center gap-4">
        <Spinner size="xl" className="text-text" />
        <p className="text-sm font-medium text-text-2">{message}</p>
      </div>
    </div>
  );
}

// Inline loading indicator
export function InlineLoader({ message }) {
  return (
    <span className="inline-flex items-center gap-2 text-sm text-text-3">
      <Spinner size="sm" />
      {message && <span>{message}</span>}
    </span>
  );
}

// Button with loading state
export function LoadingButton({
  loading = false,
  disabled = false,
  loadingText = "Loading...",
  children,
  className = "",
  ...props
}) {
  return (
    <button
      disabled={loading || disabled}
      className={`relative inline-flex items-center justify-center gap-2 transition-all ${
        loading || disabled ? 'opacity-70 cursor-not-allowed' : ''
      } ${className}`}
      {...props}
    >
      {loading && (
        <Spinner size="sm" className="absolute left-1/2 -translate-x-1/2" />
      )}
      <span className={loading ? 'invisible' : ''}>{children}</span>
    </button>
  );
}

// Overlay loader for sections
export function SectionLoader({ message = "Loading..." }) {
  return (
    <div className="absolute inset-0 z-10 flex items-center justify-center bg-bg/70 backdrop-blur-[2px] rounded-lg">
      <div className="flex items-center gap-3 text-text-2">
        <Spinner />
        <span className="text-sm font-medium">{message}</span>
      </div>
    </div>
  );
}

// Card loading overlay
export function CardLoader() {
  return (
    <div className="absolute inset-0 z-10 flex items-center justify-center bg-bg/80 rounded-lg">
      <Spinner className="text-text-3" />
    </div>
  );
}

// Assessment page skeleton
export function AssessmentSkeleton() {
  return (
    <div className="mx-auto w-full max-w-6xl px-6 py-6">
      {/* Header */}
      <div className="mb-4 flex items-center justify-between">
        <Skeleton className="h-10 w-48 rounded-xl" />
        <div className="flex items-center gap-2">
          <Skeleton className="h-6 w-32 rounded-full" />
          <Skeleton className="h-6 w-20 rounded-full" />
        </div>
      </div>

      {/* Tabs */}
      <div className="mb-4 flex gap-3 rounded-xl bg-surface-2 p-2">
        <Skeleton className="h-10 flex-1 rounded-lg" />
        <Skeleton className="h-10 flex-1 rounded-lg" />
        <Skeleton className="h-10 flex-1 rounded-lg" />
      </div>

      {/* Content */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-[360px_1fr]">
        <div className="rounded-2xl border border-border p-4">
          <Skeleton className="h-6 w-32 mb-3" />
          <div className="space-y-2">
            {Array.from({ length: 8 }).map((_, i) => (
              <Skeleton key={i} className="h-6 w-full" />
            ))}
          </div>
        </div>
        <div className="rounded-2xl border border-border p-4">
          <Skeleton className="h-6 w-48 mb-4" />
          <div className="space-y-3">
            {Array.from({ length: 12 }).map((_, i) => (
              <Skeleton key={i} className="h-4 w-full" />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

// Triage Repository Card Skeleton
export function TriageRepoCardSkeleton() {
  return (
    <div className="rounded-xl border border-border bg-surface p-5 shadow-sm">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Skeleton className="h-10 w-10 rounded-lg" />
          <div>
            <Skeleton className="h-5 w-48 mb-1" />
            <Skeleton className="h-4 w-32" />
          </div>
        </div>
        <div className="flex items-center gap-3">
          <Skeleton className="h-8 w-24 rounded-lg" />
          <Skeleton className="h-8 w-32 rounded-lg" />
          <Skeleton className="h-8 w-28 rounded-lg" />
        </div>
      </div>
    </div>
  );
}

// Triage Repositories Page Skeleton
export function TriageRepoListSkeleton({ count = 4 }) {
  return (
    <div className="space-y-4">
      {Array.from({ length: count }).map((_, i) => (
        <TriageRepoCardSkeleton key={i} />
      ))}
    </div>
  );
}

// Triage Findings Table Skeleton
export function TriageFindingsSkeleton({ rows = 6 }) {
  return (
    <div className="space-y-4">
      {/* Stats cards skeleton */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="rounded-2xl border border-border bg-surface p-5">
            <Skeleton className="h-4 w-20 mb-2" />
            <Skeleton className="h-8 w-12 mb-1" />
            <Skeleton className="h-3 w-16" />
          </div>
        ))}
      </div>

      {/* Filter bar skeleton */}
      <div className="flex items-center gap-3 p-4 bg-surface rounded-xl border border-border">
        <Skeleton className="h-10 flex-1 rounded-lg" />
        <Skeleton className="h-10 w-32 rounded-lg" />
        <Skeleton className="h-10 w-32 rounded-lg" />
        <Skeleton className="h-10 w-24 rounded-lg" />
      </div>

      {/* Table skeleton */}
      <div className="bg-surface rounded-xl border border-border overflow-hidden">
        <div className="border-b border-border bg-surface-2 px-4 py-3 flex gap-4">
          <Skeleton className="h-4 w-24" />
          <Skeleton className="h-4 flex-1" />
          <Skeleton className="h-4 w-16" />
          <Skeleton className="h-4 w-20" />
          <Skeleton className="h-4 w-24" />
          <Skeleton className="h-4 w-20" />
        </div>
        {Array.from({ length: rows }).map((_, i) => (
          <div key={i} className="border-b border-border/50 px-4 py-4 flex gap-4 items-center">
            <Skeleton className="h-4 w-24" />
            <Skeleton className="h-4 flex-1" />
            <Skeleton className="h-6 w-16 rounded-full" />
            <Skeleton className="h-4 w-12" />
            <Skeleton className="h-4 w-20" />
            <Skeleton className="h-8 w-20 rounded-lg" />
          </div>
        ))}
      </div>
    </div>
  );
}

// Project Analysis Card Skeleton
export function ProjectCardSkeleton() {
  return (
    <div className="rounded-xl border border-border bg-surface p-4 shadow-sm">
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <Skeleton className="h-10 w-10 rounded-lg" />
          <div>
            <Skeleton className="h-5 w-44 mb-1.5" />
            <Skeleton className="h-4 w-56" />
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Skeleton className="h-9 w-28 rounded-lg" />
          <Skeleton className="h-9 w-20 rounded-lg" />
          <Skeleton className="h-9 w-20 rounded-lg" />
        </div>
      </div>
    </div>
  );
}

// Project Analysis Listing Page Skeleton
export function ProjectListingSkeleton({ count = 3 }) {
  return (
    <div className="space-y-6 p-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Skeleton className="h-7 w-48 mb-2" />
          <Skeleton className="h-4 w-96" />
        </div>
        <Skeleton className="h-10 w-36 rounded-lg" />
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="rounded-xl border border-border bg-surface p-4">
            <Skeleton className="h-4 w-28 mb-2" />
            <Skeleton className="h-8 w-12 mb-1" />
            <Skeleton className="h-3 w-20" />
          </div>
        ))}
      </div>
      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="mb-4 flex items-center justify-between gap-3">
          <Skeleton className="h-6 w-36" />
          <Skeleton className="h-9 w-48 rounded-lg" />
        </div>
        <div className="space-y-3">
          {Array.from({ length: count }).map((_, i) => (
            <ProjectCardSkeleton key={i} />
          ))}
        </div>
      </div>
    </div>
  );
}

// Project Canvas Page Skeleton
export function ProjectCanvasSkeleton() {
  return (
    <div className="w-full max-w-full space-y-4 py-4 pl-3 pr-16">
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <Skeleton className="h-9 w-9 rounded-lg" />
          <div>
            <Skeleton className="h-6 w-48 mb-1" />
            <Skeleton className="h-4 w-32" />
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Skeleton className="h-9 w-32 rounded-lg" />
          <Skeleton className="h-9 w-32 rounded-lg" />
        </div>
      </div>
      <div className="rounded-xl border border-border bg-surface" style={{ height: 480 }}>
        <div className="flex items-center gap-2 border-b border-border px-4 py-2">
          <Skeleton className="h-8 w-56 rounded-lg" />
          <Skeleton className="h-8 w-8 rounded-lg" />
          <Skeleton className="h-8 w-28 rounded-lg" />
        </div>
        <div className="flex items-center justify-center h-[420px]">
          <div className="flex flex-col items-center gap-3">
            <Skeleton className="h-28 w-48 rounded-xl" />
            <Skeleton className="h-4 w-36" />
          </div>
        </div>
      </div>
    </div>
  );
}

// Integration Provider Card Skeleton
export function IntegrationProviderCardSkeleton() {
  return (
    <div className="rounded-xl border border-border bg-surface p-6 shadow-sm">
      <div className="flex items-start justify-between mb-4">
        <div className="flex items-start gap-3">
          <Skeleton className="h-10 w-10 rounded-lg" />
          <div>
            <Skeleton className="h-5 w-40 mb-2" />
            <Skeleton className="h-4 w-24" />
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Skeleton className="h-9 w-9 rounded-lg" />
          <Skeleton className="h-9 w-9 rounded-lg" />
          <Skeleton className="h-9 w-9 rounded-lg" />
        </div>
      </div>
      <div className="grid grid-cols-2 gap-4">
        <div>
          <Skeleton className="h-3 w-16 mb-1" />
          <Skeleton className="h-4 w-32" />
        </div>
        <div>
          <Skeleton className="h-3 w-16 mb-1" />
          <Skeleton className="h-4 w-24" />
        </div>
      </div>
    </div>
  );
}

// Integration Provider List Skeleton
export function IntegrationProviderListSkeleton({ count = 2 }) {
  return (
    <div className="space-y-4">
      {Array.from({ length: count }).map((_, i) => (
        <IntegrationProviderCardSkeleton key={i} />
      ))}
    </div>
  );
}

// Repository Onboarding Page Skeleton
export function RepoOnboardingSkeleton() {
  return (
    <div className="space-y-6">
      {/* Provider section skeleton */}
      <div className="rounded-xl border border-border bg-surface p-6">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <Skeleton className="h-10 w-10 rounded-lg" />
            <div>
              <Skeleton className="h-5 w-32 mb-1" />
              <Skeleton className="h-4 w-48" />
            </div>
          </div>
          <Skeleton className="h-10 w-32 rounded-lg" />
        </div>
      </div>

      {/* Repository list skeleton */}
      <div className="space-y-3">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="rounded-xl border border-border bg-surface p-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3">
                <Skeleton className="h-8 w-8 rounded" />
                <div>
                  <Skeleton className="h-5 w-48 mb-1" />
                  <Skeleton className="h-4 w-32" />
                </div>
              </div>
              <div className="flex items-center gap-2">
                <Skeleton className="h-6 w-20 rounded-full" />
                <Skeleton className="h-6 w-16 rounded-full" />
                <Skeleton className="h-8 w-24 rounded-lg" />
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export default Skeleton;
