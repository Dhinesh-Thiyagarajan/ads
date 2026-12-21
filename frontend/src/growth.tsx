import {ArrowRight, Ban, CheckCircle2, ExternalLink, FlaskConical, Lightbulb, MessageSquareReply, Pause, Play, RefreshCw, RotateCcw, Send, Trophy} from 'lucide-react';
import {useCallback, useEffect, useState, type ReactNode} from 'react';
import {adProviderName, api, topShare, type AudienceHint, type Breakdown, commentCategoryName, dateInput, errorMessage, money, platformName, root, timeLabel, zonedISO,
  type AdAccount, type AdPool, type AdProvider, type BudgetChange, type Campaign, type CampaignStatus, type CommentCategory, type CommentStatus, type GrowthSettings,
  type GuidanceVersion, type Platform, type RankedPost, type Snapshot, type SocialComment,canManage} from './data';
import {Empty, PageTitle, PlatformLabel} from './common';

function Feedback({error,success}:{error?:string;success?:string}) {
  return error ? <div className="error" role="alert">{error}</div> : success ? <div className="success" role="status">{success}</div> : null;
}

function usePoll<T>(path:string, every=5000) {
  const [data,setData]=useState<T>();
  const [error,setError]=useState('');
  const load=useCallback(async()=>{try{setData(await api<T>(path));setError('');}catch(e){setError(errorMessage(e));}},[path]);
  useEffect(()=>{void load();const timer=window.setInterval(()=>void load(),every);return()=>window.clearInterval(timer);},[load,every]);
  return {data,error,load};
}

function useAction(after?:()=>Promise<void>) {
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[success,setSuccess]=useState('');
  const run=async(task:()=>Promise<unknown>,message:string)=>{
    setBusy(true);setError('');setSuccess('');
    try{await task();setSuccess(message);await after?.();}catch(e){setError(errorMessage(e));}
    finally{setBusy(false);}
  };
  return {busy,error,success,run};
}

const lines=(text:string)=>text.split('\n').map(item=>item.trim()).filter(Boolean);
const csv=(text:string)=>text.split(',').map(item=>item.trim()).filter(Boolean);

export function SettingsForm({bid,settings,owner,children,refresh}:{bid:number;settings:GrowthSettings;owner:boolean;refresh:()=>Promise<void>;
  children:(value:GrowthSettings,set:(next:GrowthSettings)=>void)=>ReactNode}) {
  const [value,setValue]=useState(settings);
  const {busy,error,success,run}=useAction(refresh);
  useEffect(()=>setValue(settings),[settings]);
  return <form className="form-stack" onSubmit={e=>{e.preventDefault();void run(()=>api(root(bid)+'/growth','PUT',value),'Settings saved.');}}>
    <fieldset disabled={!owner||busy} className="plain-fieldset">{children(value,setValue)}</fieldset>
    <Feedback error={error} success={success}/>
    {owner&&<button className="button" disabled={busy}>Save settings</button>}
  </form>;
}

/** Automatic reply rules. Set by the account manager. */
export function ReplyFields({value,set}:{value:GrowthSettings;set:(next:GrowthSettings)=>void}) {
  return <div className="form-grid">
    <label className="check-label"><input type="checkbox" checked={value.auto_reply} onChange={e=>set({...value,auto_reply:e.target.checked})}/> Answer automatically</label>
    <fieldset><legend>Categories answered without review</legend><div className="actions">{(['praise','doubt'] as const).map(key=>
      <label className="check-label" key={key}><input type="checkbox" checked={value.auto_reply_categories.includes(key)}
        onChange={e=>set({...value,auto_reply_categories:e.target.checked?[...value.auto_reply_categories,key]:value.auto_reply_categories.filter(k=>k!==key)})}/>{commentCategoryName[key]}</label>)}</div></fieldset>
    <label>Minimum confidence (0.5–1)<input type="number" min={.5} max={1} step={.05} value={value.min_confidence} onChange={e=>set({...value,min_confidence:+e.target.value})}/></label>
    <label>Automatic replies per hour<input type="number" min={0} max={200} value={value.max_auto_replies_per_hour} onChange={e=>set({...value,max_auto_replies_per_hour:+e.target.value})}/></label>
    <label>Check for comments every (minutes)<input type="number" min={5} max={240} value={value.comment_sync_minutes} onChange={e=>set({...value,comment_sync_minutes:+e.target.value})}/></label>
    <label>Watch posts for (days)<input type="number" min={1} max={60} value={value.comment_window_days} onChange={e=>set({...value,comment_window_days:+e.target.value})}/></label>
    <small className="muted full">Registration, pricing and complaint comments always wait for the client's approval. Spam is hidden and never answered.</small>
  </div>;
}

/** How often the learned guidance is refined. Set by the account manager. */
export function RefinementFields({value,set}:{value:GrowthSettings;set:(next:GrowthSettings)=>void}) {
  return <div className="form-grid">
    <label className="check-label"><input type="checkbox" checked={value.learning_enabled} onChange={e=>set({...value,learning_enabled:e.target.checked})}/> Refine guidance automatically</label>
    <label>Refine after every (posts)<input type="number" min={3} max={50} value={value.learning_every_posts} onChange={e=>set({...value,learning_every_posts:+e.target.value})}/></label>
  </div>;
}

