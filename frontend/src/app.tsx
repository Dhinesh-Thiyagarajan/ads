import {Bell, CalendarDays, ChartNoAxesCombined, ChevronDown, CircleHelp, ClipboardCheck, Images, LayoutGrid, Lightbulb, Link2, LogOut, Megaphone, Menu, MessagesSquare, Plus, Settings2, Sparkles, Store, X} from 'lucide-react';
import {useCallback,useEffect,useRef,useState,type FormEvent,type ReactNode} from 'react';
import {ApiError,api,errorMessage,root,showsSection,timeLabel,type Business,type Post,type Profile,type Section,type Snapshot,type Support,type User} from './data';
import {APP_NAME,Brand,Empty} from './common';
import {Calendar,Overview,PlanDialog,Review} from './overview';
import {Accounts,AI,Analytics,Contact,Editor,FormShell,ProfileForm,SettingsPage} from './manage';
import {Ads,Comments,Insights} from './growth';
import {AdminApp} from './admin';
import {BrandMedia} from './library';
import {ReviewLink,reviewToken} from './review';

type NavItem = {key:string;label:string;Icon:typeof LayoutGrid;group:'WORKSPACE'|'MANAGE'};
const nav:NavItem[] = [
  {key:'overview',label:'Overview',Icon:LayoutGrid,group:'WORKSPACE'},{key:'calendar',label:'Content calendar',Icon:CalendarDays,group:'WORKSPACE'},
  {key:'review',label:'Approval queue',Icon:ClipboardCheck,group:'WORKSPACE'},{key:'comments',label:'Comments & messages',Icon:MessagesSquare,group:'WORKSPACE'},
  {key:'ads',label:'Ads',Icon:Megaphone,group:'WORKSPACE'},{key:'analytics',label:'Analytics',Icon:ChartNoAxesCombined,group:'WORKSPACE'},
  {key:'insights',label:'Insights',Icon:Lightbulb,group:'WORKSPACE'},
  {key:'profile',label:'Business profile',Icon:Store,group:'MANAGE'},{key:'library',label:'Brand & media',Icon:Images,group:'MANAGE'},{key:'accounts',label:'Social accounts',Icon:Link2,group:'MANAGE'},
  {key:'ai',label:'AI settings',Icon:Sparkles,group:'MANAGE'},{key:'settings',label:'Settings',Icon:Settings2,group:'MANAGE'}
];
const SECTIONS = new Set<string>(['comments','ads','analytics','insights']);

/** Menu items this person can use in this workspace. */
function visibleNav(business:Business|undefined, aiEditable:boolean) {
  return nav.filter(item=>{
    if(!business)return true;
    if(SECTIONS.has(item.key))return showsSection(business,item.key as Section);
    if(item.key==='ai')return aiEditable;
    return true;
  });
}

