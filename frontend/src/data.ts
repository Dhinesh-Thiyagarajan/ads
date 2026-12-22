export const creativeDirections = {
  illustrated:'Educational illustration', split:'Split layout', editorial:'Editorial',
  photographic:'Full-bleed photography', coaching:'Coaching advertisement', technology:'Technology',
  collage:'Collage', corporate:'Corporate', infographic:'Infographic'
} as const;
export type CreativeDirection = keyof typeof creativeDirections;
/** Social platforms every new client starts with. */
export const platforms = ['linkedin', 'instagram', 'facebook'] as const;
/** Every platform a client can post to; Google Business Profile is opt-in. */
export const allPlatforms = ['linkedin', 'instagram', 'facebook', 'google_business'] as const;
export type Platform = typeof allPlatforms[number];
export const platformName: Record<Platform,string> = { linkedin: 'LinkedIn', instagram: 'Instagram', facebook: 'Facebook', google_business: 'Google Business' };
/** Most images per post each platform accepts. Mirrors social.MAX_IMAGES. */
export const maxImages: Record<Platform,number> = { instagram: 10, facebook: 10, linkedin: 20, google_business: 1 };
/** Poster size per platform. Mirrors creative.PLATFORM_SIZES. */
export const posterSize: Record<Platform,string> = { instagram: '4:5 portrait', facebook: '4:5 portrait', linkedin: '1:1 square', google_business: '4:3 landscape' };
export type Status = 'generating' | 'draft' | 'awaiting_approval' | 'approved' | 'scheduled' | 'publishing' | 'published' | 'rejected' | 'failed';
export const statusName: Record<Status,string> = {
  generating: 'Generating', draft: 'Draft', awaiting_approval: 'Awaiting approval', approved: 'Approved',
  scheduled: 'Scheduled', publishing: 'Publishing', published: 'Published', rejected: 'Rejected', failed: 'Failed'
};
export type User = {id:number; name:string; email:string; is_admin?:boolean; totp_enabled?:boolean};
export type Support = {name:string; phone:string; email:string};
export type Pack = 'basic'|'max';
export type Section = 'comments'|'ads'|'analytics'|'insights';
export const sectionName: Record<Section,string> = {comments:'Comments', ads:'Ads', analytics:'Analytics', insights:'Insights'};
// Sections each pack includes, beyond the basics every client has. Mirrors core.PACK_FEATURES.
export const packSections: Record<Pack,Section[]> = {basic:['comments'], max:['comments','ads','analytics','insights']};
export const packName: Record<Pack,string> = {basic:'Basic', max:'Max'};
export type Business = {id:number; name:string; timezone:string; notifications:boolean; role:'owner'|'editor'|'admin';
  pack:Pack; status:'active'|'suspended'; hidden_sections:Section[]; whatsapp:string; whatsapp_alerts:boolean};
/** Owners and account managers can approve spending and change settings. */
export function canManage(business:Business) { return business.role==='owner'||business.role==='admin'; }
/** Whether a section shows in the menu: account managers see every section; clients see their pack minus what they hid. */
export function showsSection(business:Business, section:Section) {
  return business.role==='admin' || (packSections[business.pack].includes(section) && !business.hidden_sections.includes(section));
}
export type Profile = {
  name:string; description:string; industry:string; website:string; offerings:string; audience:string; location:string;
  contact:string; voice:string; language:string; primary:string; secondary:string; goals:string; verified_claims:string; platforms:Platform[];
};
export const blankProfile: Profile = {
  name:'', description:'', industry:'', website:'', offerings:'', audience:'', location:'', contact:'',
  voice:'Professional and friendly', language:'English', primary:'#a1432c', secondary:'#f6e7db', goals:'', verified_claims:'', platforms:[...platforms]
};
/** Longest caption each platform accepts. */
export const captionLimit:Record<Platform,number> = {instagram:2200,facebook:63206,linkedin:3000,google_business:1500};

