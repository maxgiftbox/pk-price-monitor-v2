import type {
  FilterResponse,
  GapResponse,
  PricingDashboardResponse,
  TrendResponse,
} from "../types/pricing";
import type { ConsumerVoiceDashboard, ConsumerVoiceDownload, ConsumerVoiceFilters } from "../types/consumerVoice";
import type { ProductComparisonResponse, ProductFiltersResponse } from "../types/product";
import type { SocialDashboard, SocialFilters, SocialGtm, SocialGtmDetail, SocialGtmDetails, SocialRatings } from "../types/socialIntelligence";
import type { AvailabilityDashboard } from "../types/availability";
import type { WeeklyBrief } from "../types/weeklyBrief";
import type { ProductMapResponse } from "../types/productMap";

// Production:
// VITE_API_BASE_URL=https://your-api-service.onrender.com
//
// Local:
// empty string -> use Vite proxy /api
const apiBaseUrl = (
  import.meta.env.VITE_API_BASE_URL ?? ""
).replace(/\/$/, "");

export function resolveApiAssetUrl(url: string): string {
  if (!url || !url.startsWith("/api/")) return url;
  return `${apiBaseUrl}${url}`;
}

const REQUEST_TIMEOUT_MS = 35_000;
const PRICING_TOKEN_KEY = "el-pricing-session";

function pricingAuthHeaders(): HeadersInit {
  const token = window.sessionStorage.getItem(PRICING_TOKEN_KEY);
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export class ApiError extends Error {
  status?: number;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function isRetryableApiError(error: unknown): boolean {
  return (
    error instanceof TypeError ||
    (error instanceof ApiError && (error.status === 503 || error.status === undefined))
  );
}

// After a restart the API answers 503 until its first Google Sheets load is
// done, which can take well over ten seconds. Retrying with growing pauses
// (about 30 seconds in all) rides that out instead of showing an error.
export const RETRY_DELAYS_MS = [2_000, 5_000, 10_000, 15_000];

export function shouldRetryQuery(failureCount: number, error: unknown): boolean {
  return failureCount < RETRY_DELAYS_MS.length && isRetryableApiError(error);
}

export function retryDelayMs(failureCount: number): number {
  return RETRY_DELAYS_MS[Math.min(failureCount, RETRY_DELAYS_MS.length - 1)];
}


async function request<T>(
  path: string,
  params: URLSearchParams
): Promise<T> {
  const controller = new AbortController();
  // The timeout covers the body too: on the free Render instance a large body
  // can stall halfway, and without this the page would wait forever.
  const timeout = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);

  try {
    const response = await fetch(
      `${apiBaseUrl}${path}?${params.toString()}`,
      { signal: controller.signal, credentials: "include", headers: pricingAuthHeaders() }
    );
    if (!response.ok) {
      throw new ApiError("Data is temporarily unavailable.", response.status);
    }
    const text = await response.text();
    try {
      return JSON.parse(text) as T;
    } catch {
      // A connection that closed early leaves cut-off JSON; ask again.
      throw new ApiError("Data arrived incomplete.");
    }
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new ApiError("Data request timed out.");
    }
    throw error;
  } finally {
    window.clearTimeout(timeout);
  }
}

export const pricingAuthApi = {
  status: async (): Promise<{ authenticated: boolean }> => {
    const response = await fetch(`${apiBaseUrl}/api/pricing/auth`, {
      credentials: "include",
      headers: pricingAuthHeaders(),
    });
    if (!response.ok) throw new ApiError("Could not check access.", response.status);
    return response.json();
  },
  login: async (password: string): Promise<{ authenticated: boolean; token: string }> => {
    const response = await fetch(`${apiBaseUrl}/api/pricing/auth`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password }),
    });
    if (!response.ok) throw new ApiError("Incorrect password.", response.status);
    const result = await response.json() as { authenticated: boolean; token: string };
    window.sessionStorage.setItem(PRICING_TOKEN_KEY, result.token);
    return result;
  },
};


export const api = {

  dashboard: () =>
    request<PricingDashboardResponse>(
      "/api/pricing/dashboard",
      new URLSearchParams()
    ),

  filters: (
    params: URLSearchParams
  ) =>
    request<FilterResponse>(
      "/api/pricing/filters",
      params
    ),


  gap: (
    params: URLSearchParams
  ) =>
    request<GapResponse>(
      "/api/pricing/gap",
      params
    ),


  trend: (
    params: URLSearchParams
  ) =>
    request<TrendResponse>(
      "/api/pricing/trend",
      params
    ),

};

export const consumerVoiceApi = {
  filters: () => request<ConsumerVoiceFilters>("/api/consumer-voice/filters", new URLSearchParams()),
  dashboard: (params: URLSearchParams) =>
    request<ConsumerVoiceDashboard>("/api/consumer-voice/dashboard", params),
  /** The matching reviews as an Excel file; the server checks the password. */
  download: async (body: ConsumerVoiceDownload): Promise<Blob> => {
    const response = await fetch(`${apiBaseUrl}/api/consumer-voice/download`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (response.status === 401) throw new ApiError("Incorrect password.", 401);
    if (response.status === 429) throw new ApiError("Too many wrong passwords. Try again in 15 minutes.", 429);
    if (response.status === 501) throw new ApiError("Download is not set up on the server yet.", 501);
    if (!response.ok) throw new ApiError("Download failed. Please try again shortly.", response.status);
    return response.blob();
  },
};

export const weeklyBriefApi = {
  get: (params: URLSearchParams) => request<WeeklyBrief>("/api/weekly-brief", params),
};

export const productMapApi = {
  get: () => request<ProductMapResponse>("/api/product-map", new URLSearchParams()),
};

export const productApi = {
  filters: (params = new URLSearchParams()) =>
    request<ProductFiltersResponse>("/api/products/filters", params),
  compare: (skuIds: string[]) => {
    const params = new URLSearchParams();
    skuIds.forEach((skuId) => params.append("skuId", skuId));
    return request<ProductComparisonResponse>("/api/products/compare", params);
  },
};

export const socialIntelligenceApi = {
  filters: () => request<SocialFilters>("/api/social-intelligence/filters", new URLSearchParams()),
  dashboard: (params: URLSearchParams) => request<SocialDashboard>("/api/social-intelligence/dashboard", params),
  ratings: (params: URLSearchParams) => request<SocialRatings>("/api/social-intelligence/ratings", params),
  gtm: () => request<SocialGtm>("/api/social-intelligence/gtm", new URLSearchParams()),
  gtmDetails: () => request<SocialGtmDetails>("/api/social-intelligence/gtm/details", new URLSearchParams()),
  /** One post's full text, instead of every post's. */
  gtmDetail: (id: string) => request<SocialGtmDetail>("/api/social-intelligence/gtm/detail", new URLSearchParams({ id })),
};

export const availabilityApi = {
  dashboard: (params: URLSearchParams) =>
    request<AvailabilityDashboard>("/api/availability/dashboard", params),
};