function setupToken() {
  const match=location.hash.match(/^#setup=([A-Za-z0-9_-]{20,200})$/);
  return match?match[1]:'';
}

/** Opened from a one-time invite or reset link: choose a password, then go straight in. */
function SetupPassword({token,complete}:{token:string;complete:()=>Promise<void>}) {
  const [info,setInfo]=useState<{email:string;name:string;purpose:'invite'|'reset'}>(),[error,setError]=useState('');
  const [password,setPassword]=useState(''),[again,setAgain]=useState(''),[busy,setBusy]=useState(false);
  useEffect(()=>{void api<typeof info>('/api/auth/link','POST',{token}).then(setInfo).catch(e=>setError(errorMessage(e)));},[token]);
  async function submit(e:FormEvent) {
    e.preventDefault();
    if(password!==again){setError('The two passwords don\'t match.');return;}
    setBusy(true);setError('');
    try{const done=await api<{needs_login?:boolean}>('/api/auth/setup','POST',{token,password});history.replaceState(null,'','/');
      if(done.needs_login){location.reload();return;}await complete();}
    catch(err){setError(errorMessage(err));}finally{setBusy(false);}
  }
  return <div className="auth-layout"><section className="auth-feature"><div className="studio-art" aria-hidden="true"/><Brand/>
    <div className="auth-feature-content"><h1>{info?.purpose==='reset'?'Choose a new password.':'Welcome aboard.'}</h1>
    <p>Your content is drafted for you. You approve it, and it posts on schedule.</p></div></section>
    <main className="auth-main"><form className="form-stack auth-form" onSubmit={submit}>
      <h2>{info?.purpose==='reset'?'Reset your password':'Set your password'}</h2>
      {info?<p>{info.name}, signing in as <strong>{info.email}</strong>. Use at least 12 characters.</p>:!error&&<p>Checking your link…</p>}
      {info&&<><label>New password<input type="password" autoComplete="new-password" required minLength={12} value={password} onChange={e=>setPassword(e.target.value)}/></label>
        <label>Repeat password<input type="password" autoComplete="new-password" required minLength={12} value={again} onChange={e=>setAgain(e.target.value)}/></label></>}
      {error&&<div className="error" role="alert">{error}</div>}
      {info&&<button className="primary" disabled={busy}>{busy?'Please wait…':'Save password and continue'}</button>}
      <button className="text-button" type="button" onClick={()=>{history.replaceState(null,'','/');location.reload();}}>Go to sign in</button>
    </form></main></div>;
}

function Auth({complete}:{complete:()=>Promise<void>}) {
  const [register,setRegister]=useState(false),[name,setName]=useState(''),[email,setEmail]=useState(''),[password,setPassword]=useState('');
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[open,setOpen]=useState(false);
  const [needsCode,setNeedsCode]=useState(false),[code,setCode]=useState('');
  const [demos,setDemos]=useState<{label:string;email:string;password:string}[]>([]);
  useEffect(()=>{void api<{registration:boolean}>('/api/health').then(h=>setOpen(h.registration)).catch(()=>undefined);
    void api<typeof demos>('/api/demo-logins').then(setDemos).catch(()=>undefined);},[]);
  async function submit(e:FormEvent) {
    e.preventDefault();setBusy(true);setError('');
    try{await api('/api/auth/'+(register?'register':'login'),'POST',register?{name,email,password}:{email,password,...(needsCode?{code}:{})});await complete();}
    catch(err){if(err instanceof ApiError&&err.data.needs_code){setNeedsCode(true);setCode('');}setError(errorMessage(err));}finally{setBusy(false);}
  }
  return <div className="auth-layout"><section className="auth-feature"><div className="studio-art" aria-hidden="true"/><Brand/>
    <div className="auth-feature-content"><h1>Plan your social content.</h1>
    <p>Turn your business profile into a steady stream of social content. Review every draft before it goes live.</p></div></section>
    <main className="auth-main"><form className="form-stack auth-form" onSubmit={submit}><h2>{register?'Create your account':`Sign in to ${APP_NAME}`}</h2>
      <p>{register?'Set up your workspace for planning and approving social content.':'Open your content workspace.'}</p>
      {register&&<label>Name<input autoComplete="name" required value={name} onChange={e=>setName(e.target.value)}/></label>}
      <label>Email address<input autoComplete="email" type="email" required value={email} onChange={e=>setEmail(e.target.value)}/></label>
      <label>Password<input type="password" autoComplete={register?'new-password':'current-password'} required minLength={register?12:1}
        value={password} onChange={e=>setPassword(e.target.value)}/></label>
      {needsCode&&!register&&<label>Code from your authenticator app<input inputMode="numeric" autoComplete="one-time-code" autoFocus required maxLength={7}
        value={code} onChange={e=>setCode(e.target.value)}/></label>}
      {error&&<div className="error" role="alert">{error}</div>}
      <button className="primary" disabled={busy}>{busy?'Please wait…':register?'Create account':'Sign in'}</button>
      {open?<button className="text-button" type="button" onClick={()=>{setRegister(!register);setError('');}}>{register?'Back to sign in':'Create an account'}</button>
        :<small className="muted">Forgot your password or need access? Ask your account manager for a sign-in link.</small>}
      {!register&&demos.length>0&&<div className="demo-logins"><strong>Demo accounts (this computer only)</strong>
        {demos.map(d=><div className="demo-login" key={d.email}><div><b>{d.label}</b><small>{d.email}</small><small>Password: <code>{d.password}</code></small></div>
          <button type="button" className="button small" onClick={()=>{setEmail(d.email);setPassword(d.password);setError('');}}>Use</button></div>)}</div>}
      <small className="legal-links"><a href="/privacy">Privacy policy</a> · <a href="/terms">Terms of service</a></small>
    </form></main></div>;
}

function Modal({children,close,title,wide=false}:{children:ReactNode;close:()=>void;title:string;wide?:boolean}){
  const ref=useRef<HTMLDialogElement>(null);
  useEffect(()=>{const dialog=ref.current;dialog?.showModal();return ()=>dialog?.close();},[]);
  return <dialog className={wide?'dialog wide':'dialog'} ref={ref} aria-label={title} onCancel={e=>{e.preventDefault();close();}}
    onClick={e=>{if(e.target===e.currentTarget)close();}}>
    <div className="dialog-inner"><button className="icon-button dialog-close" aria-label="Close dialog" onClick={close}><X size={20}/></button>{children}</div>
  </dialog>;
}

export function App(){
  const params=new URLSearchParams(location.search);
  const [user,setUser]=useState<User|null>(),[businesses,setBusinesses]=useState<Business[]>([]);
  const [businessId,setBusinessId]=useState(Number(params.get('business')||localStorage.getItem('postroom-business')));
  const [page,setPage]=useState(nav.some(n=>n.key===params.get('view'))?params.get('view')!:'overview');
  const [snap,setSnap]=useState<Snapshot>(),[loadingError,setLoadingError]=useState('');
  const [onboard,setOnboard]=useState(false),[mobile,setMobile]=useState(false),[notification,setNotification]=useState(false);
  const [showPlan,setShowPlan]=useState(false),[showHelp,setShowHelp]=useState(false),[post,setPost]=useState<Post>();
  const [toast,setToast]=useState(''),[selfServe,setSelfServe]=useState(false),[token]=useState(setupToken),[review]=useState(reviewToken);
  const [support,setSupport]=useState<Support>({name:'',phone:'',email:''});
  const me=useCallback(async()=>{
    const data=await api<{user:User;businesses:Business[];self_serve:boolean;support:Support}>('/api/me');
    setUser(data.user);setBusinesses(data.businesses);setSelfServe(data.self_serve);setSupport(data.support);
    setBusinessId(current=>data.businesses.some(b=>b.id===current)?current:data.businesses[0]?.id??0);
  },[]);
  const refresh=useCallback(async()=>{
    if (!businessId)return;
    const data=await api<Snapshot>(root(businessId));setSnap(data);setLoadingError('');
    setBusinesses(current=>current.map(b=>b.id===data.business.id?data.business:b));
  },[businessId]);
  useEffect(()=>{void me().catch(()=>setUser(null));},[me]);
  useEffect(()=>{
    if(!user||user.is_admin||!businessId)return;
    localStorage.setItem('postroom-business',String(businessId));
    let active=true;
    const fetch=()=>{if(document.hidden)return;void refresh().catch(e=>{if(active)setLoadingError(errorMessage(e));});};
    fetch();
    const timer=window.setInterval(fetch,5000);
    document.addEventListener('visibilitychange',fetch);
    return()=>{active=false;window.clearInterval(timer);document.removeEventListener('visibilitychange',fetch);};
  },[user,businessId,refresh]);
  useEffect(()=>{if(!toast)return;const timer=setTimeout(()=>setToast(''),4500);return()=>clearTimeout(timer);},[toast]);
  function go(view:string,id=businessId){
    setPage(view);setMobile(false);setOnboard(false);setPost(undefined);setNotification(false);
    history.replaceState(null,'','/?view='+view+(id?'&business='+id:''));
    window.scrollTo({top:0});
  }
  async function create(profile:Profile,frequency:string,assets:{logo?:File;reference?:File}){
    const b=await api<Business>('/api/businesses?frequency='+encodeURIComponent(frequency),'POST',profile);
    let message='Business created.';
    for (const [kind,file] of Object.entries(assets)) {
      if(!file)continue;
      const form=new FormData();form.set('file',file);
      try{await api(root(b.id)+'/media/'+kind,'POST',form);}
      catch(e){message='Business created. '+errorMessage(e)+' You can retry in Business profile.';}
    }
    await me();setBusinessId(b.id);go('overview',b.id);setToast(message);
  }
  if(review)return <ReviewLink token={review}/>;
  if(token)return <SetupPassword token={token} complete={async()=>{await me();location.hash='';location.reload();}}/>;
  if(user===undefined)return <div className="launch"><Brand/><p>Opening workspace…</p></div>;
  if(!user)return <Auth complete={me}/>;
  async function signOut(){
    try{await api('/api/auth/logout','POST');setSnap(undefined);setUser(null);setBusinesses([]);setBusinessId(0);history.replaceState(null,'','/');}
    catch(e){setToast(errorMessage(e));}
  }
  // Account managers get their own app; the client workspace below is only for clients.
  if(user.is_admin)return <AdminApp user={user} signOut={signOut}/>;
  const displayed=snap?.business.id===businessId?snap:undefined;
  const unread=displayed?.notifications.filter(n=>!n.read_at).length??0;
  const canAdd=selfServe;
  const showOnboarding=onboard||(!businesses.length&&canAdd);
  const waiting=!showOnboarding&&!businesses.length;
  const items=visibleNav(displayed?.business,!!displayed?.ai.editable);
  // A page the plan no longer includes (for example after a change of plan) falls back to the overview.
  const current=!displayed||items.some(i=>i.key===page)?page:'overview';
  const currentLabel=nav.find(n=>n.key===current)?.label;
  const accountInitials=user.name.split(/\s+/).slice(0,2).map(piece=>piece[0]).join('').toUpperCase();
  return <div className="layout">
    {mobile&&<button className="mobile-scrim" aria-label="Close navigation" onClick={()=>setMobile(false)}/>}
    <aside className={'sidebar '+(mobile?'mobile-open':'')}>
      <button className="brand-button" onClick={()=>go('overview')} aria-label={`${APP_NAME} overview`}><Brand/></button>
      {(businesses.length>1||canAdd)&&<div className="workspace-select"><span className="workspace-mark"><Store size={17}/></span><label>
        <span>Workspace</span><select aria-label="Switch business" value={showOnboarding?'new':businessId} onChange={e=>{
        if(e.target.value==='new'){setOnboard(true);setMobile(false);}else{const id=Number(e.target.value);setBusinessId(id);go('overview',id);}
      }}>{businesses.map(b=><option key={b.id} value={b.id}>{b.name}{b.status==='suspended'?' (paused)':''}</option>)}{canAdd&&<option value="new">Add a business</option>}</select></label><ChevronDown size={15}/></div>}
      <nav aria-label="Workspace navigation">
        {items.map(({key,label,Icon,group},i)=><div key={key}>{(i===0||items[i-1].group!==group)&&<span className="nav-label">{group}</span>}
        <button className={'nav-link '+(current===key&&!showOnboarding?'active':'')} aria-current={current===key&&!showOnboarding?'page':undefined}
          disabled={!businesses.length} onClick={()=>go(key)}><Icon size={19}/>{label}
          {key==='review'&&!!displayed?.counts.awaiting_approval&&<b>{displayed.counts.awaiting_approval}</b>}
          {key==='comments'&&!!displayed?.badges.comments&&<b>{displayed.badges.comments}</b>}
          {key==='ads'&&!!displayed?.badges.ads&&<b>{displayed.badges.ads}</b>}</button></div>)}
      </nav>
      <div className="sidebar-footer"><button className="nav-link" onClick={()=>setShowHelp(true)}><CircleHelp size={19}/> Workspace help</button>
        <div className="user-card"><span className="avatar">{accountInitials}</span><div><strong>{user.name}</strong><small>{displayed?.business.role==='editor'?'Editor':'Owner'}</small></div>
        <button className="icon-button" aria-label="Sign out" onClick={()=>void signOut()}><LogOut size={17}/></button></div></div>
    </aside>
    <div className="main-area">
      <header className="topbar"><div className="breadcrumb"><button className="icon-button mobile-menu" aria-label="Open navigation" onClick={()=>setMobile(true)}><Menu size={22}/></button>
        <div className="mobile-brand"><Brand/></div><span>{displayed?.business.name??'Workspace'}</span><b>/</b><strong>{showOnboarding?'New business':currentLabel}</strong></div>
        <div className="top-actions">
          {displayed&&<><button className="icon-button notification-trigger" aria-label="Notifications" aria-expanded={notification}
            onClick={()=>setNotification(!notification)}><Bell size={20}/>{unread>0&&<i/>}</button>
            {canAdd&&<button className="button small add-business" onClick={()=>{setOnboard(true);setNotification(false);}}><Plus size={16}/> Add business</button>}</>}
          {notification&&displayed&&<div className="notification-menu panel"><div className="between"><h2>Notifications</h2>
            <button className="text-button" onClick={async()=>{
              try{await api(root(businessId)+'/notifications/read','POST');await refresh();}catch(e){setToast(errorMessage(e));}
            }}>Mark all read</button></div>
            {displayed.notifications.length?displayed.notifications.map(notice=><div className={'notice '+(notice.read_at?'':'unread')} key={notice.id}>
              <span>{notice.message}</span><small>{timeLabel(notice.created_at,displayed.business.timezone)}</small></div>):<p>No notifications yet.</p>}</div>}
        </div>
      </header>
      <main className="workspace" id="main">
        {waiting?<div className="panel"><Empty title="Your workspace is being set up" body="Your account manager is preparing it. Check back soon, or contact them if this takes long."/></div>:
        showOnboarding?<FormShell><ProfileForm key="onboarding" onSave={create} cancel={businesses.length?()=>setOnboard(false):undefined}/></FormShell>:
        !displayed?<div className="panel padded">{loadingError||'Loading workspace…'}</div>:<>
          {loadingError&&<div className="error">{loadingError}</div>}
          {displayed.jobs.find(job=>job.state==='running'||job.state==='queued')&&<div className="job-banner" role="status"><Sparkles size={17}/> Content generation is in progress. Drafts appear here when ready.</div>}
          {displayed.jobs[0]?.state==='failed'&&<div className="warning">{displayed.jobs[0].error}</div>}
          {current==='overview'&&<Overview snap={displayed} go={go} open={setPost} plan={()=>setShowPlan(true)} refresh={refresh}/>}
          {current==='calendar'&&<Calendar snap={displayed} open={setPost} plan={()=>setShowPlan(true)} refresh={refresh} toast={setToast}/>}
          {current==='review'&&<Review snap={displayed} open={setPost} refresh={refresh} toast={setToast}/>}
          {current==='library'&&<BrandMedia key={businessId} snap={displayed} refresh={refresh}/>}
          {current==='profile'&&<FormShell><ProfileForm key={businessId} initial={displayed.profile.details} snapshot={displayed} refresh={refresh}
            onSave={async(profile)=>{await api(root(businessId)+'/profile','PUT',profile);await refresh();}}/></FormShell>}
          {current==='accounts'&&<Accounts key={businessId} snap={displayed} refresh={refresh}/>}
          {current==='ai'&&<FormShell><AI key={businessId} snap={displayed} refresh={refresh}/></FormShell>}
          {current==='settings'&&<FormShell><SettingsPage key={businessId} business={displayed.business} refresh={refresh} manager={displayed.ai.editable} support={support} user={user} whatsappLive={displayed.whatsapp_configured}/></FormShell>}
          {current==='analytics'&&<Analytics key={businessId} snap={displayed}/>}
          {current==='comments'&&<Comments key={businessId} snap={displayed} refresh={refresh}/>}
          {current==='ads'&&<Ads key={businessId} snap={displayed} refresh={refresh}/>}
          {current==='insights'&&<Insights key={businessId} snap={displayed}/>}
        </>}
      </main>
    </div>
    {displayed&&showPlan&&<Modal title="Generate a content plan" close={()=>setShowPlan(false)}><PlanDialog snap={displayed}
      close={()=>{setShowPlan(false);setToast('Content plan queued.');}} refresh={refresh}/></Modal>}
    {displayed&&post&&<Modal title="Post editor" wide close={()=>setPost(undefined)}><Editor key={post.id} initial={post}
      snap={displayed} close={()=>setPost(undefined)} refresh={refresh}/></Modal>}
    {showHelp&&<Modal title="Workspace help" close={()=>setShowHelp(false)}><h2>Workspace help</h2><ol className="instructions">
      <li>Set up a business profile with your services, audience, and brand voice.</li><li>New drafts arrive on your schedule. You can also generate a plan from the Overview.</li>
      <li>Review drafts in the approval queue. Check the creative, destination and publishing time.</li>
      <li>Connect your accounts and approve each post before it enters the publishing queue.</li>
      <li>Comments and direct messages are sorted into categories. Praise and simple doubts are answered automatically; the rest wait for you.</li>
      <li>Turn on WhatsApp in Settings to approve new drafts from your phone in one tap.</li>
      <li>Promote approved posts from Ads. Nothing spends money until the owner approves it within the monthly cap.</li>
      <li>Insights shows your best posts and the guidance learned from them, which shapes every new draft.</li></ol>
      {!selfServe&&<><h3>Need a change?</h3><p>Your plan, features, schedule and team are managed by your account manager.</p><Contact support={support}/></>}</Modal>}
    {toast&&<div className="toast" role="status">{toast}<button className="icon-button" aria-label="Dismiss notification" onClick={()=>setToast('')}><X size={16}/></button></div>}
  </div>;
}
