import {AlertTriangle, Archive, ArrowLeft, Building2, KeyRound, Lightbulb, LogOut, Menu, Palette, Plus, RotateCcw, Save, ShieldCheck, Trash2} from 'lucide-react';
import {useCallback,useEffect,useState,type FormEvent,type ReactNode} from 'react';
import {api,errorMessage,packName,packSections,root,sectionName,timeLabel,type GrowthSettings,type ImageTheme,type Pack,type Section,type Snapshot,type User} from './data';
import {Brand,CopyLink,Empty,PageTitle} from './common';
import {AI,FormShell,ProfileForm} from './manage';
import {RefinementFields,ReplyFields,SettingsForm} from './growth';
import {BrandMedia} from './library';
import {TwoFactor} from './security';

type Member = {id:number;name:string;email:string;role:string;active:boolean};
export type Client = {
  id:number;name:string;pack:Pack;status:'active'|'suspended';timezone:string;created_at:string;hidden_sections:Section[];
  awaiting_approval:number;oldest_waiting:string|null;scheduled:number;failed:number;published_30d:number;comments_waiting:number;
  last_job:string|null;last_job_error:string|null;learned_at:string|null;learning_every_posts:number;members:Member[];
};
type Link = {url:string;purpose:'invite'|'reset';expires_at:string};
const STALE_DAYS = 2;
const plural = (n:number,word:string)=>`${n} ${word}${n===1?'':'s'}`;

function inviteNote(link:Link, who:string) {
  return link.purpose==='invite'
    ? `Send this one-time link to ${who} (for example on WhatsApp). It lets them set a password and expires in 7 days.`
    : `Password reset link for ${who}. It works once and expires in 24 hours.`;
}

function Feedback({error,success}:{error?:string;success?:string}) {
  return error ? <div className="error" role="alert">{error}</div> : success ? <div className="success" role="status">{success}</div> : null;
}

function useRun(){
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[success,setSuccess]=useState('');
  const run=async(task:()=>Promise<void>,message='')=>{
    setBusy(true);setError('');setSuccess('');
    try{await task();setSuccess(message);}catch(e){setError(errorMessage(e));}finally{setBusy(false);}
  };
  return {busy,error,success,run};
}

const stale=(c:Client)=>!!c.oldest_waiting&&Date.now()-Date.parse(c.oldest_waiting)>STALE_DAYS*864e5;

function Stats({c}:{c:Client}) {
  return <div className="client-stats">
    <span className={stale(c)?'attention':''}><strong>{c.awaiting_approval}</strong> awaiting approval{stale(c)&&<><AlertTriangle size={13}/> oldest {timeLabel(c.oldest_waiting,c.timezone,{day:'numeric',month:'short'})}</>}</span>
    <span><strong>{c.scheduled}</strong> scheduled</span><span><strong>{c.published_30d}</strong> published in 30 days</span>
    <span className={c.comments_waiting?'attention':''}>{plural(c.comments_waiting,'comment')} waiting</span>
    {!!c.failed&&<span className="attention">{plural(c.failed,'failed post')}</span>}
    {c.last_job==='failed'&&<span className="attention" title={c.last_job_error??''}>Last generation failed</span>}
  </div>;
}