// ---------------- Comments ----------------

const commentStatusLabel: Record<CommentStatus,[string,string]> = {
  new:['Analysing','generating'], awaiting_approval:['Needs your reply','awaiting_approval'], approved:['Queued to send','scheduled'],
  sending:['Sending','publishing'], replied:['Replied','published'], skipped:['Skipped','draft-neutral'], hidden:['Hidden','draft-neutral'],
  failed:['Failed','failed']
};

export function Comments({snap,refresh}:{snap:Snapshot;refresh:()=>Promise<void>}) {
  type Data={comments:SocialComment[];counts:Record<string,number>;settings:GrowthSettings;sandbox:boolean;
    posts:{id:number;topic:string;platform:Platform;status:string}[];synced_at:string|null;last_error:string|null};
  const bid=snap.business.id, owner=canManage(snap.business);
  const {data,error,load}=usePoll<Data>(root(bid)+'/comments');
  const [tab,setTab]=useState<string>('needs');
  const [drafts,setDrafts]=useState<Record<number,string>>({});
  const {busy,error:actionError,success,run}=useAction(async()=>{await load();await refresh();});
  const [test,setTest]=useState({post_id:0,author:'Test visitor',message:''});
  if(!data)return <><PageTitle title="Comments" body="Loading comments…"/><Feedback error={error}/></>;
  const needs=(c:SocialComment)=>['awaiting_approval','failed'].includes(c.status);
  const shown=data.comments.filter(c=>tab==='needs'?needs(c):tab==='all'?c.status!=='hidden':tab==='messages'?c.kind==='message'&&c.status!=='hidden':tab==='spam'?c.category==='spam':c.category===tab);
  const messages=data.comments.filter(c=>c.kind==='message'&&c.status!=='hidden').length;
  const tabs:[string,string,number][]=[['needs','Needs reply',data.comments.filter(needs).length],['all','All',data.comments.filter(c=>c.status!=='hidden').length],
    ...(snap.messaging||messages?[['messages','Direct messages',messages] as [string,string,number]]:[]),
    ...(Object.keys(commentCategoryName) as CommentCategory[]).map(key=>[key,commentCategoryName[key],data.counts[key]??0] as [string,string,number])];
  return <><PageTitle title="Comments & messages" body={`Comments on your Facebook and Instagram posts${snap.messaging?', and direct messages,':''} sorted into categories. Praise and simple doubts are answered automatically; everything else waits for you.`}
    actions={<button className="button" onClick={()=>void load()}><RefreshCw size={16}/> Refresh</button>}/>
    <p className="muted small-note">{data.synced_at?`Checked for new comments ${timeLabel(data.synced_at,snap.business.timezone)}.`:'Comments are checked every few minutes once posts are published.'}
      {data.last_error&&<span className="warning-text"> Last problem: {data.last_error}</span>}</p>
    <Feedback error={error||actionError} success={success}/>
    <div className="filter-bar"><div className="tabs">{tabs.map(([key,label,count])=><button key={key} className={tab===key?'selected':''} onClick={()=>setTab(key)}>
      {label}{count>0&&<b className="tab-count">{count}</b>}</button>)}</div></div>
    {shown.length?<div className="comment-list">{shown.map(c=>{
      const [label,tone]=commentStatusLabel[c.status];
      const editable=['awaiting_approval','failed','skipped','hidden'].includes(c.status);
      return <article className="panel padded comment-card" key={c.id}>
        <div className="between"><div className="comment-meta"><PlatformLabel platform={c.platform}/><strong>{c.author||'Someone'}</strong>
          <small>{c.kind==='message'?'Direct message':`on “${c.topic}”`} · {timeLabel(c.commented_at,snap.business.timezone)}{c.is_test&&' · test comment'}</small></div>
          <span className={'pill '+tone}><i/>{label}</span></div>
        <p className="comment-text">{c.message}</p>
        <div className="comment-tags">
          <select aria-label="Category" value={c.category??''} disabled={busy||!c.category} onChange={e=>void run(()=>api(root(bid)+'/comments/'+c.id+'/category','PUT',{category:e.target.value}),'Category updated.')}>
            {!c.category&&<option value="">Not sorted yet</option>}
            {(Object.keys(commentCategoryName) as CommentCategory[]).map(key=><option key={key} value={key}>{commentCategoryName[key]}</option>)}</select>
          {c.sentiment&&<span className={'pill sentiment-'+c.sentiment}>{c.sentiment}</span>}
          {c.summary&&<small className="muted">{c.summary}</small>}</div>
        {c.error&&<p className="error">{c.error}</p>}
        {c.status==='replied'||c.status==='approved'||c.status==='sending'
          ?<div className="reply-box sent"><MessageSquareReply size={16}/><div><small>{c.auto_replied?'Automatic reply':'Your reply'}{c.replied_at&&' · '+timeLabel(c.replied_at,snap.business.timezone)}</small><p>{c.reply}</p></div></div>
          :editable&&c.status!=='hidden'||c.status==='hidden'&&tab==='spam'?<div className="form-stack">
            <label>Reply<textarea value={drafts[c.id]??c.reply} rows={3} onChange={e=>setDrafts({...drafts,[c.id]:e.target.value})}
              placeholder="Write a reply"/></label>
            <div className="actions"><button className="primary" disabled={busy} onClick={()=>void run(()=>api(root(bid)+'/comments/'+c.id+'/send','POST',{reply:drafts[c.id]??c.reply}),'Reply queued. It is sent within a few seconds.')}>
              <Send size={15}/> {c.status==='failed'?'Send again':'Send reply'}</button>
              {c.status!=='skipped'&&<button className="button" disabled={busy} onClick={()=>void run(()=>api(root(bid)+'/comments/'+c.id+'/skip','POST'),'Comment skipped.')}>Skip</button>}</div>
          </div>:null}
      </article>;})}</div>
      :<div className="panel"><Empty title="Nothing here" body={tab==='needs'?'No comments are waiting for you.':'Comments in this category will appear here.'}/></div>}
    {snap.ai.editable&&<details className="panel padded section-gap"><summary><strong>Reply settings</strong></summary>
      <SettingsForm bid={bid} settings={data.settings} owner={owner} refresh={load}>{(value,set)=><ReplyFields value={value} set={set}/>}</SettingsForm></details>}
    {data.sandbox&&<form className="panel padded form-stack section-gap" onSubmit={e=>{e.preventDefault();
      void run(()=>api(root(bid)+'/comments/test','POST',test),'Test comment added. The AI sorts it shortly; with a local model this can take a minute or two.');setTest({...test,message:''});}}>
      <h2><FlaskConical size={18}/> Try it with a test comment</h2><p className="muted">Sandbox only: test comments are sorted and answered here, never posted anywhere.</p>
      <div className="form-grid"><label>Post<select required value={test.post_id||''} onChange={e=>setTest({...test,post_id:+e.target.value})}>
        <option value="" disabled>Choose a post</option>{data.posts.map(p=><option key={p.id} value={p.id}>{p.topic} ({platformName[p.platform]})</option>)}</select></label>
        <label>Name<input value={test.author} maxLength={80} required onChange={e=>setTest({...test,author:e.target.value})}/></label>
        <label className="full">Comment<textarea required maxLength={1000} value={test.message} placeholder="How do I register for the grade 9 batch?" onChange={e=>setTest({...test,message:e.target.value})}/></label></div>
      <button className="button" disabled={busy||!test.post_id}>Add test comment</button></form>}
  </>;
}

