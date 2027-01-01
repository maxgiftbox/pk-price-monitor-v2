import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';

import { goldenEyeApi } from '../lib/goldenEyeApi';
import { ApiError } from '../lib/api';
import type { GoldenEyeBreakdown, GoldenEyeDashboard, GoldenEyeVideo } from '../types/goldenEye';
import './goldenEye.css';

const LOW_USUAL_VIEWS = 1000;
const SORTS = {
  views: 'Most views',
  times_usual: 'Most above usual',
  share_rate: 'Highest share rate',
  published: 'Newest',
} as const;
type Sort = keyof typeof SORTS;

export const formatViews = (value: number) => value >= 1e6 ? `${(value / 1e6).toFixed(2)}M` : value >= 1e4 ? `${Math.round(value / 1e3)}K` : Math.round(value).toLocaleString('en-US');
export const formatTimes = (value: number | null | undefined) => value == null ? '–' : value >= 100 ? 'Over 100×' : `${value.toFixed(1)}×`;
const formatRate = (value: number | null | undefined) => value == null ? '–' : `${(value * 100).toFixed(2)}%`;
const formatDay = (value: string | null | undefined) => {
  const date = new Date(`${value}T00:00:00`);
  return Number.isNaN(date.getTime()) ? value ?? '–' : date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
};
const videoLink = (id: string) => `/golden-eye?video=${id}`;

function GroupSelect({ videos, value, onChange }: { videos: GoldenEyeVideo[]; value: string; onChange: (value: string) => void }) {
  const counts = new Map<string, number>();
  videos.forEach((video) => counts.set(video.group || 'Unsorted', (counts.get(video.group || 'Unsorted') ?? 0) + 1));
  const names = [...counts.keys()].sort((a, b) => Number(a === 'Unsorted') - Number(b === 'Unsorted') || a.localeCompare(b));
  return <select aria-label="Group" value={value} onChange={(event) => onChange(event.target.value)}>
    <option value="">All groups ({videos.length})</option>
    {names.map((name) => <option key={name} value={name}>{name} ({counts.get(name)})</option>)}
  </select>;
}

function Breakdowns({ viral }: { viral: GoldenEyeVideo[] }) {
  const [group, setGroup] = useState('');
  const analysed = viral.filter((video) => video.breakdown);
  const shown = analysed.filter((video) => !group || (video.group || 'Unsorted') === group).sort((a, b) => b.views - a.views);
  return <>
    <p className="ge-lead">{analysed.length} viral TikTok videos from Pakistan, broken down by product, opening, price and comments. The reasons are AI judgments based on video frames, captions and comments. Treat them as ideas to test.</p>
    <div className="ge-filters"><GroupSelect videos={analysed} value={group} onChange={setGroup} /></div>
    <div className="ge-list">{shown.map((video) => <Link className="ge-item" key={video.video_id} to={videoLink(video.video_id)}>
      <div><strong className="ge-views">{formatViews(video.views)}</strong><small>views</small><small>{formatTimes(video.times_usual)} the account's usual</small></div>
      <div><h2>{video.breakdown!.product_short}</h2><small>@{video.account}, {formatDay(video.published)}</small><small>{video.group || 'Unsorted'}. Price: {video.breakdown!.price || 'Not stated'}</small></div>
      <div><p className="ge-label">Why it worked</p><p>{video.breakdown!.why}</p></div>
    </Link>)}</div>
  </>;
}