/** The admin side: every client, and everything about how each one is set up. Clients never see this. */
export function AdminApp({user,signOut}:{user:User;signOut:()=>Promise<void>}) {
  const [clients,setClients]=useState<Client[]>(),[error,setError]=useState('');
  const [selected,setSelected]=useState<number>(Number(new URLSearchParams(location.search).get('client'))||0);
  const [mobile,setMobile]=useState(false),[security,setSecurity]=useState(false),[themesPage,setThemesPage]=useState(false);
  const load=useCallback(async()=>{setClients((await api<{clients:Client[]}>('/api/admin/clients')).clients);},[]);
  useEffect(()=>{void load().catch(e=>setError(errorMessage(e)));const timer=setInterval(()=>void load().catch(()=>undefined),15000);return()=>clearInterval(timer);},[load]);
  function open(id:number){setSelected(id);setSecurity(false);setThemesPage(false);setMobile(false);history.replaceState(null,'',id?'/?client='+id:'/');window.scrollTo({top:0});}
  const client=clients?.find(c=>c.id===selected);
  const initials=user.name.split(/\s+/).slice(0,2).map(piece=>piece[0]).join('').toUpperCase();
  return <div className="layout admin-layout">
    {mobile&&<button className="mobile-scrim" aria-label="Close navigation" onClick={()=>setMobile(false)}/>}
    <aside className={'sidebar '+(mobile?'mobile-open':'')}>
      <button className="brand-button" onClick={()=>open(0)} aria-label="All clients"><Brand/></button>
      <span className="admin-badge">Admin</span>
      <nav aria-label="Clients">
        <span className="nav-label">ACCOUNT MANAGER</span>
        <button className={'nav-link '+(!selected&&!security&&!themesPage?'active':'')} aria-current={!selected&&!security&&!themesPage?'page':undefined} onClick={()=>open(0)}><Building2 size={19}/>All clients</button>
        <button className={'nav-link '+(security?'active':'')} onClick={()=>{open(0);setSecurity(true);}}><ShieldCheck size={19}/>Sign-in security
          {!user.totp_enabled&&<i className="client-flag" title="Two-step sign-in is off"/>}</button>
        <button className={'nav-link '+(themesPage?'active':'')} aria-current={themesPage?'page':undefined} onClick={()=>{open(0);setThemesPage(true);}}><Palette size={19}/>Image themes</button>
        <span className="nav-label">CLIENTS</span>
        {clients?.map(c=><button key={c.id} className={'nav-link client-link '+(selected===c.id?'active':'')} aria-current={selected===c.id?'page':undefined} onClick={()=>open(c.id)}>
          <span className="client-name">{c.name}</span><small className={'pack-tag '+c.pack}>{packName[c.pack]}</small>
          {(stale(c)||!!c.failed||c.status==='suspended')&&<i className="client-flag" title="Needs attention"/>}</button>)}
      </nav>
      <div className="sidebar-footer"><div className="user-card"><span className="avatar">{initials}</span><div><strong>{user.name}</strong><small>Account manager</small></div>
        <button className="icon-button" aria-label="Sign out" onClick={()=>void signOut()}><LogOut size={17}/></button></div></div>
    </aside>
    <div className="main-area">
      <header className="topbar"><div className="breadcrumb"><button className="icon-button mobile-menu" aria-label="Open navigation" onClick={()=>setMobile(true)}><Menu size={22}/></button>
        <div className="mobile-brand"><Brand/></div><span>Admin</span><b>/</b><strong>{client?client.name:themesPage?'Image themes':security?'Sign-in security':'All clients'}</strong></div></header>
      <main className="workspace" id="main">
        {error&&<div className="error" role="alert">{error}</div>}
        {security?<div className="reading-width"><PageTitle title="Sign-in security" body="Your account can open every client, so protect it with a second step."/><TwoFactor user={user}/></div>
          :themesPage?<ThemesAdmin/>
          :!clients?<div className="panel padded">Loading clients…</div>
          :client?<ClientAdmin key={client.id} client={client} reload={load} back={()=>open(0)}/>
          :<ClientList clients={clients} reload={load} open={open}/>}
      </main>
    </div>
  </div>;
}

