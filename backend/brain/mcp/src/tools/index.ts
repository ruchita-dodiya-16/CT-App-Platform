import { askTool } from './askTool.js';
import { atomsListTool } from './atomsListTool.js';
import { changeTimelineTool } from './changeTimelineTool.js';
import { changeVerifyTool } from './changeVerifyTool.js';
import { contextTool } from './contextTool.js';
import { queryTool } from './queryTool.js';
import {
  changeReadinessExplainTool,
  changeReadinessHistoryTool,
  changeReadinessPreviewTool,
  changeReadinessTool,
} from './readinessTool.js';

export const allTools = [
  queryTool,
  contextTool,
  askTool,
  atomsListTool,
  changeTimelineTool,
  changeVerifyTool,
  changeReadinessTool,
  changeReadinessExplainTool,
  changeReadinessHistoryTool,
  changeReadinessPreviewTool,
] as const;

export type BrainTool = (typeof allTools)[number];
