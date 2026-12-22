import {ArrowDownRight, ArrowRight, CalendarClock, CalendarDays, CheckCircle2, ChevronLeft, ChevronRight, Circle, CircleAlert, Clock3, FileText, MessageCircle, Square, WandSparkles, X} from 'lucide-react';
import {useMemo,useState} from 'react';
import {ACTIVE_JOB, AUTO_THEME, api, canManage, themeName, problems, dateInput, errorMessage, platformName, root, statusName, timeLabel, zonedISO, type Post, type Snapshot, type Status} from './data';
import {Checks, Creative, Empty, PageTitle, PlatformIcon, PlatformLabel, StatusPill, ThemePicker} from './common';

type View = (page:string)=>void;

export function Overview({snap,go,open,plan,refresh}:{snap:Snapshot;go:View;open:(post:Post)=>void;plan:()=>void;refresh:()=>Promise<void>}) {
  const {posts,business,counts,accounts,ai,jobs} = snap;
  const pending = (counts.awaiting_approval ?? 0)+(counts.draft ?? 0);
  const metrics = [
    {title:'Total content',value:Object.values(counts).reduce((a,b)=>a+b,0),Icon:FileText,note:'Across your channels',page:'calendar',tone:'content'},
    {title:'Needs approval',value:pending,Icon:Clock3,note:'Ready for your review',page:'review',tone:'review'},
    {title:'Scheduled',value:counts.scheduled ?? 0,Icon:CalendarClock,note:'In the publishing queue',page:'calendar',tone:'schedule'},
    {title:'Published',value:counts.published ?? 0,Icon:CheckCircle2,note:'Live on your channels',page:'analytics',tone:'published'}
  ];
  const recent = posts.filter(post=>['awaiting_approval','draft','generating'].includes(post.status)).slice(0,3);
  const now = new Date().toISOString();
  const upcoming = [...posts].filter(post => post.scheduled_at && post.scheduled_at>now && !['rejected','published','failed'].includes(post.status))
    .sort((a,b)=>a.scheduled_at!.localeCompare(b.scheduled_at!)).slice(0,4);
  const late = posts.filter(isLate);
  const running = jobs.find(job=>job.mode==='plan' && ACTIVE_JOB.includes(job.state));
  const active = !!running;
  const [stopping,setStopping] = useState(false);
  async function stop() {
    if(!running)return;
    setStopping(true);
    try {await api(root(business.id)+'/jobs/'+running.id+'/cancel','POST');await refresh();} catch {/* it may have just finished */}
    finally {setStopping(false);}
  }
  return <>
    <PageTitle title="Overview" body="Plan, review, and publish content from one workspace."
      actions={<button className="primary" onClick={plan}><WandSparkles size={17}/> Generate content</button>}/>
    <section className="hero">
      <div className="studio-art" aria-hidden="true"/>
      <div className="hero-copy">{(active||ai.next_run_at)&&<span className="hero-label"><i/>{active?'Generating drafts':'Recurring generation on'}</span>}
      <h2>{business.name}</h2>
      <p>{ai.next_run_at ? <>Next content batch · {timeLabel(ai.next_run_at,business.timezone)}</> : ai.editable?'Set a cadence in AI settings to keep fresh content in your approval queue.':'Generate a plan whenever you want new drafts. Your account manager sets the regular schedule.'}</p>
      <div className="actions"><button className="hero-button" onClick={()=>go('calendar')}>Open content calendar <ArrowRight size={16}/></button>
        {active&&<button className="hero-button ghost" disabled={stopping} onClick={()=>void stop()}><Square size={14}/> {stopping?'Stopping…':'Stop generating'}</button>}</div></div>
    </section>
    <section className="metrics" aria-label="Publishing metrics">{metrics.map(({title,value,Icon,note,page,tone})=>
      <button className="metric" key={title} onClick={()=>go(page)}><span className={'metric-icon '+tone}><Icon size={18}/></span><ArrowDownRight className="metric-arrow" size={15}/>
        <strong>{value}</strong><span className="metric-label">{title}</span><small>{note}</small></button>)}</section>
    <GettingStarted snap={snap} go={go}/>
    {late.length>0 && <div className="warning"><CircleAlert size={18}/><span>{late.length} {late.length===1?'draft has':'drafts have'} passed {late.length===1?'its':'their'} posting time. Pick a new time, or drag {late.length===1?'it':'them'} to another day on the calendar.</span>
      <button className="text-button" onClick={()=>go('calendar')}>Open calendar</button></div>}
    {!!counts.failed && <div className="warning"><CircleAlert size={18}/><span>{counts.failed} {counts.failed===1?'post needs':'posts need'} attention.</span><button className="text-button" onClick={()=>go('review')}>Open content queue</button></div>}
    <div className="overview-grid">
      <section className="panel"><div className="panel-head"><div><h2>Approval queue</h2><p>Review the latest drafts.</p></div><button className="text-button" onClick={()=>go('review')}>View queue <ArrowRight size={16}/></button></div>
        {recent.length ? <div className="recent-list">{recent.map(post=><button onClick={()=>open(post)} key={post.id} className="recent-item">
          <Creative post={post} businessId={business.id}/><span className="recent-text"><strong>{post.topic}</strong><span>{platformName[post.platform]} · {post.category}</span></span>
          <StatusPill status={post.status}/></button>)}</div>
          : <Empty title="Your queue is clear" body="Generated drafts will appear here for review." action={<button className="button" onClick={plan}>Generate a plan</button>}/>}
      </section>
      <div className="overview-aside"><section className="panel side-panel"><div className="panel-head"><div><h2>Upcoming</h2><p>{business.timezone}</p></div><CalendarDays size={20}/></div>
        {upcoming.length ? upcoming.map(post=><button className="upcoming" key={post.id} onClick={()=>open(post)}>
          <time><strong>{timeLabel(post.scheduled_at,business.timezone,{day:'numeric'})}</strong><small>{timeLabel(post.scheduled_at,business.timezone,{month:'short'})}</small></time>
          <span><strong>{post.topic}</strong><small>{timeLabel(post.scheduled_at,business.timezone,{hour:'numeric',minute:'2-digit'})} · {statusName[post.status]}</small></span>
          <PlatformIcon platform={post.platform}/></button>) : <p className="side-empty">Posts with a future date will appear here.</p>}
      </section>
      <section className="panel accounts-summary"><div><strong>Connected accounts</strong><small>{accounts.filter(account=>account.status==='connected').length} active across your channels</small></div>
        <button className="icon-button" aria-label="Manage social accounts" onClick={()=>go('accounts')}><ArrowRight size={17}/></button></section></div>
    </div>
  </>;
}