function ClientList({clients,reload,open}:{clients:Client[];reload:()=>Promise<void>;open:(id:number)=>void}) {
  const [adding,setAdding]=useState(false),[form,setForm]=useState({company:'',owner_name:'',owner_email:'',pack:'basic' as Pack});
  const [link,setLink]=useState<{who:string;link:Link}>();
  const {busy,error,run}=useRun();
  function create(e:FormEvent){
    e.preventDefault();
    void run(async()=>{
      const made=await api<{client:Client;link:Link|null}>('/api/admin/clients','POST',form);
      if(made.link)setLink({who:form.owner_name,link:made.link});
      setForm({company:'',owner_name:'',owner_email:'',pack:'basic'});setAdding(false);await reload();
    });
  }
  const attention=clients.filter(c=>stale(c)||c.failed||c.comments_waiting||c.last_job==='failed').length;
  return <><PageTitle title="All clients" body={`${plural(clients.length,'client')}${attention?`, ${attention} with something to look at`:''}. Choose one to manage its plan, features, AI and team.`}
    actions={<button className="primary" onClick={()=>setAdding(!adding)}><Plus size={16}/> New client</button>}/>
    <Feedback error={error}/>
    {adding&&<form className="panel padded form-stack" onSubmit={create}><h2>New client</h2><div className="form-grid">
      <label>Company name<input required minLength={2} maxLength={120} value={form.company} onChange={e=>setForm({...form,company:e.target.value})}/></label>
      <label>Plan<select value={form.pack} onChange={e=>setForm({...form,pack:e.target.value as Pack})}>
        <option value="basic">Basic: generate, approve, auto-post, comment replies</option><option value="max">Max: also ads, analytics and insights</option></select></label>
      <label>Owner name<input required maxLength={120} value={form.owner_name} onChange={e=>setForm({...form,owner_name:e.target.value})}/></label>
      <label>Owner email<input required type="email" value={form.owner_email} onChange={e=>setForm({...form,owner_email:e.target.value})}/></label></div>
      <small className="muted">You get a one-time link to send the owner. Then fill in the business profile and set the AI and schedule on the client's page.</small>
      <div className="actions"><button className="primary" disabled={busy}>Create client</button><button type="button" className="button" onClick={()=>setAdding(false)}>Cancel</button></div></form>}
    {link&&<div className="panel padded section-gap form-stack"><CopyLink url={link.link.url} note={inviteNote(link.link,link.who)}/>
      <button className="text-button" onClick={()=>setLink(undefined)}>Done</button></div>}
    {!clients.length?<div className="panel"><Empty title="No clients yet" body="Create the first client to send them a sign-in link."/></div>:
    <div className="client-list section-gap">{clients.map(c=><button className={'panel padded client-card'+(c.status==='suspended'?' paused':'')} key={c.id} onClick={()=>open(c.id)}>
      <div className="between"><div><h2>{c.name}</h2><small className="muted">{packName[c.pack]} plan · client since {timeLabel(c.created_at,c.timezone,{day:'numeric',month:'short',year:'numeric'})}
        {c.status==='suspended'&&' · paused'}</small></div><span className="text-button">Manage →</span></div>
      <Stats c={c}/></button>)}</div>}
    <Outbox/>
  </>;
}

type OutboxRow = {id:number;business:string;recipient:string;body:string;state:'queued'|'sending'|'sent'|'sandbox'|'failed';attempts:number;error:string|null;created_at:string};

/** WhatsApp messages to clients. Without WhatsApp credentials they stay here as a sandbox, links included, for testing. */
function Outbox() {
  const [rows,setRows]=useState<OutboxRow[]>([]),[open,setOpen]=useState(false);
  useEffect(()=>{if(open)void api<OutboxRow[]>('/api/admin/outbox').then(setRows).catch(()=>undefined);},[open]);
  return <details className="panel padded section-gap outbox" onToggle={e=>setOpen((e.target as HTMLDetailsElement).open)}>
    <summary><strong>WhatsApp messages</strong> <small className="muted">to clients, newest first</small></summary>
    {rows.length?rows.map(r=><div className="outbox-row" key={r.id}><div><strong>{r.business}</strong><small>{r.recipient} · {timeLabel(r.created_at,'Asia/Kolkata')}
      {r.attempts>1?` · ${r.attempts} tries`:''}</small><p>{linkify(r.body)}</p>{r.error&&<small className="error-text">{r.error}</small>}</div>
      <span className={'pill '+({sent:'published',sandbox:'draft-neutral',failed:'failed',queued:'scheduled',sending:'publishing'}[r.state])}><i/>{r.state==='sandbox'?'Sandbox (not sent)':r.state}</span></div>)
      :<p className="muted">No messages yet.</p>}
  </details>;
}

function linkify(text:string) {
  return text.split(/(https?:\/\/\S+)/).map((part,i)=>part.startsWith('http')?<a key={i} href={part} target="_blank" rel="noreferrer">open link</a>:part);
}

const TABS = [['plan','Plan & features'],['ai','AI & schedule'],['replies','Replies & refinement'],['profile','Business profile'],['brand','Brand & media'],['team','Team & sign-in']] as const;
type Tab = typeof TABS[number][0];

