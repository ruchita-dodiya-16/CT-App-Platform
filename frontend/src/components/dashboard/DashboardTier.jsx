import React from "react";
import { BoneYardSkeleton } from "../Skeleton.jsx";

/**
 * Section wrapper for each dashboard tier.
 * Provides a labeled section with a configurable grid and skeleton state.
 *
 * @param {{
 *   title: string,
 *   subtitle?: string,
 *   children: React.ReactNode,
 *   loading?: boolean,
 *   columns?: string,
 *   skeletonCount?: number,
 * }} props
 */
export function DashboardTier({
  title,
  subtitle,
  children,
  loading = false,
  columns = "grid-cols-1 lg:grid-cols-3",
  skeletonCount = 3,
}) {
  return (
    <section className="space-y-3">
      <div>
        <h2 className="font-display text-sm font-semibold uppercase tracking-wider text-text-3">
          {title}
        </h2>
        {subtitle && <p className="text-xs text-text-3">{subtitle}</p>}
      </div>
      <BoneYardSkeleton
        name={`tier-${title}`}
        loading={loading}
        fixture={
          <div className={`grid gap-4 ${columns}`}>
            {Array.from({ length: skeletonCount }).map((_, i) => (
              <div key={i} className="flex flex-col rounded-md border border-border bg-surface p-5">
                <div className="h-9 w-9 rounded-md bg-surface-2" />
                <div className="mt-4 h-7 w-16 rounded bg-surface-2" />
                <div className="mt-2 h-3 w-32 rounded bg-surface-2" />
              </div>
            ))}
          </div>
        }
      >
        <div className={`grid gap-4 ${columns}`}>{children}</div>
      </BoneYardSkeleton>
    </section>
  );
}

export default DashboardTier;
