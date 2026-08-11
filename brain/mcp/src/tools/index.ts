import { atomsListTool } from './atomsListTool.js';
import { changeTimelineTool } from './changeTimelineTool.js';
import { changeVerifyTool } from './changeVerifyTool.js';
import { contextTool } from './contextTool.js';
import { queryTool } from './queryTool.js';

export const allTools = [
  queryTool,
  contextTool,
  atomsListTool,
  changeTimelineTool,
  changeVerifyTool,
] as const;

export type BrainTool = (typeof allTools)[number];
