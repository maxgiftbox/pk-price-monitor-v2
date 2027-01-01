type Text = string | null | undefined;

export type GoldenEyeBreakdown = {
  video_id: string;
  product_short: string;
  why: string;
  product?: Text; price?: Text; title_style?: Text; hook?: Text; reveal?: Text; surprise?: Text; surprise_level?: Text;
  benefit?: Text; audience?: Text; storyboard?: Text; how_to_buy?: Text; comments_say?: Text; comment_doubts?: Text;
  to_verify?: Text; confidence?: Text; reuse?: Text; compare_note?: Text; daraz_category?: Text;
};

export type GoldenEyeCard = {
  name: Text;
  intro?: Text;
  price?: Text;
  is_product: boolean;
  cover_version?: string;
};

export type GoldenEyeVideo = {
  video_id: string;
  url: string;
  account: string;
  published: Text;
  group: Text;
  type: string;
  title: Text;
  views: number;
  times_usual: number | null;
  duration_s?: number | null;
  account_usual_views?: number | null;
  share_rate?: number | null;
  account_usual_share_rate?: number | null;
  possible_paid_boost?: Text;
  compare_with?: Text;
  data_date?: Text;
  breakdown: GoldenEyeBreakdown | null;
  card?: GoldenEyeCard | null;
};

export type GoldenEyeInsight = { finding: string; status: Text; evidence: Text; use_it?: Text; caution?: Text };

export type GoldenEyeDashboard = {
  videos: GoldenEyeVideo[];
  insights: GoldenEyeInsight[];
  skippedRows: number;
  meta: { loadedAt: string; stale: boolean };
};