// ---------------- Ads ----------------

const campaignTone: Record<CampaignStatus,[string,string]> = {
  generating:['Writing ad copy','generating'], awaiting_approval:['Needs approval','awaiting_approval'], approved:['Launching soon','scheduled'],
  launching:['Launching','publishing'], active:['Live','published'], paused:['Paused','draft-neutral'], completed:['Finished','approved'],
  rejected:['Rejected','rejected'], failed:['Failed','failed']
};

type AdsData={accounts:AdAccount[];campaigns:Campaign[];eligible_posts:{id:number;topic:string;platform:Platform;status:string;media_ids:number[];external_id:string|null}[];
  pools:AdPool[];budget_changes:BudgetChange[];audience_hint:AudienceHint|null;
  month_spend:number|string;month_committed:number|string;settings:GrowthSettings;sandbox:boolean;providers:Record<AdProvider,boolean>};

/** People reached per unit of money: how the auto budget compares ads. */
function reachRate(c:Campaign) {
  const spend=Number(c.spend), reached=Number(c.metrics.reach??c.metrics.impressions??0);
  return spend>0?reached/spend:0;
}

function AutoBudget({data,zone}:{data:AdsData;zone:string}) {
  const pool=data.pools.find(p=>p.status!=='closed');
  const settings=data.settings;
  if(!settings.ads_auto_budget&&!pool&&!data.budget_changes.length)return null;
  const budget=Number(pool?.budget??0), spend=Number(pool?.spend??0);
  const month=pool?new Date(pool.month+'T00:00:00').toLocaleDateString(undefined,{month:'long'}):'';
  return <section className="panel padded form-stack section-gap"><h2>Auto budget</h2>
    {pool?<><div className="campaign-figures"><span><strong>{money(spend,pool.currency)}</strong> spent in {month}</span>
        <span>{money(budget,pool.currency)} budget</span><span>{pool.status==='paused'?'Paused':'Running'}</span></div>
      <div className="budget-bar" aria-label="Auto budget used"><i style={{width:Math.min(100,budget?spend/budget*100:0)+'%'}}/></div>
      {pool.error&&<p className="warning-text">{pool.error}</p>}</>
      :<p className="muted">No auto-budget ads this month yet. Approve a Meta ad or a suggested boost to start.</p>}
    <p className="muted">Meta ads share one budget: what's left of your monthly cap, spread over the rest of the month. Meta moves it
      toward the ads that reach the most people per {pool?.currency??'rupee'}. Once a day we pause an ad that has spent at
      least {money(settings.ads_test_spend,pool?.currency??'INR')} over {settings.ads_test_days} days and reaches under {Math.round(settings.ads_pause_ratio*100)}% of
      the best ad's people per {pool?.currency??'rupee'}.</p>
    {!!data.budget_changes.length&&<><h3>Recent changes</h3><ul className="change-list">{data.budget_changes.slice(0,12).map(change=>
      <li key={change.id}><small className="muted">{timeLabel(change.created_at,zone)}</small> {change.reason}</li>)}</ul></>}
  </section>;
}

