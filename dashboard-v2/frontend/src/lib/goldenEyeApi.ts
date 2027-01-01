import type { GoldenEyeDashboard } from '../types/goldenEye';
import { ApiError } from './api';

const baseUrl = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '');
const TOKEN_KEY = 'el-golden-eye-session';
const TIMEOUT_MS = 35_000;

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = window.sessionStorage.getItem(TOKEN_KEY);
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const response = await fetch(`${baseUrl}/api/golden-eye/${path}`, {
      credentials: 'include',
      signal: controller.signal,
      ...init,
      headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(init.headers ?? {}) },
    });
    if (!response.ok) throw new ApiError('Golden Eye is temporarily unavailable.', response.status);
    return await response.json() as T;
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw new ApiError('Golden Eye took too long to answer.');
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}

export const goldenEyeApi = {
  status: () => call<{ authenticated: boolean }>('auth'),
  login: async (password: string) => {
    const result = await call<{ authenticated: boolean; token: string }>('auth', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password }),
    });
    window.sessionStorage.setItem(TOKEN_KEY, result.token);
    return result;
  },
  coverUrl: (id: string, version: string) => `${baseUrl}/api/golden-eye/covers/${id}?v=${version}`,
  dashboard: () => call<GoldenEyeDashboard>('dashboard'),
};