function ClientAdmin({client,reload,back}:{client:Client;reload:()=>Promise<void>;back:()=>void}) {
  const [tab,setTab]=useState<Tab>('plan'),[snap,setSnap]=useState<Snapshot>(),[error,setError]=useState('');
  const refresh=useCallback(async()=>{setSnap(await api<Snapshot>(root(client.id)));await reload();},[client.id,reload]);
  useEffect(()=>{void api<Snapshot>(root(client.id)).then(setSnap).catch(e=>setError(errorMessage(e)));},[client.id]);
  return <><button className="text-button back-link" onClick={back}><ArrowLeft size={15}/> All clients</button>
    <PageTitle title={client.name} body={`${packName[client.pack]} plan${client.status==='suspended'?' · paused':''}. Everything here is set by you; the client only sees the result.`}/>
    <Stats c={client}/>
    <div className="tabs" role="tablist">{TABS.map(([key,label])=><button key={key} role="tab" aria-selected={tab===key} className={tab===key?'active':''} onClick={()=>setTab(key)}>{label}</button>)}</div>
    <Feedback error={error}/>
    {tab==='plan'&&<PlanTab client={client} reload={reload}/>}
    {tab==='team'&&<TeamTab client={client} reload={reload}/>}
    {tab==='replies'&&<RepliesTab client={client}/>}
    {(tab==='ai'||tab==='profile'||tab==='brand')&&!snap&&<div className="panel padded">Loading…</div>}
    {tab==='brand'&&snap&&<BrandMedia key={client.id} snap={snap} refresh={refresh}/>}
    {tab==='ai'&&snap&&<FormShell><AI key={client.id} snap={snap} refresh={refresh}/></FormShell>}
    {tab==='profile'&&snap&&<FormShell><ProfileForm key={client.id} initial={snap.profile.details} snapshot={snap} refresh={refresh}
      onSave={async profile=>{await api(root(client.id)+'/profile','PUT',profile);await refresh();}}/></FormShell>}
  </>;
}

function PlanTab({client,reload}:{client:Client;reload:()=>Promise<void>}) {
  const [hidden,setHidden]=useState<Section[]>(client.hidden_sections);
  const {busy,error,success,run}=useRun();
  const update=(change:Partial<Pick<Client,'pack'|'status'>>,message:string)=>void run(async()=>{await api('/api/admin/clients/'+client.id,'PUT',change);await reload();},message);
  const included=packSections[client.pack];
  return <div className="form-stack">
    <Feedback error={error} success={success}/>
    <section className="panel padded form-stack"><h2>Plan</h2><div className="form-grid">
      <label>Plan<select value={client.pack} disabled={busy} onChange={e=>update({pack:e.target.value as Pack},'Plan changed.')}>
        <option value="basic">Basic: generate, approve, auto-post, comment replies</option><option value="max">Max: also ads, analytics and insights</option></select></label>
      <label>Status<select value={client.status} disabled={busy} onChange={e=>update({status:e.target.value as Client['status']},'Status changed.')}>
        <option value="active">Active</option><option value="suspended">Paused: no generation, posting or replies; the client can't sign in to this workspace</option></select></label></div></section>
    <form className="panel padded form-stack section-gap" onSubmit={e=>{e.preventDefault();void run(async()=>{
      await api(root(client.id)+'/sections','PUT',{hidden});await reload();},'Features updated.');}}>
      <h2>Features the client sees</h2>
      <p className="muted">Overview, calendar, approvals, business profile, social accounts and settings are always on. Turning a feature off hides it from the client and silences its routine alerts.
        Safety work keeps running: ad budgets stay enforced, and registration leads and complaints still alert the client.</p>
      <div className="feature-list">{(['comments','ads','analytics','insights'] as Section[]).map(key=>{
        const inPlan=included.includes(key);
        return <label className={'check-label feature'+(inPlan?'':' off')} key={key}><input type="checkbox" disabled={!inPlan} checked={inPlan&&!hidden.includes(key)}
          onChange={e=>setHidden(e.target.checked?hidden.filter(h=>h!==key):[...hidden,key])}/>{sectionName[key]}{!inPlan&&<small>Max plan only</small>}</label>;})}</div>
      <button className="button" disabled={busy}>Save features</button></form>
  </div>;
}