export function Ads({snap,refresh}:{snap:Snapshot;refresh:()=>Promise<void>}) {
  const bid=snap.business.id, owner=canManage(snap.business);
  const {data,error,load}=usePoll<AdsData>(root(bid)+'/ads',8000);
  const action=useAction(async()=>{await load();await refresh();});
  const params=new URLSearchParams(location.search);
  const [choice,setChoice]=useState(Number(params.get('choice')));
  const [choices,setChoices]=useState<{label:string;index:number;platform:string}[]>([]);
  const [choiceError,setChoiceError]=useState('');
  useEffect(()=>{if(choice)api<typeof choices>(root(bid)+'/oauth/choices/'+choice).then(setChoices).catch(e=>setChoiceError(errorMessage(e)));},[bid,choice]);
  if(!data)return <><PageTitle title="Ads" body="Loading…"/><Feedback error={error}/></>;
  const currency=data.accounts[0]?.currency??'INR';
  const cap=data.settings.ads_monthly_cap;
  return <><PageTitle title="Ads" body="Promote approved posts on Meta and Google. Nothing spends money until you approve it, and every campaign stays within your caps."/>
    <Feedback error={error||action.error||choiceError||params.get('error')||''} success={action.success}/>
    {!!choices.length&&<div className="panel padded form-stack"><h2>Select an ad account</h2>{choices.map(item=><button className="button" key={item.index} disabled={action.busy}
      onClick={()=>void action.run(async()=>{await api(root(bid)+'/oauth/choices/'+choice,'POST',{choice:item.index});setChoices([]);setChoice(0);
        history.replaceState(null,'','/?view=ads&business='+bid);},'Ad account connected.')}>{item.label}<ArrowRight size={16}/></button>)}</div>}
    <section className="metrics">
      <div className="metric compact-metric"><strong>{money(data.month_spend,currency)}</strong><span className="metric-label">Spent this month</span></div>
      <div className="metric compact-metric"><strong>{money(data.month_committed,currency)}</strong><span className="metric-label">Committed this month</span></div>
      <div className="metric compact-metric"><strong>{cap?money(cap,currency):'Not set'}</strong><span className="metric-label">Monthly cap</span></div>
      <div className="metric compact-metric"><strong>{data.campaigns.filter(c=>c.status==='active').length}</strong><span className="metric-label">Live campaigns</span></div>
    </section>
    {!cap&&<div className="warning">Set a monthly cap below before any campaign can be approved.</div>}
    <div className="ads-grid">
      <section className="panel padded form-stack"><h2>Spending limits</h2>
        <SettingsForm bid={bid} settings={data.settings} owner={owner} refresh={load}>{(value,set)=><div className="form-grid">
          <label>Monthly cap ({currency})<input type="number" min={0} step="any" value={value.ads_monthly_cap} onChange={e=>set({...value,ads_monthly_cap:+e.target.value})}/></label>
          <label>Largest daily budget ({currency}, 0 = no limit)<input type="number" min={0} step="any" value={value.ads_max_daily_budget} onChange={e=>set({...value,ads_max_daily_budget:+e.target.value})}/></label>
          <label className="check-label full"><input type="checkbox" checked={value.ads_auto_budget} onChange={e=>set({...value,ads_auto_budget:e.target.checked})}/>
            Auto budget for Meta ads: share the month's budget and move it to the ads with the best reach</label>
          {value.ads_auto_budget&&<label className="check-label full"><input type="checkbox" checked={value.ads_suggest} onChange={e=>set({...value,ads_suggest:e.target.checked})}/>
            Suggest my best posts to boost each week (you approve each one)</label>}
          <small className="muted full">{value.ads_auto_budget
            ?'Meta ads have no budget of their own: they share what is left of the monthly cap. Google ads keep a fixed daily budget. Everything pauses automatically when the month\'s spend reaches the cap.'
            :'A campaign is approved only if its total budget fits in what is left of the monthly cap. Live campaigns pause automatically when the month\'s spend reaches the cap.'}</small>
        </div>}</SettingsForm></section>
      <section className="panel padded form-stack"><h2>Ad accounts</h2>
        {data.accounts.map(a=><div className="account-row" key={a.id}><div><strong>{a.label}</strong>
          <small>{adProviderName[a.provider]} · {a.currency}{a.sandbox?' · simulated, no real spend':a.details.test_account?' · Google test account':''}{a.status==='expired'?' · reconnect required':''}</small></div>
          {owner&&<button className="danger-link" disabled={action.busy} onClick={()=>void action.run(()=>api(root(bid)+'/ad-accounts/'+a.id+'/disconnect','POST'),'Ad account disconnected.')}>Disconnect</button>}</div>)}
        {!data.accounts.length&&<p className="muted">No ad accounts connected yet.</p>}
        {owner&&<div className="actions">{(['meta_ads','google_ads'] as AdProvider[]).map(provider=><button key={provider} className="button" disabled={action.busy||!data.providers[provider]}
          title={data.providers[provider]?'':'Add the API credentials to the server first (see docs/ads-setup.md).'}
          onClick={()=>void action.run(async()=>{const {url}=await api<{url:string}>(root(bid)+'/oauth/'+provider,'POST');location.assign(url);},'Opening authorization…')}>
          <ExternalLink size={15}/> Connect {adProviderName[provider]}</button>)}
          {data.sandbox&&(['meta_ads','google_ads'] as AdProvider[]).map(provider=><button key={'s'+provider} className="button" disabled={action.busy}
            onClick={()=>void action.run(()=>api(root(bid)+'/ads/sandbox/'+provider,'POST'),'Sandbox account connected.')}><FlaskConical size={15}/> Sandbox {adProviderName[provider]}</button>)}</div>}
        {!data.providers.meta_ads&&!data.providers.google_ads&&<small className="muted">Real ad accounts need Meta or Google API credentials on the server. {data.sandbox?'Until then, use a sandbox account to try the workflow.':''}</small>}
      </section>
    </div>
    <AutoBudget data={data} zone={snap.business.timezone}/>
    <Promote bid={bid} data={data} done={load}/>
    <h2 className="section-title">Campaigns</h2>
    {data.campaigns.length?<div className="campaign-list">{data.campaigns.map(c=><CampaignCard key={c.id+':'+c.revision} c={c} snap={snap} owner={owner} after={async()=>{await load();await refresh();}}/>)}</div>
      :<div className="panel"><Empty title="No campaigns yet" body="Promote an approved post to create your first ad draft."/></div>}
  </>;
}

