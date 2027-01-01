import { useMemo, useRef, useState, type MouseEvent, type PointerEvent, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';

import { goldenEyeApi } from '../lib/goldenEyeApi';
import { ApiError } from '../lib/api';
import type { GoldenEyeDashboard, GoldenEyeVideo } from '../types/goldenEye';
import { GoldenEyeModal } from './GoldenEyeModal';
import { Cover, GROUPS, METRICS, byMetric, formatDay, formatTimes, formatViews, groupLabel, groupOf, introOf, nameOf, productOf, type Metric } from './goldenEyeShared';
import './goldenEye.css';

const RANKING_SIZE = 10;
const DRAG_START_PX = 6;

function VideoCard({ video, onOpen }: { video: GoldenEyeVideo; onOpen: (id: string) => void }) {
  return <button type="button" className="ge-card" onClick={() => onOpen(video.video_id)}>
    <span className="ge-card-picture"><Cover video={video} /><span className="ge-card-views">{formatViews(video.views)} views</span>{video.breakdown && <span className="ge-card-flag">Breakdown</span>}</span>
    <span className="ge-card-text"><strong>{nameOf(video)}</strong><span>{introOf(video)}</span><small>{formatTimes(video.times_usual)} the account's usual{video.possible_paid_boost && '. Possible paid boost'}</small></span>
  </button>;
}

/** A row that scrolls by mouse drag, wheel, touch, keyboard or the arrow buttons. */
function DragRow({ label, children }: { label: string; children: ReactNode }) {
  const row = useRef<HTMLDivElement>(null);
  const drag = useRef({ down: false, moved: false, x: 0, left: 0 });
  const [dragging, setDragging] = useState(false);
  const start = (event: PointerEvent) => {
    drag.current = { down: event.pointerType === 'mouse' && event.button === 0, moved: false, x: event.clientX, left: row.current!.scrollLeft };
  };
  const move = (event: PointerEvent) => {
    const state = drag.current;
    if (!state.down) return;
    if (!(event.buttons & 1)) { end(); return; }
    const distance = event.clientX - state.x;
    if (!state.moved && Math.abs(distance) < DRAG_START_PX) return;
    if (!state.moved) { state.moved = true; setDragging(true); }
    row.current!.scrollLeft = state.left - distance;
  };
  const end = () => { drag.current.down = false; setDragging(false); };
  const swallowClick = (event: MouseEvent) => {
    if (!drag.current.moved) return;
    drag.current.moved = false;
    event.preventDefault();
    event.stopPropagation();
  };
  const step = (direction: number) => row.current!.scrollBy({ left: direction * row.current!.clientWidth * 0.8, behavior: 'smooth' });
  return <div className="ge-row-wrap">
    <div ref={row} className={`ge-row ${dragging ? 'dragging' : ''}`} role="group" aria-label={label}
      onPointerDown={start} onPointerMove={move} onPointerUp={end} onPointerCancel={end} onPointerLeave={end} onClickCapture={swallowClick}>{children}</div>
    <button type="button" className="ge-arrow left" aria-label={`Scroll ${label} back`} onClick={() => step(-1)}>‹</button>
    <button type="button" className="ge-arrow right" aria-label={`Scroll ${label} forward`} onClick={() => step(1)}>›</button>
  </div>;
}

function Ranking({ videos, metric, onOpen }: { videos: GoldenEyeVideo[]; metric: Metric; onOpen: (id: string) => void }) {
  const [all, setAll] = useState(false);
  const products = useMemo(() => {
    const seen = new Map<string, { best: GoldenEyeVideo; count: number }>();
    [...videos].sort(byMetric(metric)).forEach((video) => {
      const product = productOf(video);
      if (!product) return;
      const entry = seen.get(product.toLowerCase());
      if (entry) entry.count += 1; else seen.set(product.toLowerCase(), { best: video, count: 1 });
    });
    return [...seen.values()];
  }, [videos, metric]);
  const shown = all ? products : products.slice(0, RANKING_SIZE);
  return <aside className="ge-ranking" aria-label="Product ranking">
    <h2>Product ranking</h2>
    <p>Products in viral videos, by {METRICS[metric].label.toLowerCase()} of their best video.</p>
    <ol>{shown.map(({ best, count }, index) => <li key={best.video_id}><button type="button" onClick={() => onOpen(best.video_id)}>
      <b>{index + 1}</b><Cover video={best} /><span><strong>{productOf(best)}</strong><small>{groupLabel(groupOf(best))}{count > 1 && `, ${count} videos`}</small></span><em>{METRICS[metric].show(best)}</em>
    </button></li>)}</ol>
    {!products.length && <p>No single-product videos here.</p>}
    {products.length > RANKING_SIZE && <button type="button" className="ge-more" onClick={() => setAll(!all)}>{all ? 'Show top 10' : `Show all ${products.length}`}</button>}
  </aside>;
}

function Learned({ data }: { data: GoldenEyeDashboard }) {
  return <section><h2>What we learned</h2><p className="ge-lead">Early patterns from a small sample. Each one shows its evidence and its limits.</p>
    <div className="ge-findings">{data.insights.map((item) => <article key={item.finding}>
      {item.status && <span className={`ge-tag ${/theory/i.test(item.status) ? 'warn' : 'good'}`}>{item.status}</span>}
      <h3>{item.finding}</h3>
      <p>{item.evidence}</p>
      {item.use_it && <><h4>How to use it</h4><p>{item.use_it}</p></>}
      {item.caution && <><h4>Limits</h4><p>{item.caution}</p></>}
    </article>)}</div></section>;
}

function Dashboard({ data }: { data: GoldenEyeDashboard }) {
  const [params, setParams] = useSearchParams();
  const [metric, setMetric] = useState<Metric>('views');
  const [search, setSearch] = useState('');
  const [hideBoosts, setHideBoosts] = useState(false);
  const group = params.get('group');
  const learned = params.get('view') === 'learned';
  const openVideo = data.videos.find((video) => video.video_id === params.get('video'));

  const viral = useMemo(() => data.videos.filter((video) => video.type === 'viral'), [data]);
  const filtered = useMemo(() => {
    const words = search.trim().toLowerCase();
    return viral.filter((video) => (!hideBoosts || !video.possible_paid_boost)
      && (!words || `${nameOf(video)} ${introOf(video)} ${video.title ?? ''} ${video.account}`.toLowerCase().includes(words))).sort(byMetric(metric));
  }, [viral, search, hideBoosts, metric]);
  const inGroup = group ? filtered.filter((video) => groupOf(video) === group) : filtered;
  const featured = useMemo(() => viral.filter((video) => video.breakdown).sort(byMetric('views'))[0], [viral]);
  const collected = viral.map((video) => video.data_date ?? '').sort().pop();

  // The video sits in the address, so a link opens the same pop-up and Back closes it.
  const open = (id: string) => setParams((now) => { const next = new URLSearchParams(now); next.set('video', id); return next; }, { replace: Boolean(openVideo) });
  const close = () => setParams((now) => { const next = new URLSearchParams(now); next.delete('video'); return next; }, { replace: true });
  const menu = (key: string, to: string, label: string, count?: number) => {
    const active = key === (learned ? 'learned' : group ?? 'home');
    return <Link key={key} to={to} aria-current={active ? 'page' : undefined}><i className={key} aria-hidden="true" />{label}{count != null && <small>{count}</small>}</Link>;
  };

  return <>
    <nav className="ge-menu" aria-label="Golden Eye">
      <div className="ge-title"><h1>Golden Eye</h1><p>Viral videos and why they work</p></div>
      {menu('home', '/golden-eye', 'All categories', viral.length)}
      {GROUPS.map(({ key, label }) => menu(key, `/golden-eye?group=${key}`, label, viral.filter((video) => groupOf(video) === key).length))}
      {menu('learned', '/golden-eye?view=learned', 'What we learned')}
      <p className="ge-confidential">Confidential test{collected && <>. Data from {formatDay(collected)}</>}</p>
    </nav>
    <div className="ge-center">
      {learned ? <Learned data={data} /> : <>
        <div className="ge-tools">
          <input type="search" aria-label="Search videos" placeholder="Search product, caption or account" value={search} onChange={(event) => setSearch(event.target.value)} />
          <div className="ge-switch" role="group" aria-label="Rank by">{(Object.keys(METRICS) as Metric[]).map((key) => <button key={key} type="button" aria-pressed={metric === key} onClick={() => setMetric(key)}>{METRICS[key].label}</button>)}</div>
          <label><input type="checkbox" checked={hideBoosts} onChange={(event) => setHideBoosts(event.target.checked)} /> Hide possible paid boosts</label>
        </div>
        {!group && !search && featured && <button type="button" className="ge-hero" onClick={() => open(featured.video_id)}>
          <span className="ge-hero-back" aria-hidden="true"><Cover video={featured} /></span>
          <span className="ge-hero-text"><small>Most viewed breakdown</small><strong>{nameOf(featured)}</strong><span>{featured.breakdown!.why}</span><b>See why it worked</b></span>
          <Cover video={featured} />
        </button>}
        {group
          ? <section><h2>{groupLabel(group)} <small>{inGroup.length}</small></h2><div className="ge-grid">{inGroup.map((video) => <VideoCard key={video.video_id} video={video} onOpen={open} />)}</div></section>
          : GROUPS.map(({ key, label }) => {
            const videos = filtered.filter((video) => groupOf(video) === key);
            return videos.length > 0 && <section key={key}><h2>{label} <small>{videos.length}</small><Link to={`/golden-eye?group=${key}`}>See all</Link></h2>
              <DragRow label={label}>{videos.map((video) => <VideoCard key={video.video_id} video={video} onOpen={open} />)}</DragRow></section>;
          })}
        {!inGroup.length && <p className="ge-lead" role="status">No videos match. Clear the search or choose another category.</p>}
        <p className="ge-rule">A video counts as viral when it gets at least 3 times its account's usual views. For accounts that usually get under 1,000 views, it must also be in their top 10%. Categories are first-pass AI labels.</p>
      </>}
    </div>
    {!learned && <Ranking videos={inGroup} metric={metric} onOpen={open} />}
    {openVideo && <GoldenEyeModal video={openVideo} videos={data.videos} onOpen={open} onClose={close} />}
  </>;
}

export function GoldenEyePage() {
  const { data, error, isPending, refetch } = useQuery({ queryKey: ['golden-eye'], queryFn: goldenEyeApi.dashboard });
  const signedOut = error instanceof ApiError && error.status === 401;
  return <div className="ge-page">
    {data ? <Dashboard data={data} />
      : isPending ? <p className="ge-state" role="status">Loading videos…</p>
        : <div className="ge-state" role="alert"><p>{signedOut ? 'Your session has ended. Reload the page to sign in again.' : 'Golden Eye could not read its Google Sheet. Try again in a minute.'}</p>
          <button type="button" className="ge-more" onClick={() => signedOut ? window.location.reload() : void refetch()}>{signedOut ? 'Reload' : 'Try again'}</button></div>}
  </div>;
}