function RepliesTab({client}:{client:Client}) {
  const [data,setData]=useState<{settings:GrowthSettings}>(),[error,setError]=useState('');
  const [guidance,setGuidance]=useState<string>(),[active,setActive]=useState('');
  const {busy,error:actionError,success,run}=useRun();
  const path=root(client.id);
  const load=useCallback(async()=>{
    setData(await api(path+'/growth'));
    const insights=await api<{versions:{active:boolean;guidance:string}[]}>(path+'/insights');
    setActive(insights.versions.find(v=>v.active)?.guidance??'');
  },[path]);
  useEffect(()=>{void load().catch(e=>setError(errorMessage(e)));},[load]);
  if(!data)return <div className="panel padded">{error||'Loading…'}</div>;
  return <div className="form-stack">
    <Feedback error={error||actionError} success={success}/>
    <section className="panel padded form-stack"><h2>Automatic comment replies</h2>
      <SettingsForm bid={client.id} settings={data.settings} owner refresh={load}>{(value,set)=><ReplyFields value={value} set={set}/>}</SettingsForm></section>
    <section className="panel padded form-stack section-gap"><h2>Refinement</h2>
      <p className="muted">The guidance is refined from the client's published posts once they are 3 days old. About one new post in five tries something different, and a post type is only used less after 5 posts, never dropped.</p>
      <SettingsForm bid={client.id} settings={data.settings} owner refresh={load}>{(value,set)=><RefinementFields value={value} set={set}/>}</SettingsForm></section>
    <section className="panel padded form-stack section-gap"><h2>Guidance added to every content prompt</h2>
      <textarea rows={8} value={guidance??active} onChange={e=>setGuidance(e.target.value)} placeholder="Learned guidance appears here after the first refinement. You can also write your own."/>
      <div className="actions">
        {guidance!==undefined&&guidance!==active&&<button className="button" disabled={busy} onClick={()=>void run(async()=>{
          await api(path+'/insights/guidance','PUT',{guidance});setGuidance(undefined);await load();},'Guidance saved.')}>Save guidance</button>}
        <button className="button" disabled={busy} onClick={()=>void run(async()=>{await api(path+'/insights/learn','POST');await load();},'Refined from the latest posts.')}>
          <Lightbulb size={15}/> {busy?'Analysing… up to a minute':'Refine now'}</button></div></section>
  </div>;
}

function TeamTab({client,reload}:{client:Client;reload:()=>Promise<void>}) {
  const [link,setLink]=useState<{who:string;link:Link}>(),[email,setEmail]=useState(''),[name,setName]=useState('');
  const {busy,error,success,run}=useRun();
  return <div className="form-stack"><Feedback error={error} success={success}/>
    {link&&<div className="panel padded"><CopyLink url={link.link.url} note={inviteNote(link.link,link.who)}/></div>}
    <section className="panel padded form-stack"><h2>People</h2>
      {client.members.map(m=><div className="account-row" key={m.id}><div><strong>{m.name}</strong>
        <small>{m.email} · {m.role}{m.active?'':' · has not set a password yet'}</small></div>
        <div className="actions"><button className="button small" disabled={busy} onClick={()=>void run(async()=>{
          const made=await api<Link>(`/api/admin/clients/${client.id}/members/${m.id}/link`,'POST');setLink({who:m.name,link:made});
        })}><KeyRound size={14}/> {m.active?'Password reset link':'New invite link'}</button>
        {m.role==='editor'&&<button className="icon-button" aria-label={'Remove '+m.name} disabled={busy} onClick={()=>void run(async()=>{
          await api(root(client.id)+'/members/'+m.id,'DELETE');await reload();},'Removed.')}><Trash2 size={15}/></button>}</div></div>)}
      <form className="form-stack" onSubmit={e=>{e.preventDefault();void run(async()=>{
        const added=await api<{link:Link|null}>(root(client.id)+'/members','POST',{email,name});
        if(added.link)setLink({who:name||email,link:added.link});setEmail('');setName('');await reload();},'Teammate added.');}}>
        <h3>Add a teammate (editor)</h3><div className="form-grid"><label>Name<input value={name} onChange={e=>setName(e.target.value)} maxLength={120} required/></label>
        <label>Email<input type="email" value={email} onChange={e=>setEmail(e.target.value)} required/></label></div>
        <button className="button" disabled={busy}><Plus size={14}/> Add and create invite link</button></form></section>
  </div>;
}


const BLANK_THEME = {label:'',description:'',prompt:'',negative:'',writer_hint:'',archived:false};
type ThemeForm = typeof BLANK_THEME;
const themeForm = (t:ImageTheme):ThemeForm => ({label:t.label,description:t.description,prompt:t.prompt,negative:t.negative,writer_hint:t.writer_hint,archived:t.archived});