function Promote({bid,data,done}:{bid:number;data:AdsData;done:()=>Promise<void>}) {
  const accounts=data.accounts.filter(a=>a.status==='connected');
  // Targeting starts from who follows the account, when Meta reports it.
  const hint=data.audience_hint;
  const [form,setForm]=useState({post_id:0,ad_account_id:0,objective:'traffic',daily_budget:300,days:7,countries:hint?.countries.join(', ')??'IN',
    age_min:hint?.age_min??18,age_max:hint?.age_max??65,locations:'',link:''});
  const {busy,error,success,run}=useAction(done);
  const account=accounts.find(a=>a.id===form.ad_account_id);
  const auto=data.settings.ads_auto_budget&&account?.provider==='meta_ads';
  if(!accounts.length||!data.eligible_posts.length)return <div className="panel padded section-gap"><h2>Promote a post</h2>
    <p className="muted">{!accounts.length?'Connect an ad account first.':'Approve a post first. Only approved, scheduled or published posts can be promoted.'}</p></div>;
  return <form className="panel padded form-stack section-gap" onSubmit={e=>{e.preventDefault();void run(()=>api(root(bid)+'/ads/campaigns','POST',{
    post_id:form.post_id,ad_account_id:form.ad_account_id,objective:account?.provider==='google_ads'?'search':form.objective,daily_budget:form.daily_budget,days:form.days,link:form.link,
    audience:{countries:csv(form.countries),age_min:form.age_min,age_max:form.age_max,locations:csv(form.locations),keywords:[]}}),
    'Ad draft created. The AI is writing the ad copy; it appears below for approval.');}}>
    <h2>Promote a post</h2>
    <div className="form-grid">
      <label>Post<select required value={form.post_id||''} onChange={e=>setForm({...form,post_id:+e.target.value})}><option value="" disabled>Choose a post</option>
        {data.eligible_posts.map(p=><option key={p.id} value={p.id}>{p.topic} ({platformName[p.platform]}, {p.status})</option>)}</select></label>
      <label>Ad account<select required value={form.ad_account_id||''} onChange={e=>setForm({...form,ad_account_id:+e.target.value})}><option value="" disabled>Choose an account</option>
        {accounts.map(a=><option key={a.id} value={a.id}>{a.label}</option>)}</select></label>
      {auto?<label>Budget<input value="Auto budget (most reach)" disabled/></label>
        :account?.provider!=='google_ads'?<label>Goal<select value={form.objective} onChange={e=>setForm({...form,objective:e.target.value})}>
        <option value="traffic">Website visits (uses the post image)</option><option value="engagement">Boost the published Facebook post</option></select></label>
        :<label>Campaign type<input value="Google Search ads" disabled/></label>}
      {!auto&&<><label>Daily budget ({account?.currency??'INR'})<input type="number" min={1} step="any" required value={form.daily_budget} onChange={e=>setForm({...form,daily_budget:+e.target.value})}/></label>
      <label>Days<input type="number" min={1} max={90} required value={form.days} onChange={e=>setForm({...form,days:+e.target.value})}/></label></>}
      <label>Countries (two-letter codes)<input value={form.countries} onChange={e=>setForm({...form,countries:e.target.value})} placeholder="IN"/></label>
      {account?.provider==='google_ads'?<label>Cities or regions (comma separated)<input value={form.locations} onChange={e=>setForm({...form,locations:e.target.value})} placeholder="Chennai"/></label>
        :<><label>Minimum age<input type="number" min={18} max={65} value={form.age_min} onChange={e=>setForm({...form,age_min:+e.target.value})}/></label>
        <label>Maximum age<input type="number" min={18} max={65} value={form.age_max} onChange={e=>setForm({...form,age_max:+e.target.value})}/></label></>}
      <label className="full">Landing page (defaults to your website)<input type="url" value={form.link} onChange={e=>setForm({...form,link:e.target.value})} placeholder="https://"/></label>
    </div>
    {hint&&<p className="muted">Ages and countries start from your followers ({hint.summary.replace(/^Followers: /,'').replace(/\.$/,'')}). Change them if this ad is for someone else.</p>}
    <p className="muted">{auto?<>This ad joins the month's auto budget and runs until the month ends. It gets more money if it reaches more people.</>
      :<>Total budget: <strong>{money(form.daily_budget*form.days,account?.currency??'INR')}</strong>.</>} You review the ad copy and approve before anything is spent.</p>
    <Feedback error={error} success={success}/>
    <button className="primary" disabled={busy}>Create ad draft</button>
  </form>;
}

