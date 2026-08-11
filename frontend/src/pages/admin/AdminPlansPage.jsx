import React from "react";
import { useAPI } from "../../hooks/useAPI.js";
import { platformAdminAPI } from "../../services/api.js";
import { Badge } from "../../components/ui/index.js";
import { Skeleton } from "../../components/Skeleton.jsx";
import {
  CreditCard,
  CheckCircle,
  XCircle,
  DollarSign,
  Users,
  GitBranch,
} from "lucide-react";

function PlanCard({ plan }) {
  const tierColors = {
    free: "border-l-text-3",
    starter: "border-l-cyan",
    professional: "border-l-accent-2",
    enterprise: "border-l-amber",
  };

  return (
    <div
      className={`rounded-lg border border-border border-l-4 bg-surface p-5 ${tierColors[plan.plan_type] || "border-l-text-3"}`}
    >
      <div className="flex items-start justify-between">
        <div>
          <h3 className="font-display text-base font-semibold text-text">
            {plan.display_name}
          </h3>
          {plan.description && (
            <p className="mt-1 text-xs text-text-3">{plan.description}</p>
          )}
        </div>
        <div className="flex items-center gap-2">
          {plan.is_active ? (
            <Badge variant="connected">Active</Badge>
          ) : (
            <Badge variant="warning">Inactive</Badge>
          )}
          {plan.is_public && <Badge variant="default">Public</Badge>}
        </div>
      </div>

      <div className="mt-4 grid grid-cols-3 gap-4">
        <div className="flex items-center gap-2">
          <DollarSign size={14} className="text-emerald" />
          <div>
            <div className="text-lg font-bold text-text">
              ${plan.price_monthly_usd}
              <span className="text-xs font-normal text-text-3">/mo</span>
            </div>
            <div className="text-[10px] text-text-3">
              ${plan.price_yearly_usd}/yr
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Users size={14} className="text-cyan" />
          <div>
            <div className="text-sm font-semibold text-text">
              {plan.max_users === null || plan.max_users === -1
                ? "Unlimited"
                : plan.max_users}
            </div>
            <div className="text-[10px] text-text-3">Max users</div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <GitBranch size={14} className="text-violet" />
          <div>
            <div className="text-sm font-semibold text-text">
              {plan.max_repositories === null || plan.max_repositories === -1
                ? "Unlimited"
                : plan.max_repositories}
            </div>
            <div className="text-[10px] text-text-3">Max repos</div>
          </div>
        </div>
      </div>

      {plan.monthly_usage_limit_usd != null && (
        <div className="mt-3 rounded-md bg-surface-2/50 px-3 py-2 text-xs text-text-3">
          Monthly usage limit:{" "}
          <span className="font-semibold text-text">
            ${plan.monthly_usage_limit_usd}
          </span>
        </div>
      )}

      {plan.features && Object.keys(plan.features).length > 0 && (
        <div className="mt-3 space-y-1">
          <span className="text-[10px] font-semibold uppercase tracking-wider text-text-3">
            Features
          </span>
          <div className="flex flex-wrap gap-1">
            {Object.entries(plan.features).map(([key, val]) => (
              <span
                key={key}
                className="inline-flex items-center gap-1 rounded-sm bg-surface-2 px-1.5 py-0.5 text-[10px] text-text-3"
              >
                {val ? (
                  <CheckCircle size={10} className="text-emerald" />
                ) : (
                  <XCircle size={10} className="text-rose" />
                )}
                {key}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

export default function AdminPlansPage() {
  const { data, loading, error } = useAPI(
    () => platformAdminAPI.getSubscriptionPlans(),
    [],
  );

  const plans = data?.plans || [];

  if (loading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-6 w-48 rounded" />
        <div className="space-y-4">
          {[1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-40 rounded-lg" />
          ))}
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-lg border border-rose/30 bg-rose/5 p-6 text-sm text-rose">
        Failed to load plans: {error}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-xl font-bold text-text">
          Subscription Plans
        </h1>
        <p className="mt-1 text-sm text-text-3">
          View and manage platform subscription plans
        </p>
      </div>

      {plans.length === 0 ? (
        <div className="rounded-lg border border-dashed border-border bg-surface px-6 py-12 text-center">
          <CreditCard className="mx-auto h-8 w-8 text-text-3" />
          <p className="mt-3 text-sm text-text-3">
            No subscription plans configured yet.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {plans.map((plan) => (
            <PlanCard key={plan.id} plan={plan} />
          ))}
        </div>
      )}
    </div>
  );
}
