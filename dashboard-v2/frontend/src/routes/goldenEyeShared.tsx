import { useState } from 'react';

import { goldenEyeApi } from '../lib/goldenEyeApi';
import type { GoldenEyeVideo } from '../types/goldenEye';

export const GROUPS = [
  { key: 'Electronic', label: 'Electronics' },
  { key: 'Fashion', label: 'Fashion' },
  { key: 'Lifestyle', label: 'Lifestyle' },
  { key: 'GM', label: 'General merchandise' },
  { key: 'Unsorted', label: 'Mixed and unsorted' },
];
export const groupOf = (video: GoldenEyeVideo) => GROUPS.some((group) => group.key === video.group) ? video.group! : 'Unsorted';
export const groupLabel = (key: string) => GROUPS.find((group) => group.key === key)?.label ?? key;

export const METRICS = {
  views: { label: 'Views', show: (video: GoldenEyeVideo) => formatViews(video.views) },
  times_usual: { label: 'Above usual', show: (video: GoldenEyeVideo) => formatTimes(video.times_usual) },
  share_rate: { label: 'Share rate', show: (video: GoldenEyeVideo) => formatRate(video.share_rate) },
} as const;
export type Metric = keyof typeof METRICS;
export const byMetric = (metric: Metric) => (a: GoldenEyeVideo, b: GoldenEyeVideo) => (b[metric] ?? -1) - (a[metric] ?? -1) || b.views - a.views;

export const formatViews = (value: number) => value >= 1e6 ? `${(value / 1e6).toFixed(2)}M` : value >= 1e4 ? `${Math.round(value / 1e3)}K` : Math.round(value).toLocaleString('en-US');
export const formatTimes = (value: number | null | undefined) => value == null ? '–' : value >= 100 ? 'Over 100×' : `${value.toFixed(1)}×`;
export const formatRate = (value: number | null | undefined) => value == null ? '–' : `${(value * 100).toFixed(2)}%`;
export const formatDay = (value: string | null | undefined) => {
  const date = new Date(`${value}T00:00:00`);
  return Number.isNaN(date.getTime()) ? value ?? '–' : date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
};

export const nameOf = (video: GoldenEyeVideo) => video.card?.name || video.breakdown?.product_short || video.title || 'Untitled video';
export const introOf = (video: GoldenEyeVideo) => video.card?.intro || video.breakdown?.why || video.title || '';
/** The product a video promotes. Hauls and sale campaigns have none. */
export const productOf = (video: GoldenEyeVideo) => video.card ? (video.card.is_product ? video.card.name : null) : video.breakdown?.product_short ?? null;

export function Cover({ video }: { video: GoldenEyeVideo }) {
  const [failed, setFailed] = useState(false);
  const version = video.card?.cover_version;
  if (!version || failed) return <span className={`ge-cover ge-blank ${groupOf(video)}`} aria-hidden="true">{nameOf(video).slice(0, 1).toUpperCase()}</span>;
  return <img className="ge-cover" src={goldenEyeApi.coverUrl(video.video_id, version)} alt="" loading="lazy" draggable={false} onError={() => setFailed(true)} />;
}