/** Who an ad reached most, from Meta's breakdowns: "Reached most: ages 25-34 (41%) · female (58%) · instagram (63%)". */
function Reached({audience}:{audience?:Breakdown}) {
  const parts=([['age','ages '],['gender',''],['placement','on '],['region','in ']] as const)
    .map(([key,prefix])=>{const top=topShare(audience?.[key]);return top?`${prefix}${top[0]} (${top[1]}%)`:null;}).filter(Boolean);
  return parts.length?<p className="muted">Reached most: {parts.join(' · ')}</p>:null;
}

function CampaignCard({c,snap,owner,after}:{c:Campaign;snap:Snapshot;owner:boolean;after:()=>Promise<void>}) {
  const bid=snap.business.id, zone=snap.business.timezone;
  const editable=['awaiting_approval','rejected','failed'].includes(c.status)&&!c.uncertain;
  const days=Math.max(1,Math.round((Date.parse(c.end_at)-Date.parse(c.start_at))/86400000));
  const [edit,setEdit]=useState({daily:Number(c.daily_budget),days,start:dateInput(c.start_at,zone),countries:c.audience.countries.join(', '),
    age_min:c.audience.age_min,age_max:c.audience.age_max,locations:c.audience.locations.join(', '),keywords:c.audience.keywords.join('\n'),
    primary_text:c.copy.primary_text??'',headline:c.copy.headline??'',description:c.copy.description??'',link:c.copy.link??'',
    call_to_action:c.copy.call_to_action??'LEARN_MORE',headlines:(c.copy.headlines??[]).join('\n'),descriptions:(c.copy.descriptions??[]).join('\n')});
  const {busy,error,success,run}=useAction(after);
  const [label,tone]=campaignTone[c.status];
  const google=c.provider==='google_ads';
  const spend=Number(c.spend), total=Number(c.total_budget);
  const set=(key:keyof typeof edit)=>(e:{target:{value:string}})=>setEdit({...edit,[key]:typeof edit[key]==='number'?+e.target.value:e.target.value});
  async function save(){
    await api(root(bid)+'/ads/campaigns/'+c.id,'PUT',{revision:c.revision,daily_budget:edit.daily,days:edit.days,start_at:zonedISO(edit.start,zone),
      audience:{countries:csv(edit.countries),age_min:edit.age_min,age_max:edit.age_max,locations:csv(edit.locations),keywords:lines(edit.keywords)},
      copy:{primary_text:edit.primary_text,headline:edit.headline,description:edit.description,link:edit.link,call_to_action:edit.call_to_action,
        headlines:lines(edit.headlines),descriptions:lines(edit.descriptions)}});
  }
  const act=(name:string)=>api(root(bid)+'/ads/campaigns/'+c.id+'/'+name,'POST',{revision:c.revision});
  return <article className="panel padded campaign-card">
    <div className="between"><div><strong>{c.topic}</strong><small className="muted block">{adProviderName[c.provider]} · {c.account_label} · {c.objective==='search'?'Search ads':c.objective==='engagement'?'Post boost':c.objective==='reach'?'Reach':'Website visits'}{c.source==='suggested'?' · suggested':''}</small></div>
      <span className={'pill '+tone}><i/>{label}</span></div>
    {c.note&&<p className="muted">{c.note}</p>}
    <div className="campaign-figures">{c.auto?<span><strong>Auto budget</strong> · shared, follows reach</span>
      :<><span><strong>{money(c.daily_budget,c.currency)}</strong>/day</span><span>{days} days · {money(total,c.currency)} total</span></>}
      <span>{timeLabel(c.start_at,zone)} → {timeLabel(c.end_at,zone)}</span></div>
    {['active','paused','completed'].includes(c.status)&&<>{!c.auto&&<div className="budget-bar" aria-label="Budget used"><i style={{width:Math.min(100,spend/total*100)+'%'}}/></div>}
      <div className="analytics-values"><span>{money(spend,c.currency)} spent</span>{c.auto&&spend>0&&<span><strong>{reachRate(c).toFixed(0)}</strong> people reached per {c.currency==='INR'?'₹':c.currency}</span>}
        {Object.entries(c.metrics).filter(([,v])=>typeof v==='number').map(([k,v])=><span key={k}>{(v as number).toLocaleString()} {k}</span>)}</div></>}
    <Reached audience={c.metrics.audience as Breakdown|undefined}/>
    {c.error&&<p className={c.status==='failed'?'error':'warning-text'}>{c.error}</p>}
    {editable&&<details className="campaign-edit" open={c.status==='awaiting_approval'}><summary>Ad copy, audience and budget</summary><div className="form-grid">
      {google?<><label className="full">Headlines (one per line, 3–15, max 30 characters)<textarea rows={6} value={edit.headlines} onChange={set('headlines')}/></label>
        <label className="full">Descriptions (one per line, 2–4, max 90 characters)<textarea rows={4} value={edit.descriptions} onChange={set('descriptions')}/></label>
        <label className="full">Keywords (one per line)<textarea rows={5} value={edit.keywords} onChange={set('keywords')}/></label>
        <label>Cities or regions<input value={edit.locations} onChange={set('locations')}/></label></>
      :<><label className="full">Ad text<textarea rows={4} value={edit.primary_text} onChange={set('primary_text')}/></label>
        <label>Headline<input value={edit.headline} maxLength={255} onChange={set('headline')}/></label>
        <label>Description<input value={edit.description} maxLength={255} onChange={set('description')}/></label>
        <label>Button<select value={edit.call_to_action} onChange={set('call_to_action')}>{['LEARN_MORE','SIGN_UP','CONTACT_US','APPLY_NOW','BOOK_NOW','GET_QUOTE'].map(v=><option key={v} value={v}>{v.replace('_',' ').toLowerCase()}</option>)}</select></label>
        <label>Ages<span className="inline-pair"><input type="number" min={18} max={65} value={edit.age_min} onChange={set('age_min')}/><input type="number" min={18} max={65} value={edit.age_max} onChange={set('age_max')}/></span></label></>}
      <label>Countries<input value={edit.countries} onChange={set('countries')}/></label>
      <label>Landing page<input type="url" value={edit.link} onChange={set('link')}/></label>
      {!c.auto&&<><label>Daily budget<input type="number" min={1} step="any" value={edit.daily} onChange={set('daily')}/></label>
      <label>Days<input type="number" min={1} max={90} value={edit.days} onChange={set('days')}/></label></>}
      <label>Start<input type="datetime-local" value={edit.start} onChange={set('start')}/></label>
    </div><button className="button" disabled={busy} onClick={()=>void run(save,'Changes saved. Approve again to launch.')}>Save changes</button></details>}
    <Feedback error={error} success={success}/>
    <div className="actions">
      {c.status==='awaiting_approval'&&owner&&<button className="primary" disabled={busy} onClick={()=>void run(()=>act('approve'),c.sandbox?'Approved. It launches in the sandbox shortly.':'Approved. It launches shortly.')}>
        <CheckCircle2 size={15}/> {c.auto?'Approve & launch (within your monthly cap)':`Approve & launch (${money(total,c.currency)} max)`}</button>}
      {c.status==='awaiting_approval'&&<button className="button" disabled={busy} onClick={()=>void run(()=>act('reject'),'Campaign rejected.')}><Ban size={15}/> Reject</button>}
      {c.status==='active'&&owner&&<button className="button" disabled={busy} onClick={()=>void run(()=>act('pause'),'Campaign paused.')}><Pause size={15}/> Pause</button>}
      {c.status==='paused'&&owner&&<button className="button" disabled={busy} onClick={()=>void run(()=>act('resume'),'Campaign resumed.')}><Play size={15}/> Resume</button>}
    </div>
    {!owner&&c.status==='awaiting_approval'&&<small className="muted">The business owner approves spending.</small>}
  </article>;
}

