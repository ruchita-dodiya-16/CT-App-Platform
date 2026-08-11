/**
 * Widget registry — maps widget type strings to React components.
 * Add new widgets here to make them available in the catalog.
 */

import AIAdoptionScorecardWidget from './AIAdoptionScorecardWidget';
import AcceptanceRateWidget from './AcceptanceRateWidget';
import CodeTurnoverWidget from './CodeTurnoverWidget';
import CostPerFeatureWidget from './CostPerFeatureWidget';
import DefectRateWidget from './DefectRateWidget';
import DeveloperSpotlightWidget from './DeveloperSpotlightWidget';
import FeatureVelocityWidget from './FeatureVelocityWidget';
import ImpactInsightsWidget from './ImpactInsightsWidget';
import LeadTimeWidget from './LeadTimeWidget';
import PostPRSummaryWidget from './PostPRSummaryWidget';
import PRLifecycleCompareWidget from './PRLifecycleCompareWidget';
import PRLineageChainWidget from './PRLineageChainWidget';
import PrePRSummaryWidget from './PrePRSummaryWidget';
import ReviewTimeWidget from './ReviewTimeWidget';
import SessionActivityWidget from './SessionActivityWidget';
import SpendBreakdownWidget from './SpendBreakdownWidget';
import SpendTrendWidget from './SpendTrendWidget';
import TaskUsageWidget from './TaskUsageWidget';
import TeamSummaryWidget from './TeamSummaryWidget';
import WastePatternCardWidget from './WastePatternCardWidget';
import WasteReportWidget from './WasteReportWidget';
import WorkflowFunnelWidget from './WorkflowFunnelWidget';

export const WIDGET_REGISTRY = {
  ai_adoption_scorecard: AIAdoptionScorecardWidget,
  acceptance_rate: AcceptanceRateWidget,
  code_turnover: CodeTurnoverWidget,
  cost_per_feature: CostPerFeatureWidget,
  defect_rate: DefectRateWidget,
  developer_spotlight: DeveloperSpotlightWidget,
  feature_velocity: FeatureVelocityWidget,
  impact_insights: ImpactInsightsWidget,
  lead_time: LeadTimeWidget,
  post_pr_summary: PostPRSummaryWidget,
  pr_lifecycle_compare: PRLifecycleCompareWidget,
  pr_lineage_chain: PRLineageChainWidget,
  pre_pr_summary: PrePRSummaryWidget,
  review_time: ReviewTimeWidget,
  session_activity: SessionActivityWidget,
  spend_breakdown: SpendBreakdownWidget,
  spend_trend: SpendTrendWidget,
  task_usage: TaskUsageWidget,
  team_summary: TeamSummaryWidget,
  waste_pattern_card: WastePatternCardWidget,
  waste_report: WasteReportWidget,
  workflow_funnel: WorkflowFunnelWidget,
};

export function getWidget(type) {
  return WIDGET_REGISTRY[type] || null;
}