/** Image themes every client picks from. Their prompts are sent to the image model (and a hint to the text model). */
function ThemesAdmin() {
  const [items,setItems]=useState<ImageTheme[]>(),[adding,setAdding]=useState(false);
  const {busy,error,success,run}=useRun();
  const load=useCallback(async()=>{setItems((await api<{themes:ImageTheme[]}>('/api/admin/themes')).themes);},[]);
  useEffect(()=>{void run(load);},[load]);
  return <div className="reading-width"><PageTitle title="Image themes" body="The art styles clients choose when they generate content or redraw an image. The prompt leads every artwork prompt in that style; text on the poster is always added by the app."
      actions={<button className="primary" onClick={()=>setAdding(!adding)}><Plus size={16}/> New theme</button>}/>
    <Feedback error={error} success={success}/>
    {adding&&<ThemeEditor title="New theme" initial={BLANK_THEME} busy={busy} save={form=>run(async()=>{
      await api('/api/admin/themes','POST',form);setAdding(false);await load();},'Theme added. Clients can choose it now.')}/>}
    {!items?<div className="panel padded">Loading themes…</div>:<div className="theme-admin-list">{items.map(t=><details key={t.key+(t.customized?'*':'')} className={'panel padded theme-admin'+(t.archived?' archived':'')}>
      <summary><Palette size={16}/><strong>{t.label}</strong><small className="muted">{t.description}</small>
        {t.builtin?<span className="pack-tag">{t.customized?'Built-in · edited':'Built-in'}</span>:<span className="pack-tag max">Added</span>}
        {t.archived&&<span className="pack-tag">Archived</span>}</summary>
      <ThemeEditor initial={themeForm(t)} busy={busy} save={form=>run(async()=>{await api('/api/admin/themes/'+t.key,'PUT',form);await load();},'Theme saved. New artwork in this style uses it.')}
        extra={<>{(!t.builtin||t.customized)&&<button type="button" className="button" disabled={busy} onClick={()=>void run(async()=>{
          await api('/api/admin/themes/'+t.key,'DELETE');await load();},t.builtin?'Back to the original prompts.':'Theme deleted.')}>
          {t.builtin?<><RotateCcw size={15}/> Reset to original</>:<><Trash2 size={15}/> Delete</>}</button>}</>}/>
    </details>)}</div>}
  </div>;
}

function ThemeEditor({title,initial,busy,save,extra}:{title?:string;initial:ThemeForm;busy:boolean;save:(form:ThemeForm)=>Promise<void>;extra?:ReactNode}) {
  const [form,setForm]=useState(initial);
  const set=(key:keyof ThemeForm)=>(e:{target:{value:string}})=>setForm({...form,[key]:e.target.value});
  return <form className="form-stack theme-editor" onSubmit={e=>{e.preventDefault();void save(form);}}>
    {title&&<h2>{title}</h2>}
    <div className="form-grid"><label>Name<input required minLength={2} maxLength={60} value={form.label} onChange={set('label')} placeholder="For example: Retro poster"/></label>
      <label>What clients see<input maxLength={200} value={form.description} onChange={set('description')} placeholder="One line about the look"/></label></div>
    <label>Style prompt for the image model<textarea required minLength={10} maxLength={600} rows={3} value={form.prompt} onChange={set('prompt')}
      placeholder="retro 1970s travel poster illustration, warm muted colors, grain texture, simple bold shapes"/>
      <small className="muted">Comma-separated style words work best. Don't ask for text: the model can't spell, so the app adds it.</small></label>
    <label>Keep out of the image<input maxLength={400} value={form.negative} onChange={set('negative')} placeholder="photo, realistic, 3d render"/>
      <small className="muted">Added to the usual list (text, watermarks…). Z-Image Turbo ignores it.</small></label>
    <label>Hint for the text model<input maxLength={300} value={form.writer_hint} onChange={set('writer_hint')} placeholder="Describe one subject with simple shapes and a warm sunset."/>
      <small className="muted">How the caption writer should describe the artwork so it suits this style.</small></label>
    <label className="check-label"><input type="checkbox" checked={form.archived} onChange={e=>setForm({...form,archived:e.target.checked})}/> Archived: hidden from clients (posts that use it still draw)</label>
    <div className="actions"><button className="primary" disabled={busy}>{form.archived?<Archive size={16}/>:<Save size={16}/>} Save theme</button>{extra}</div>
  </form>;
}