export type Account = {
  id:number; platform:Platform; label:string; external_id:string; is_default:boolean; expires_at:string|null;
  status:'connected'|'expired'; import_requested_at:string|null; imported_at:string|null;
  import_result:{imported?:number;existing?:number;videos?:number;error?:string};
};
export type Post = {
  id:number; platform:Platform; topic:string; category:string; caption:string; hashtags:string[]; status:Status;
  scheduled_at:string|null; created_at:string; published_at:string|null; revision:number; media_ids:number[];
  account_id:number|null; creative:{headline?:string; call_to_action?:string; image_prompt?:string; image_error?:string; supporting_text?:string;
    direction?:CreativeDirection|'auto'; theme?:string; artwork_id?:number; slides?:{headline:string;text?:string}[]; checks?:Check[]; experiment?:boolean};
  error:string|null; uncertain:boolean; history?:{action:string;actor:string|null;created_at:string}[];
};
/** A draft quality check: something the reviewer should look at before approving. */
export type Check = {level:'problem'|'warning'|'info'; message:string};
/** Drafts that break a rule (a guarantee, an unverified result, hijacked text) need a person to fix or overrule them. */
export const problems = (post:{creative:{checks?:Check[]}}) => (post.creative.checks ?? []).filter(c=>c.level==='problem');
export type BrandKit = {font:'sans'|'serif'|'rounded'|'condensed'; artwork:'ai'|'library'|'mixed'; default_cta:string; show_contact:boolean; theme:string};
export const defaultBrandKit: BrandKit = {font:'sans', artwork:'ai', default_cta:'', show_contact:true, theme:'auto'};
/** An image theme a client can pick: the art style of poster artwork. The prompts behind it stay on the admin side. */
export type ThemeChoice = {key:string; label:string; description:string};
/** An image theme as the admin sees it, with the prompts sent to the image and text models. */
export type ImageTheme = ThemeChoice & {prompt:string; negative:string; writer_hint:string; builtin:boolean; customized:boolean; archived:boolean};
/** No theme: each design direction sets its own style. */
export const AUTO_THEME = 'auto';
export const themeName = (themes:ThemeChoice[], key?:string|null) =>
  !key||key===AUTO_THEME ? 'Automatic' : themes.find(t=>t.key===key)?.label ?? key;
export type LibraryPhoto = {id:number; label:string; width:number; height:number; archived:boolean; used_count:number; created_at:string};
export type AISettings = {
  text_engine:'ollama'|'server'|'claude';claude_model:string;ollama_url:string;model:string;server_url:string;server_model:string;
  image_mode:'template'|'comfyui'|'claude';image_url:string;image_model:string;image_family:'sdxl'|'qwen_image'|'z_image';image_text_encoder:string;image_vae:string;
  width:number;height:number;timeout:number;steps:number;temperature:number;image_timeout:number;reference_strength:number;frequency:string;
  custom_days:number[];run_hour:number;batch_size:number;carousel_every:number;
};
export type Notice = {id:number;kind:string;message:string;created_at:string;read_at:string|null};
export type Snapshot = {
  business:Business; profile:{details:Profile;logo_id:number|null;reference_id:number|null;brand_kit:Partial<BrandKit>;strategy:{objective?:string;positioning?:string;pillars?:string[]}};
  ai:{settings:AISettings;next_run_at:string|null;editable:boolean}; counts:Partial<Record<Status,number>>; accounts:Account[];
  posts:Post[]; notifications:Notice[]; providers:Record<Platform,boolean>;public_media_configured:boolean;
  badges:{comments:number;ads:number}; image_themes:ThemeChoice[]; sandbox:boolean; messaging:boolean; whatsapp_configured:boolean;
  jobs:{id:number;state:string;mode:string;source:string;error:string|null;created_at:string}[];
  gpu:{plans_ready_by:string|null;rewrites_ready_by:string|null};
};

export const ACTIVE_JOB = ['queued','running','drawing'];