function Library({ viral }: { viral: GoldenEyeVideo[] }) {
  const [search, setSearch] = useState('');
  const [group, setGroup] = useState('');
  const [sort, setSort] = useState<Sort>('views');
  const [hideBoosts, setHideBoosts] = useState(false);
  const shown = useMemo(() => {
    const words = search.trim().toLowerCase();
    return viral
      .filter((video) => (!group || (video.group || 'Unsorted') === group) && (!hideBoosts || !video.possible_paid_boost)
        && (!words || `${video.title ?? ''} ${video.account} ${video.breakdown?.product_short ?? ''}`.toLowerCase().includes(words)))
      .sort((a, b) => sort === 'published' ? String(b.published ?? '').localeCompare(String(a.published ?? '')) : (b[sort] ?? -1) - (a[sort] ?? -1));
  }, [viral, search, group, sort, hideBoosts]);
  const collected = viral.map((video) => video.data_date ?? '').sort().pop();
  return <>
    <p className="ge-lead">A video counts as viral when it gets at least 3 times its account's usual views. For accounts that usually get under 1,000 views, it must also be in their top 10%.{collected ? ` Data collected ${formatDay(collected)}.` : ''}</p>
    <div className="ge-filters">
      <input type="search" aria-label="Search title or account" placeholder="Search title or account" value={search} onChange={(event) => setSearch(event.target.value)} />
      <GroupSelect videos={viral} value={group} onChange={setGroup} />
      <select aria-label="Sort by" value={sort} onChange={(event) => setSort(event.target.value as Sort)}>{Object.entries(SORTS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select>
      <label><input type="checkbox" checked={hideBoosts} onChange={(event) => setHideBoosts(event.target.checked)} /> Hide possible paid boosts</label>
    </div>
    <p className="ge-note" role="status">{shown.length} of {viral.length} videos</p>
    <div className="ge-scroll"><table><thead><tr><th>Video</th><th>Group</th><th className="ge-num">Views</th><th className="ge-num">Compared with usual</th><th className="ge-num">Share rate</th><th className="ge-num">Published</th><th>Breakdown</th></tr></thead>
      <tbody>{shown.map((video) => <tr key={video.video_id}>
        <td className="ge-title"><a href={video.url} target="_blank" rel="noopener noreferrer">{video.title || 'No caption'}</a><small>@{video.account} {video.possible_paid_boost && <span className="ge-tag amber" title="Very high views with few likes and comments. A hint only, not proof.">Possible paid boost</span>}</small></td>
        <td>{video.group || 'Unsorted'}</td><td className="ge-num">{formatViews(video.views)}</td>
        <td className="ge-num">{formatTimes(video.times_usual)}{video.account_usual_views != null && video.account_usual_views < LOW_USUAL_VIEWS && <small>Low usual views</small>}</td>
        <td className="ge-num">{formatRate(video.share_rate)}</td><td className="ge-num">{formatDay(video.published)}</td>
        <td>{video.breakdown ? <Link to={videoLink(video.video_id)}>See why</Link> : <small>Not yet</small>}</td>
      </tr>)}{!shown.length && <tr><td colSpan={7}>No videos match. Clear the search or choose another group.</td></tr>}</tbody></table></div>
    <p className="ge-note">“Low usual views” means the account normally gets under 1,000 views, so its multiple looks larger than it is. Groups are first-pass AI labels.</p>
  </>;
}

function Surprise({ breakdown }: { breakdown: GoldenEyeBreakdown }) {
  return <><span className={`ge-tag ${breakdown.surprise_level === 'Strong' ? 'green' : ''}`}>{breakdown.surprise_level || 'Not scored'}</span> {breakdown.surprise}</>;
}

function Player({ video }: { video: GoldenEyeVideo }) {
  const [playing, setPlaying] = useState(false);
  return <div className="ge-side">
    {playing
      ? <iframe className="ge-player" title="TikTok video" allow="autoplay; encrypted-media; fullscreen" src={`https://www.tiktok.com/player/v1/${video.video_id}?autoplay=1&rel=0`} />
      : <button type="button" className="ge-player" onClick={() => setPlaying(true)}>Play video</button>}
    <p className="ge-note">If it does not play, <a href={video.url} target="_blank" rel="noopener noreferrer">open it on TikTok</a>.</p>
  </div>;
}

function Detail({ data, id }: { data: GoldenEyeDashboard; id: string }) {
  const video = data.videos.find((item) => item.video_id === id);
  const info = video?.breakdown;
  if (!video || !info) return <p>This breakdown was not found. <Link to="/golden-eye">See all breakdowns</Link></p>;
  const isViral = video.type === 'viral';
  const other = data.videos.find((item) => isViral ? item.video_id === video.compare_with : item.compare_with === id);
  const facts: [string, ReactNode][] = [
    ['Product', info.product], ['Price', info.price], ['Title style', info.title_style], ['Opening', info.hook], ['Reveal', info.reveal],
    ['Surprise', <Surprise key="surprise" breakdown={info} />], ['Main benefit', info.benefit], ['Audience', info.audience], ['How to buy', info.how_to_buy],
    ['Comments', info.comments_say], ['Doubts in comments', info.comment_doubts], ['Daraz category', info.daraz_category || 'To be added'],
  ];
  const steps = (info.storyboard ?? '').split('|').map((step) => step.trim()).filter(Boolean).map((step) => {
    const at = step.indexOf(':');
    return at > 0 ? [step.slice(0, at), step.slice(at + 1).trim()] : ['', step];
  });
  const rows: [string, (item: GoldenEyeVideo) => ReactNode][] = [
    ['Views', (item) => formatViews(item.views)], ['Share rate', (item) => formatRate(item.share_rate)], ['Price', (item) => item.breakdown?.price],
    ['Opening', (item) => item.breakdown?.hook], ['Reveal', (item) => item.breakdown?.reveal], ['Surprise', (item) => item.breakdown && <Surprise breakdown={item.breakdown} />],
  ];
  return <>
    <p><Link to="/golden-eye">All breakdowns</Link></p>
    <h2 className="ge-heading">{info.product_short}</h2>
    <p className="ge-lead">@{video.account}, {formatDay(video.published)}. {video.title}</p>
    {!isViral && <p className="ge-warn">This is an ordinary video, used for comparison.</p>}
    <div className="ge-detail"><Player key={id} video={video} /><div>
      <p className="ge-label">{isViral ? 'Why it worked' : 'Why it stayed ordinary'} (AI judgment, confidence: {(info.confidence || 'not rated').toLowerCase()})</p>
      <p className="ge-why">{info.why}</p>
      <div className="ge-metrics">
        <div><strong>{formatViews(video.views)}</strong><small>views</small></div>
        <div><strong>{formatTimes(video.times_usual)}</strong><small>the account's usual views</small></div>
        <div><strong>{formatRate(video.share_rate)}</strong><small>share rate{video.account_usual_share_rate != null && `, usually ${formatRate(video.account_usual_share_rate)}`}</small></div>
        <div><strong>{video.duration_s == null ? '–' : `${video.duration_s}s`}</strong><small>length</small></div>
      </div>
      {info.to_verify && <p className="ge-warn"><strong>Check before using:</strong> {info.to_verify}</p>}
      {steps.length > 0 && <><h3>Second by second</h3><ol className="ge-steps">{steps.map(([time, text]) => <li key={time + text}><b>{time}</b><span>{text}</span></li>)}</ol></>}
      {info.reuse && <><h3>Structure to reuse</h3><p>{info.reuse}</p></>}
      <h3>Details</h3><dl>{facts.filter(([, value]) => value).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      {other?.breakdown && <><h3>Compared with another video from this account</h3><div className="ge-scroll"><table className="ge-compare">
        <thead><tr><th><span className="ge-hidden">Field</span></th><th>This video</th><th><Link to={videoLink(other.video_id)}>{other.breakdown.product_short}</Link></th></tr></thead>
        <tbody>{rows.map(([label, show]) => <tr key={label}><th>{label}</th><td>{show(video)}</td><td>{show(other)}</td></tr>)}</tbody></table></div>
        <p className="ge-note">The products and posting dates differ, so the content may not explain the whole gap.</p></>}
      {info.compare_note && <><h3>Compared with other videos from this account</h3><p>{info.compare_note}</p></>}
    </div></div>
  </>;
}

function Learned({ data }: { data: GoldenEyeDashboard }) {
  return <>
    <p className="ge-lead">Early patterns from a small sample. Each one shows its evidence and its limits.</p>
    {data.insights.map((item) => <section className="ge-finding" key={item.finding}>
      <div><h2>{item.finding}</h2>{item.status && <span className={`ge-tag ${/theory/i.test(item.status) ? 'amber' : 'green'}`}>{item.status}</span>}</div>
      <div><p className="ge-label">Evidence</p><p>{item.evidence}</p>
        {item.use_it && <><p className="ge-label">How to use it</p><p>{item.use_it}</p></>}
        {item.caution && <><p className="ge-label">Limits</p><p>{item.caution}</p></>}</div>
    </section>)}
  </>;
}

export function GoldenEyePage() {
  const [params] = useSearchParams();
  const { data, error, isPending, refetch } = useQuery({ queryKey: ['golden-eye'], queryFn: goldenEyeApi.dashboard });
  const videoId = params.get('video');
  const tab = videoId ? 'breakdowns' : params.get('tab') ?? 'breakdowns';
  // The views share one route, so the browser would otherwise keep the list's scroll position.
  useEffect(() => { if (videoId) window.scrollTo(0, 0); }, [videoId]);
  const viral = useMemo(() => data?.videos.filter((video) => video.type === 'viral') ?? [], [data]);
  const tabLink = (key: string, label: string) => <Link to={key === 'breakdowns' ? '/golden-eye' : `/golden-eye?tab=${key}`} aria-current={tab === key ? 'page' : undefined}>{label}</Link>;

  let body: ReactNode;
  if (isPending) body = <p role="status">Loading videos…</p>;
  else if (!data) {
    const signedOut = error instanceof ApiError && error.status === 401;
    body = <div role="alert"><p>{signedOut ? 'Your session has ended. Reload the page to sign in again.' : 'Golden Eye could not read its Google Sheet. Try again in a minute.'}</p>
      <button type="button" className="ge-button" onClick={() => signedOut ? window.location.reload() : void refetch()}>{signedOut ? 'Reload' : 'Try again'}</button></div>;
  } else if (videoId) body = <Detail data={data} id={videoId} />;
  else if (tab === 'library') body = <Library viral={viral} />;
  else if (tab === 'learned') body = <Learned data={data} />;
  else body = <Breakdowns viral={viral} />;

  return <div className="ge-page">
    <header><div><h1>Golden Eye</h1><p>Viral videos and why they work</p></div><span className="ge-tag amber">Confidential test</span></header>
    <nav className="ge-tabs" aria-label="Golden Eye sections">{tabLink('breakdowns', 'Breakdowns')}{tabLink('library', 'All viral videos')}{tabLink('learned', 'What we learned')}</nav>
    {body}
  </div>;
}