/** A draft or approved post whose planned time is already behind us: it won't publish until it gets a new time. */
export function isLate(post:Post) {
  return !!post.scheduled_at && ['draft','awaiting_approval','approved'].includes(post.status) && post.scheduled_at<new Date().toISOString();
}

/** First steps for a new workspace; hides itself once everything is done or the owner dismisses it. */
function GettingStarted({snap,go}:{snap:Snapshot;go:View}) {
  const key='getting-started-hidden-'+snap.business.id;
  const [hidden,setHidden]=useState(()=>localStorage.getItem(key)==='1');
  const connected=snap.accounts.filter(a=>a.status==='connected');
  const steps=[
    {done:connected.length>0,label:'Connect a social account',body:'Choose where approved posts go.',page:'accounts'},
    {done:snap.posts.some(p=>['approved','scheduled','publishing','published'].includes(p.status)),label:'Approve your first post',body:'Check a draft, then approve it.',page:'review'},
    {done:!!snap.business.whatsapp_alerts,label:'Get drafts on WhatsApp',body:'Approve from your phone in one tap.',page:'settings'},
    {done:connected.some(a=>!!a.imported_at),label:'Import your past posts',body:'So new drafts learn from what already worked.',page:'accounts'},
  ];
  const left=steps.filter(s=>!s.done).length;
  if(hidden||!left||!canManage(snap.business))return null;
  return <section className="panel getting-started"><div className="panel-head"><div><h2>Getting started</h2><p>{steps.length-left} of {steps.length} done</p></div>
    <button className="icon-button" aria-label="Hide getting started" onClick={()=>{localStorage.setItem(key,'1');setHidden(true);}}><X size={17}/></button></div>
    <div className="steps">{steps.map(s=><button key={s.label} className={'step'+(s.done?' done':'')} disabled={s.done} onClick={()=>go(s.page)}>
      {s.done?<CheckCircle2 size={19}/>:<Circle size={19}/>}<span><strong>{s.label}</strong><small>{s.body}</small></span>{!s.done&&<ArrowRight size={16}/>}</button>)}</div>
  </section>;
}