/** What to tell the client while drafts are being made. With a GPU schedule, when they will be ready. */
export function generationNote(snap:Snapshot) {
  const active = snap.jobs.filter(job=>ACTIVE_JOB.includes(job.state));
  if (!active.length) return '';
  const plan = active.some(job=>job.mode==='plan');
  const ready = plan ? snap.gpu?.plans_ready_by : snap.gpu?.rewrites_ready_by;
  const what = plan ? 'New drafts' : 'The changes you asked for';
  if (ready) return `${what} will be ready by ${timeLabel(ready,snap.business.timezone,{weekday:'short',hour:'numeric',minute:'2-digit',hour12:true})}. We'll let you know.`;
  return plan ? 'Content generation is in progress. Drafts appear here when ready.' : 'Your changes are being made. The post updates here when ready.';
}

export type GrowthSettings = {
  auto_reply:boolean; auto_reply_categories:('doubt'|'praise')[]; min_confidence:number; max_auto_replies_per_hour:number;
  comment_sync_minutes:number; comment_window_days:number; learning_enabled:boolean; learning_every_posts:number;
  ads_monthly_cap:number; ads_max_daily_budget:number;
  ads_auto_budget:boolean; ads_suggest:boolean; ads_test_spend:number; ads_test_days:number; ads_pause_ratio:number;
};
export type AdPool = {id:number; month:string; status:'pending'|'active'|'paused'|'closed'; budget:number|string; spend:number|string;
  currency:string; error:string|null; rebalanced_at:string|null};
export type BudgetChange = {id:number; kind:'budget'|'paused'|'suggested'|'closed'; reason:string; old_value:number|string|null;
  new_value:number|string|null; campaign_id:number|null; created_at:string};
export type AdProvider = 'meta_ads'|'google_ads';
export const adProviderName: Record<AdProvider,string> = {meta_ads:'Meta Ads', google_ads:'Google Ads'};
export type AdAccount = {id:number; provider:AdProvider; external_id:string; label:string; currency:string; sandbox:boolean;
  status:'connected'|'expired'; details:{pages?:{id:string;name:string}[]; test_account?:boolean}};
export type CampaignStatus = 'generating'|'awaiting_approval'|'approved'|'launching'|'active'|'paused'|'completed'|'rejected'|'failed';
export type Audience = {countries:string[]; age_min:number; age_max:number; locations:string[]; keywords:string[]};
export type AdCopy = {primary_text?:string; headline?:string; description?:string; link?:string; call_to_action?:string;
  headlines?:string[]; descriptions?:string[]; page_id?:string};
export type Campaign = {
  id:number; post_id:number; ad_account_id:number; provider:AdProvider; name:string; objective:'traffic'|'engagement'|'search'|'reach';
  auto:boolean; source:'owner'|'suggested'; note:string|null; pool_id:number|null;
  daily_budget:number|string; total_budget:number|string; currency:string; start_at:string; end_at:string; audience:Audience; copy:AdCopy;
  status:CampaignStatus; revision:number; spend:number|string; metrics:Record<string,number|boolean|string|Record<string,Record<string,number>>>; error:string|null; uncertain:boolean;
  topic:string; platform:Platform; media_ids:number[]; account_label:string; sandbox:boolean; launched_at:string|null; synced_at:string|null;
};
export type CommentCategory = 'doubt'|'registration'|'pricing'|'complaint'|'praise'|'spam'|'other';
export const commentCategoryName: Record<CommentCategory,string> = {
  doubt:'Doubts', registration:'Registration', pricing:'Pricing & fees', complaint:'Complaints', praise:'Praise', spam:'Spam', other:'Other'
};
export type CommentStatus = 'new'|'awaiting_approval'|'approved'|'sending'|'replied'|'skipped'|'hidden'|'failed';
export type SocialComment = {
  id:number; post_id:number|null; kind:'comment'|'message'; platform:Platform; author:string; message:string; commented_at:string; category:CommentCategory|null;
  sentiment:'positive'|'neutral'|'negative'|null; confidence:number|null; summary:string; status:CommentStatus; reply:string;
  auto_replied:boolean; replied_at:string|null; error:string|null; is_test:boolean; topic:string;
};
export type RankedPost = {id:number; platform:Platform; topic:string; category:string; published_at:string; likes:number; comments:number;
  shares:number; positive:number; negative:number; engagement:number; score:number};
