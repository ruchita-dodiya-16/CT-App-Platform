import 'dotenv/config';

export interface BrainMcpEnv {
  brainApiUrl: string;
  brainAssemblerUrl: string;
  defaultJwt: string;
  requestTimeoutMs: number;
  serverName: string;
  serverVersion: string;
}

function required(name: string, fallback?: string): string {
  const v = process.env[name] ?? fallback;
  if (v === undefined || v === '') {
    throw new Error(`missing env var ${name}`);
  }
  return v;
}

export function loadEnv(): BrainMcpEnv {
  return {
    brainApiUrl: required('BRAIN_API_URL', 'http://brain-api:8080'),
    brainAssemblerUrl: required('BRAIN_ASSEMBLER_URL', 'http://brain-assembler:8081'),
    defaultJwt: process.env.BRAIN_DEFAULT_JWT ?? '',
    requestTimeoutMs: Number(process.env.BRAIN_TIMEOUT_MS ?? '5000'),
    serverName: 'brain-mcp',
    serverVersion: '0.1.0',
  };
}