export const REJECT_REASONS = ['Wrong or made-up facts','Tone is off','Image doesn\'t fit','Not relevant right now','Too long'];

/** Asks why a draft is being rejected. The reason is kept and shapes future drafts. */
export function RejectReason({busy,submit,cancel}:{busy:boolean;submit:(reason:string)=>void;cancel:()=>void}) {
  const [reason,setReason]=useState('');
  return <div className="reject-box"><strong>Why reject it?</strong><small className="muted">Your reason teaches the next drafts.</small>
    <div className="chips">{REJECT_REASONS.map(r=><button type="button" key={r} className={'chip'+(reason===r?' selected':'')} onClick={()=>setReason(r)}>{r}</button>)}</div>
    <textarea rows={2} maxLength={500} placeholder="Or say it in your own words" value={reason} onChange={e=>setReason(e.target.value)}/>
    <div className="actions"><button type="button" className="button" disabled={busy} onClick={()=>submit(reason)}>Reject</button>
      <button type="button" className="text-button" onClick={cancel}>Cancel</button></div></div>;
}

export function Review({snap,open,refresh,toast}:{snap:Snapshot;open:(post:Post)=>void;refresh:()=>Promise<void>;toast:(m:string)=>void}) {
  const [tab,setTab] = useState('pending');
  const [channel,setChannel] = useState('any');
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [selected,setSelected] = useState<Set<number>>(new Set());
  const [rejecting,setRejecting] = useState<number|'bulk'|null>(null);
  const [older,setOlder] = useState<Post[]>([]),[next,setNext] = useState<number|null|undefined>(undefined);
  const path = root(snap.business.id);
  const tabs = [['pending','Needs review'],['scheduled','Approved & scheduled'],['failed','Failed'],['all','All posts']];
  const states:Record<string,Status[]> = {pending:['awaiting_approval','draft','generating'],scheduled:['approved','scheduled','publishing'],failed:['failed'],all:[]};
  const known = new Set(snap.posts.map(p=>p.id));
  const posts = tab==='all' ? [...snap.posts,...older.filter(p=>!known.has(p.id))] : snap.posts;
  const filtered = posts.filter(p=>(tab==='all' || states[tab].includes(p.status)) && (channel==='any'||p.platform===channel));
  const decidable = filtered.filter(p=>['awaiting_approval','draft'].includes(p.status) && !problems(p).length);
  const chosen = decidable.filter(p=>selected.has(p.id));
  async function run(task:()=>Promise<string>) {
    setBusy(true);setError('');
    try {toast(await task());await refresh();} catch(e){setError(errorMessage(e));}
    finally {setBusy(false);}
  }
  function decide(post:Post,decision:string,reason='') {
    void run(async()=>{await api(path+'/posts/'+post.id+'/'+decision,'POST',{revision:post.revision,reason});setRejecting(null);
      return decision==='approve'?'Post approved.':'Post rejected. Thanks, the next drafts will take that into account.';});
  }
  function bulk(decision:'approve'|'reject',reason='') {
    void run(async()=>{
      const result=await api<{done:{id:number}[];skipped:{id:number;reason:string}[]}>(path+'/posts/bulk','POST',
        {decision,reason,posts:chosen.map(p=>({id:p.id,revision:p.revision}))});
      setSelected(new Set());setRejecting(null);
      const verb=decision==='approve'?'approved':'rejected';
      if(result.skipped.length)setError(result.skipped.map(s=>'#'+s.id+': '+s.reason).join(' '));
      return `${result.done.length} ${result.done.length===1?'post':'posts'} ${verb}.`+(result.skipped.length?` ${result.skipped.length} skipped.`:'');
    });
  }
  async function loadOlder() {
    const before = next ?? Math.min(...posts.map(p=>p.id));
    try {
      const page=await api<{posts:Post[];next:number|null}>(path+'/posts?limit=50&before='+before);
      setOlder(o=>[...o,...page.posts]);setNext(page.next);
    } catch(e){setError(errorMessage(e));}
  }
  function toggle(id:number) {setSelected(s=>{const n=new Set(s);if(n.has(id))n.delete(id);else n.add(id);return n;});}
  const waiting = snap.counts.awaiting_approval ?? 0;
  return <>
    <PageTitle title="Approval queue" body="Review captions, creatives, destinations, and dates before your content goes live."
      actions={snap.business.whatsapp&&snap.business.whatsapp_alerts&&waiting>0?<button className="button" disabled={busy} onClick={()=>void run(async()=>{
        const r=await api<{sandbox:boolean}>(path+'/whatsapp/review','POST');
        return r.sandbox?'Review link created (WhatsApp sandbox: see the admin outbox).':'Review link sent to WhatsApp.';})}>
        <MessageCircle size={16}/> Send {waiting} to WhatsApp</button>:undefined}/>
    <div className="filter-bar"><div className="tabs">{tabs.map(([key,label])=><button key={key} className={tab===key?'selected':''} onClick={()=>{setTab(key);setSelected(new Set());}}>{label}</button>)}</div>
      <select aria-label="Filter by platform" value={channel} onChange={e=>setChannel(e.target.value)}><option value="any">All platforms</option>{Object.entries(platformName).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></div>
    {decidable.length>1&&<div className="bulk-bar">
      <label className="check-label"><input type="checkbox" checked={chosen.length===decidable.length} onChange={e=>setSelected(e.target.checked?new Set(decidable.map(p=>p.id)):new Set())}/>
        {chosen.length?`${chosen.length} selected`:'Select all'}</label>
      {chosen.length>0&&<div className="actions"><button className="primary" disabled={busy} onClick={()=>bulk('approve')}><CheckCircle2 size={16}/> Approve {chosen.length}</button>
        <button className="button" disabled={busy} onClick={()=>setRejecting('bulk')}>Reject {chosen.length}</button></div>}</div>}
    {rejecting==='bulk'&&<RejectReason busy={busy} submit={reason=>bulk('reject',reason)} cancel={()=>setRejecting(null)}/>}
    {error && <div className="error" role="alert">{error}</div>}
    {filtered.length ? <div className="review-grid">{filtered.map(post=><article className={'panel review-card'+(selected.has(post.id)?' selected':'')} key={post.id}>
      <button className="creative-link" aria-label={'Preview '+post.topic} onClick={()=>open(post)}><Creative post={post} businessId={snap.business.id}/></button>
      <div className="review-card-body"><div className="between">
        <span className="actions">{decidable.includes(post)&&decidable.length>1&&<input type="checkbox" aria-label={'Select '+post.topic} checked={selected.has(post.id)} onChange={()=>toggle(post.id)}/>}
          <PlatformLabel platform={post.platform}/></span><StatusPill status={post.status}/></div>
      <h2><button className="title-button" onClick={()=>open(post)}>{post.topic}</button></h2><p>{post.caption}</p>
      <Checks checks={post.creative.checks} compact/>
      {post.error && <p className="error">{post.error}</p>}<small className={isLate(post)?'late':''}><CalendarClock size={15}/>{timeLabel(post.scheduled_at,snap.business.timezone)}{isLate(post)&&' · time passed, pick a new one'}</small>
      {rejecting===post.id ? <RejectReason busy={busy} submit={reason=>decide(post,'reject',reason)} cancel={()=>setRejecting(null)}/> :
      <div className="actions">{states.pending.includes(post.status) && post.status!=='generating' && problems(post).length ?
        <button className="primary" onClick={()=>open(post)}>Open to fix</button>
        : states.pending.includes(post.status) && post.status!=='generating' ?
        <><button className="primary" disabled={busy} onClick={()=>decide(post,'approve')}><CheckCircle2 size={16}/> {post.account_id && post.scheduled_at ? 'Approve & schedule' : 'Approve'}</button>
        <button className="button" disabled={busy} onClick={()=>setRejecting(post.id)}>Reject</button></>
        : <button className="button" onClick={()=>open(post)}>Open post</button>}</div>}</div></article>)}</div>
      : <div className="panel"><Empty title="No posts in this view" body="Change the filter or generate a new content plan."/></div>}
    {tab==='all'&&next!==null&&posts.length>=50&&<div className="center-row"><button className="button" onClick={()=>void loadOlder()}>Load older posts</button></div>}
  </>;
}

/** Statuses that can be moved on the calendar (not published, publishing or rejected). */
const MOVABLE:Status[] = ['draft','awaiting_approval','approved','scheduled','failed'];

export function Calendar({snap,open,plan,refresh,toast}:{snap:Snapshot;open:(p:Post)=>void;plan:()=>void;refresh:()=>Promise<void>;toast:(m:string)=>void}) {
  const zone=snap.business.timezone;
  const today = dateInput(new Date().toISOString(),zone).slice(0,10);
  const [cursor,setCursor]=useState(today.slice(0,7));
  const [view,setView]=useState(()=>window.matchMedia('(max-width: 660px)').matches?'list':'month');
  const [dragging,setDragging]=useState<number|null>(null),[over,setOver]=useState(''),[error,setError]=useState('');
  const [year,month]=cursor.split('-').map(Number);
  const start = new Date(Date.UTC(year,month-1,1));
  const monthLength = new Date(Date.UTC(year,month,0)).getUTCDate();
  const offset=(start.getUTCDay()+6)%7;
  const cellCount=Math.ceil((offset+monthLength)/7)*7;
  const cells=Array.from({length:cellCount},(_,i)=>new Date(Date.UTC(year,month-1,i-offset+1)).toISOString().slice(0,10));
  const groups=useMemo(()=>{
    const map:Record<string,Post[]>={};
    snap.posts.forEach(post=>{
      const stamp=post.published_at || post.scheduled_at;
      if (!stamp) return;
      const key=dateInput(stamp,zone).slice(0,10);
      (map[key]??=[]).push(post);
    });
    return map;
  },[snap.posts,zone]);
  function step(amount:number) {setCursor(new Date(Date.UTC(year,month-1+amount,1)).toISOString().slice(0,7));}
  /** Drop a post on another day: same time of day, new date. Approved posts stay approved. */
  async function move(id:number,day:string) {
    setOver('');setDragging(null);setError('');
    const post=snap.posts.find(p=>p.id===id);
    if(!post?.scheduled_at)return;
    const time=dateInput(post.scheduled_at,zone).slice(11);
    if(dateInput(post.scheduled_at,zone).slice(0,10)===day)return;
    try {
      const when=zonedISO(day+'T'+time,zone);
      await api(root(snap.business.id)+'/posts/'+id+'/reschedule','POST',{revision:post.revision,scheduled_at:when});
      await refresh();toast(`Moved to ${timeLabel(when,zone)}.`);
    } catch(e){setError(errorMessage(e));}
  }
  return <>
    <PageTitle title="Content calendar" body={view==='month'?`Drag a post to another day to move it · ${zone}`:`Times in ${zone}`}
      actions={<button className="primary" onClick={plan}><WandSparkles size={16}/> Generate content</button>}/>
    {error&&<div className="error" role="alert">{error}</div>}
    <section className="panel calendar"><div className="panel-head"><div className="actions">
      <button className="icon-button" aria-label="Previous month" onClick={()=>step(-1)}><ChevronLeft size={18}/></button>
      <h2>{new Intl.DateTimeFormat('en',{timeZone:'UTC',month:'long',year:'numeric'}).format(start)}</h2>
      <button className="icon-button" aria-label="Next month" onClick={()=>step(1)}><ChevronRight size={18}/></button>
      <button className="button small" onClick={()=>setCursor(today.slice(0,7))}>Today</button></div>
      <div className="tabs compact"><button className={view==='month'?'selected':''} onClick={()=>setView('month')}>Month</button>
        <button className={view==='list'?'selected':''} onClick={()=>setView('list')}>List</button></div></div>
      {view==='month' ? <div className="calendar-scroll"><div className="calendar-grid">{['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map(day=><div className="weekday" key={day}>{day}</div>)}
        {cells.map(key=><div key={key} className={'day '+(key.startsWith(cursor)?'':'muted-day')+(over===key?' drop-target':'')}
          onDragOver={e=>{if(dragging!==null&&key>=today){e.preventDefault();setOver(key);}}} onDragLeave={()=>setOver(o=>o===key?'':o)}
          onDrop={e=>{e.preventDefault();const id=Number(e.dataTransfer.getData('text/plain'));if(id)void move(id,key);}}>
          <time className={key===today?'today':''} dateTime={key}>{Number(key.slice(-2))}</time>
          {(groups[key]??[]).map(post=>{const movable=MOVABLE.includes(post.status)&&!post.uncertain&&!!post.scheduled_at;
            return <button className={'event '+post.status+(movable?' movable':'')} key={post.id} onClick={()=>open(post)} title={post.topic+(movable?' (drag to move)':'')}
              draggable={movable} onDragStart={e=>{e.dataTransfer.setData('text/plain',String(post.id));e.dataTransfer.effectAllowed='move';setDragging(post.id);}}
              onDragEnd={()=>{setDragging(null);setOver('');}}>
              <PlatformIcon platform={post.platform}/><span>{post.topic}</span></button>;})}</div>)}</div></div> :
        <div className="calendar-list">{Object.keys(groups).filter(key=>key.startsWith(cursor)).sort().map(key=>
          <section key={key}><h3>{new Intl.DateTimeFormat('en-GB',{timeZone:'UTC',dateStyle:'full'}).format(new Date(key+'T00:00:00Z'))}</h3>
            {groups[key].map(post=><button onClick={()=>open(post)} key={post.id} className="list-item"><PlatformLabel platform={post.platform}/>
              <strong>{post.topic}</strong><StatusPill status={post.status}/></button>)}</section>)}
          {!Object.keys(groups).some(key=>key.startsWith(cursor)) && <Empty title="No calendar entries" body="Generated posts will appear on their proposed publishing dates."/>}</div>}
    </section>
  </>;
}

export function PlanDialog({snap,close,refresh}:{snap:Snapshot;close:()=>void;refresh:()=>Promise<void>}) {
  const [days,setDays]=useState(7),[count,setCount]=useState(5),[busy,setBusy]=useState(false),[error,setError]=useState('');
  // '' sends no theme, so the brand kit's default applies.
  const [theme,setTheme]=useState('');
  const kitTheme=snap.profile.brand_kit.theme??AUTO_THEME;
  const brandDefault={key:'',label:'Brand default',description:`Your brand kit's style: ${themeName(snap.image_themes,kitTheme)}.`};
  return <><h2>Generate a content plan</h2><p>Use your saved business profile to create new topics, captions, and creatives. Every post goes to the approval queue.</p>
    <form className="form-stack" onSubmit={async e=>{e.preventDefault();setError('');setBusy(true);try{
      await api(root(snap.business.id)+'/plan','POST',{days,count,...(theme?{theme}:{})});await refresh();close();
    }catch(err){setError(errorMessage(err));}finally{setBusy(false);}}}>
      <div className="form-grid"><label>Days to plan<input type="number" min="1" max="31" value={days} onChange={e=>setDays(+e.target.value)}/></label>
      <label>Number of drafts<input type="number" min="1" max="14" value={count} onChange={e=>setCount(+e.target.value)}/></label></div>
      <fieldset className="theme-fieldset"><legend>Image theme</legend>
        <small className="muted">The art style for this plan's posters. Text is added by the app, so it stays readable in every style.</small>
        <ThemePicker themes={snap.image_themes} value={theme} onChange={setTheme} extra={[brandDefault]}/></fieldset>
      {error&&<div className="error" role="alert">{error}</div>}<button className="primary" disabled={busy}><WandSparkles size={16}/> {busy?'Queuing…':'Generate drafts'}</button></form></>;
}