// ---------------- Insights ----------------

export function Insights({snap}:{snap:Snapshot}) {
  type Data={ranked:RankedPost[];versions:GuidanceVersion[];minimum:number;learned_at:string|null;settings:GrowthSettings;
    mature_posts:number;learned_posts:number;mature_days:number};
  const bid=snap.business.id, owner=snap.ai.editable, zone=snap.business.timezone;
  const {data,error,load}=usePoll<Data>(root(bid)+'/insights',15000);
  const {busy,error:actionError,success,run}=useAction(load);
  const active=data?.versions.find(v=>v.active);
  const [guidance,setGuidance]=useState<string>();
  if(!data)return <><PageTitle title="Insights" body="Loading…"/><Feedback error={error}/></>;
  const top=data.ranked[0];
  const enough=data.mature_posts>=data.minimum;
  const every=data.settings.learning_every_posts;
  // The first refinement needs a full batch; later ones need that many more settled posts.
  const remaining=Math.max(every-(data.mature_posts-data.learned_posts),data.minimum-data.mature_posts,0);
  return <><PageTitle title="Insights" body="See which posts people liked most, and how that feedback is shaping new content."
    actions={owner&&<button className="primary" disabled={busy||!enough} title={enough?'':`Needs ${data.minimum} published posts with metrics, at least ${data.mature_days} days old`}
      onClick={()=>void run(()=>api(root(bid)+'/insights/learn','POST'),'Analysis finished. New content will follow the updated guidance.')}>
      <Lightbulb size={16}/> {busy?'Analysing… up to a minute':'Analyse now'}</button>}/>
    <Feedback error={error||actionError} success={success}/>
    {top?<section className="panel padded top-post"><Trophy size={22}/><div><small>Top post</small><h2>{top.topic}</h2>
      <p>{top.likes.toLocaleString()} likes · {top.positive} positive comments · {top.comments} comments · {top.score}× a typical {platformName[top.platform]} post</p></div></section>
      :<div className="panel"><Empty title="No performance data yet" body={`Metrics are collected automatically every few hours after posts are published. The first refinement runs once ${every} published posts are at least ${data.mature_days} days old. To start sooner, import your past posts from Social accounts.`}/></div>}
    {!!data.ranked.length&&<section className="panel section-gap"><div className="panel-head"><div><h2>Post performance</h2><p>Score compares each post with the typical post on the same platform. Positive comments count extra; negative ones count against.</p></div></div>
      <div className="table-wrap"><table className="rank-table"><thead><tr><th>#</th><th>Post</th><th>Likes</th><th>Comments</th><th>Positive</th><th>Negative</th><th>Score</th></tr></thead>
        <tbody>{data.ranked.slice(0,20).map((p,i)=><tr key={p.id}><td>{i+1}</td><td><PlatformLabel platform={p.platform}/> {p.topic}</td><td>{p.likes}</td><td>{p.comments}</td>
          <td>{p.positive}</td><td>{p.negative}</td><td><strong>{p.score}×</strong></td></tr>)}</tbody></table></div></section>}
    <section className="panel padded form-stack section-gap"><h2>What the generator is told now</h2>
      {active?<>{active.summary&&<p>{active.summary}</p>}{!!active.insights.length&&<ul className="insight-list">{active.insights.map((item,i)=><li key={i}><strong>{item.finding}</strong><small>{item.evidence}</small></li>)}</ul>}</>
        :<p className="muted">No learned guidance yet. Posts are generated from your business profile alone.</p>}
      <label>Guidance added to every content prompt<textarea rows={8} value={guidance??active?.guidance??''} disabled={!owner} onChange={e=>setGuidance(e.target.value)}
        placeholder="Learned guidance appears here after the first analysis. You can also write your own."/></label>
      {owner&&guidance!==undefined&&guidance!==(active?.guidance??'')&&<button className="button" disabled={busy}
        onClick={()=>void run(async()=>{await api(root(bid)+'/insights/guidance','PUT',{guidance});setGuidance(undefined);},'Guidance saved.')}>Save guidance</button>}
    </section>
    <section className="panel padded form-stack section-gap"><h2>Refinement</h2>
      <p className="muted">{data.settings.learning_enabled
        ?remaining>0?`The guidance is refined after every ${every} posts. Next refinement after ${remaining} more published ${remaining===1?'post':'posts'}.`
          :'A refinement is due and runs within a few minutes.'
        :'Automatic refinement is off.'} Posts count once they are {data.mature_days} days old, when their likes and comments have mostly settled.
        About one new post in five tries something different so weaker post types get a fair chance.</p>
      {data.learned_at&&data.versions.some(v=>v.source==='learning')&&<small className="muted">Last refined {timeLabel(data.learned_at,zone)}.</small>}
      {snap.ai.editable&&<details><summary><strong>Refinement settings</strong></summary>
        <SettingsForm bid={bid} settings={data.settings} owner={owner} refresh={load}>{(value,set)=><RefinementFields value={value} set={set}/>}</SettingsForm></details>}</section>
    <section className="panel section-gap"><div className="panel-head"><div><h2>Change history</h2><p>Every change is kept. Restore any earlier version to undo.</p></div></div>
      {data.versions.length?data.versions.map(v=><div className="analytics-row version-row" key={v.id}><div className="version-tag">#{v.id}</div>
        <div><strong>{v.source==='learning'?'Learned from performance':v.source==='manual'?'Edited by hand':'Restored'}{v.active&&' · active'}</strong>
          <small>{timeLabel(v.created_at,zone)}{v.author?' · '+v.author:''} · {v.summary}</small></div>
        {owner&&!v.active&&<button className="button small" disabled={busy} onClick={()=>void run(()=>api(root(bid)+'/insights/versions/'+v.id+'/restore','POST'),'Version restored.')}><RotateCcw size={14}/> Restore</button>}</div>)
        :<p className="padded muted">No changes yet.</p>}</section>
  </>;
}
