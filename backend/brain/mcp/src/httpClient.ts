import { request, type Dispatcher } from 'undici';
import { loadEnv } from './env.js';

const env = loadEnv();

type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export interface CallerContext {
  jwt?: string;
  orgId?: number;
  requestId?: string;
}

export class BrainHttpError extends Error {
  constructor(
    public status: number,
    public body: unknown,
    message: string,
  ) {
    super(message);
    this.name = 'BrainHttpError';
  }
}

async function fetchJson<T>(
  baseUrl: string,
  path: string,
  init: { method?: HttpMethod; body?: unknown; ctx?: CallerContext } = {},
): Promise<T> {
  const headers: Record<string, string> = {
    accept: 'application/json',
    'content-type': 'application/json',
  };
  const jwt = init.ctx?.jwt ?? env.defaultJwt;
  if (jwt) headers.authorization = `Bearer ${jwt}`;
  if (init.ctx?.requestId) headers['x-request-id'] = init.ctx.requestId;

  const method: HttpMethod = init.method ?? 'GET';
  const url = `${baseUrl}${path}`;
  const res: Dispatcher.ResponseData = await request(url, {
    method,
    headers,
    body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
    bodyTimeout: env.requestTimeoutMs,
    headersTimeout: env.requestTimeoutMs,
  });
  const text = await res.body.text();
  let parsed: unknown;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = text;
  }
  if (res.statusCode >= 400) {
    throw new BrainHttpError(
      res.statusCode,
      parsed,
      `${method} ${path} → ${res.statusCode}`,
    );
  }
  return parsed as T;
}

export const brainApi = {
  get: <T>(path: string, ctx?: CallerContext) =>
    fetchJson<T>(env.brainApiUrl, path, { method: 'GET', ctx }),
  post: <T>(path: string, body: unknown, ctx?: CallerContext) =>
    fetchJson<T>(env.brainApiUrl, path, { method: 'POST', body, ctx }),
};

export const assemblerApi = {
  post: <T>(path: string, body: unknown, ctx?: CallerContext) =>
    fetchJson<T>(env.brainAssemblerUrl, path, { method: 'POST', body, ctx }),
};

export const platformApi = {
  post: <T>(path: string, body: unknown, ctx?: CallerContext) =>
    fetchJson<T>(env.platformApiUrl, path, { method: 'POST', body, ctx }),
};
