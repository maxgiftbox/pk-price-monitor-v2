import { useEffect, useRef, useState, type ReactNode } from 'react';

import type { GoldenEyeBreakdown, GoldenEyeVideo } from '../types/goldenEye';
import { Cover, formatDay, formatRate, formatTimes, formatViews, groupLabel, groupOf, nameOf } from './goldenEyeShared';

const split = (text: string | null | undefined, mark: string) => (text ?? '').split(mark).map((part) => part.trim()).filter(Boolean);
const meaningful = (text: string | null | undefined) => text && !/^no obvious exaggeration$/i.test(text) ? text : null;

function Player({ video }: { video: GoldenEyeVideo }) {
  const [playing, setPlaying] = useState(false);
  return <div className="ge-player">
    {playing
      ? <iframe title={`TikTok video: ${nameOf(video)}`} allow="autoplay; encrypted-media; fullscreen" src={`https://www.tiktok.com/player/v1/${video.video_id}?autoplay=1&rel=0`} />
      : <button type="button" onClick={() => setPlaying(true)} aria-label="Play video"><Cover video={video} /><span className="ge-play" aria-hidden="true" /></button>}
    <a href={video.url} target="_blank" rel="noopener noreferrer">Open on TikTok</a>
  </div>;
}

function Breakdown({ info, video, other, onOpen }: { info: GoldenEyeBreakdown; video: GoldenEyeVideo; other?: GoldenEyeVideo; onOpen: (id: string) => void }) {
  const steps = split(info.storyboard, '|').map((step) => {
    const at = step.indexOf(':');
    return at > 0 ? [step.slice(0, at), step.slice(at + 1).trim()] : ['', step];
  });
  const reuse = split(info.reuse, '→');
  const surprise = info.surprise || info.reveal;
  const pillars: [string, string | null | undefined][] = [['Opening', info.hook], [info.surprise ? 'Surprise' : 'Reveal', surprise], ['Promise to the viewer', info.benefit]];
  const facts: [string, ReactNode][] = [
    ['Product', info.product], ['Price', info.price], ['Audience', info.audience], ['How to buy', info.how_to_buy],
    ['Caption style', info.title_style], ['Doubts in comments', info.comment_doubts], ['Daraz category', info.daraz_category],
    ['Same account', info.compare_note],
  ];
  return <>
    <section className="ge-why">
      <h3>{video.type === 'viral' ? 'Why it went viral' : 'Why it stayed ordinary'}</h3>
      <p>{info.why}</p>
      <small>AI judgment from video frames, captions and comments. Confidence: {(info.confidence || 'not rated').toLowerCase()}.</small>
    </section>
    <div className="ge-pillars">{pillars.filter(([, text]) => text).map(([label, text]) => <div key={label}><h4>{label}</h4><p>{text}</p></div>)}</div>
    {steps.length > 0 && <section><h3>How the video unfolds</h3><ol className="ge-steps" tabIndex={0} aria-label="Video timeline">{steps.map(([time, text]) => <li key={time + text}><b>{time}</b><span>{text}</span></li>)}</ol></section>}
    {info.comments_say && <section><h3>What viewers say</h3><p>{info.comments_say}</p></section>}
    {reuse.length > 0 && <section><h3>Structure to reuse</h3>{reuse.length > 1 ? <ol className="ge-reuse">{reuse.map((step) => <li key={step}>{step}</li>)}</ol> : <p>{reuse[0]}</p>}</section>}
    {meaningful(info.to_verify) && <p className="ge-check"><strong>Check before using.</strong> {info.to_verify}</p>}
    {other?.breakdown && <section><h3>{video.type === 'viral' ? 'An ordinary video from the same account' : 'The viral video from the same account'}</h3>
      <button type="button" className="ge-other" onClick={() => onOpen(other.video_id)}><Cover video={other} /><span><strong>{nameOf(other)}</strong><small>{formatViews(other.views)} views, {formatRate(other.share_rate)} share rate</small><span>{other.breakdown.why}</span></span></button></section>}
    <details><summary>More details</summary><dl>{facts.filter(([, value]) => value).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl></details>
  </>;
}

export function GoldenEyeModal({ video, videos, onOpen, onClose }: { video: GoldenEyeVideo; videos: GoldenEyeVideo[]; onOpen: (id: string) => void; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = dialog.current!;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    if (!element.open) element.showModal();
    return () => { document.body.style.overflow = overflow; element.close(); };
  }, []);
  useEffect(() => { if (body.current) body.current.scrollTop = 0; }, [video.video_id]);

  const info = video.breakdown;
  const other = videos.find((item) => video.type === 'viral' ? item.video_id === video.compare_with : item.compare_with === video.video_id);
  const price = video.card?.price;
  return <dialog ref={dialog} className="ge-modal" aria-labelledby="ge-modal-title"
    onCancel={(event) => { event.preventDefault(); onClose(); }}
    onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <div className="ge-modal-body" ref={body}>
      <button type="button" className="ge-close" aria-label="Close" onClick={onClose}>×</button>
      <Player key={video.video_id} video={video} />
      <div className="ge-story">
        <header>
          <div className="ge-tags"><span className={`ge-tag ${groupOf(video)}`}>{groupLabel(groupOf(video))}</span>{price && <span className="ge-tag">{price}</span>}{video.type !== 'viral' && <span className="ge-tag">Ordinary video, for comparison</span>}{video.possible_paid_boost && <span className="ge-tag warn" title="Very high views with few likes and comments. A hint only, not proof.">Possible paid boost</span>}</div>
          <h2 id="ge-modal-title">{nameOf(video)}</h2>
          <small>@{video.account}, {formatDay(video.published)}</small>
        </header>
        <div className="ge-metrics">
          <div><strong>{formatViews(video.views)}</strong><small>views</small></div>
          <div><strong>{formatTimes(video.times_usual)}</strong><small>the account's usual views</small></div>
          <div><strong>{formatRate(video.share_rate)}</strong><small>share rate{video.account_usual_share_rate != null && `, usually ${formatRate(video.account_usual_share_rate)}`}</small></div>
        </div>
        {info
          ? <Breakdown info={info} video={video} other={other} onOpen={onOpen} />
          : <>{video.card?.intro && <section className="ge-why"><h3>About this video</h3><p>{video.card.intro}</p></section>}
            {video.title && <section><h3>Caption</h3><p>{video.title}</p></section>}
            <p className="ge-check">The breakdown for this video is not ready yet.</p></>}
      </div>
    </div>
  </dialog>;
}