export type GuidanceVersion = {id:number; guidance:string; summary:string; insights:{finding:string;evidence:string}[];
  evidence:{top?:{id:number;topic:string;score:number;likes:number;positive:number}[]}; source:'learning'|'manual'|'undo';
  active:boolean; created_at:string; author:string|null};

export function money(value:number|string, currency:string) {
  try { return new Intl.NumberFormat('en-IN',{style:'currency',currency,maximumFractionDigits:2}).format(Number(value)); }
  catch { return Number(value).toFixed(2)+' '+currency; }
}

export function root(id:number) { return '/api/businesses/'+id; }
export function media(id:number, mid:number) { return root(id)+'/media/'+mid; }

/** An API error that keeps the response body, for errors that carry extra fields (such as needs_code). */
export class ApiError extends Error {
  constructor(message:string, public data:Record<string,unknown>, public status:number) { super(message); }
}

export async function api<T>(path:string, method = 'GET', body?:unknown):Promise<T> {
  const multipart = body instanceof FormData;
  const response = await fetch(path,{method,headers:{
    'X-Postroom':'1', ...(body !== undefined && !multipart ? {'Content-Type':'application/json'} : {})
  },body:body === undefined ? undefined : multipart ? body : JSON.stringify(body)});
  let result:Record<string,unknown> = {};
  try { result = await response.json(); } catch { /* an empty or non-JSON error body */ }
  if (!response.ok) throw new ApiError(String(result.detail || 'The request could not be completed.'), result, response.status);
  return result as T;
}

export function errorMessage(e:unknown) { return e instanceof Error ? e.message : 'Something went wrong.'; }

export function timeLabel(value:string|null, timezone:string, options?:Intl.DateTimeFormatOptions) {
  if (!value) return 'Unscheduled';
  return new Intl.DateTimeFormat('en-GB',{timeZone:timezone,...(options ?? {
    day:'numeric',month:'short',hour:'numeric',minute:'2-digit',hour12:true
  })}).format(new Date(value));
}

function numericParts(value:Date, timezone:string) {
  return Object.fromEntries(new Intl.DateTimeFormat('en-CA',{
    timeZone:timezone,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'
  }).formatToParts(value).map(({type,value})=>[type,value]));
}

export function dateInput(value:string|null,timezone:string) {
  if (!value) return '';
  const p = numericParts(new Date(value),timezone);
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
}

export function zonedISO(value:string,timezone:string) {
  if (!value) return null;
  const target = Date.parse(value+'Z');
  let utc = target;
  for (let attempt = 0;attempt < 4;attempt++) {
    const local = dateInput(new Date(utc).toISOString(),timezone);
    if (local === value) return new Date(utc).toISOString();
    utc += target - Date.parse(local+'Z');
  }
  throw new Error('That local time is skipped by a timezone change. Choose a different time.');
}

/** Who saw it, from Meta: {"age": {"25-34": 410}, "gender": {...}, "placement": {...}, "region": {...}}. */
export type Breakdown = Record<string,Record<string,number>>;
export type AudienceHint = {age_min:number; age_max:number; countries:string[]; summary:string};
export type AnalyticsOverview = {
  accounts:{id:number; platform:Platform; label:string; insights:boolean; history:({day:string}&Record<string,number>)[]}[];
  audience:Record<string,[string,number][]>; audience_summary:string; best_hours:number[]; hours_source:'followers'|'past_posts'|'default'};

/** "25-34 (41%)" style: the largest group of a breakdown and its share. */
export function topShare(values:Record<string,number>|undefined):[string,number]|null {
  const entries=Object.entries(values??{});const total=entries.reduce((sum,[,v])=>sum+v,0);
  if(!total)return null;const [label,count]=entries.sort((a,b)=>b[1]-a[1])[0];return [label,Math.round(count*100/total)];
}

/** "6 pm" for a local hour. */
export const hourLabel=(hour:number)=>`${hour%12||12} ${hour<12?'am':'pm'}`;

/** Readable metric names: "profile_visits" → "profile visits", "avg_watch_seconds" → "avg watch (s)". */
export const metricName=(key:string)=>key==='avg_watch_seconds'?'avg watch (s)':key==='skip_rate'?'skip rate %':key.replace(/_/g,' ');
