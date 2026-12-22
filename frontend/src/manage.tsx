import {ArrowLeft, ArrowRight, Check, ChevronLeft, ChevronRight, CircleAlert, Download, ExternalLink, ImagePlus, Images, Layers, Mail, MessageCircle, Palette, Pencil, Phone, RefreshCw, ShieldCheck, Trash2, Upload, WandSparkles} from 'lucide-react';
import {useEffect,useRef,useState,type FormEvent,type ReactNode} from 'react';
import {AUTO_THEME,allPlatforms,api,blankProfile,captionLimit,creativeDirections,dateInput,errorMessage,maxImages,media,platformName,posterSize,problems,root,timeLabel,zonedISO,type AISettings,type Account,type Business,type CreativeDirection,type Post,type Profile,type Snapshot,type User,canManage,packName,packSections,sectionName,type Section,type Support,type AnalyticsOverview,hourLabel,metricName} from './data';
import {CopyLink} from './common';
import {APP_NAME,Checks,Empty,PageTitle,PlatformLabel,StatusPill} from './common';
import {RejectReason,isLate} from './overview';
import {LibraryPicker} from './library';
import {PosterEditor} from './poster-editor';
import {CopyPoster,PosterHistory} from './poster-tools';
import {TwoFactor} from './security';

function Feedback({error,success}:{error?:string;success?:string}) {
  return error ? <div className="error" role="alert">{error}</div> : success ? <div className="success" role="status">{success}</div> : null;
}

export function ProfileForm({initial,onSave,cancel,snapshot,refresh}:{initial?:Profile;onSave:(p:Profile,frequency:string,assets:{logo?:File; reference?:File})=>Promise<void>;cancel?:()=>void;snapshot?:Snapshot;refresh?:()=>Promise<void>}) {
  const [form,setForm]=useState(initial??blankProfile);
  const [stage,setStage]=useState(initial?2:0);
  const [frequency,setFrequency]=useState('weekly');
  const [busy,setBusy]=useState(false);
  const [success,setSuccess]=useState('');
  const [error,setError]=useState('');
  const [assets,setAssets]=useState<{logo?:File;reference?:File}>({});
  const input=(key:Exclude<keyof Profile,'platforms'>, label:string, placeholder='',required=false,type='text')=>
    <label>{label}<input name={key} type={type} value={form[key]} placeholder={placeholder} required={required}
      onChange={e=>setForm({...form,[key]:e.target.value})}/></label>;
  const area=(key:'description'|'offerings'|'goals'|'verified_claims',label:string,placeholder:string,required=false)=>
    <label className="full">{label}<textarea name={key} value={form[key]} placeholder={placeholder} required={required}
      onChange={e=>setForm({...form,[key]:e.target.value})}/></label>;
  const submit=async(e:FormEvent)=>{
    e.preventDefault();setError('');setSuccess('');
    if(!initial&&stage<1){setStage(stage+1);return;}
    if(!form.platforms.length){setError('Choose at least one social platform.');return;}
    setBusy(true);
    try {await onSave(form,frequency,assets);setSuccess('Business profile saved.');}
    catch(err){setError(errorMessage(err));}
    finally {setBusy(false);}
  };
  async function upload(kind:'logo'|'reference') {
    const file=assets[kind];if(!file||!snapshot||!refresh)return;
    setError('');setBusy(true);
    try {const body=new FormData();body.set('file',file);await api(root(snapshot.business.id)+'/media/'+kind,'POST',body);await refresh();setSuccess(kind==='logo'?'Logo uploaded.':'Reference image uploaded.');}
    catch(err){setError(errorMessage(err));}
    finally {setBusy(false);}
  }
  return <>
    <PageTitle title={initial?'Business profile':'Set up your business'} body={initial?'Your business context powers every content plan.':`Add the essentials. ${APP_NAME} will use this profile to plan your content.`}/>
    {!initial&&<div className="steps"><span className={stage===0?'current':''}>Business details</span><ChevronRight size={15}/><span className={stage===1?'current':''}>Brand & channels</span></div>}
    <form className="panel padded form-stack" onSubmit={submit}>
      {stage!==1&&<><h2>Business details</h2><div className="form-grid">
        {input('name','Business name','ABC Academy',true)}{input('industry','Industry','Education')}
        {area('description','Description','Describe the business in a sentence or two.',true)}
        {area('offerings','Products & services','List your main products, courses, or services.')}
        {input('audience','Target audience','College students and working professionals',true)}
        {input('location','Location','Bengaluru, India')}{input('website','Website','https://example.com',false,'url')}
        {input('contact','Contact details','Email address or phone number')}
        {area('goals','Marketing objectives','Increase enquiries and registrations.',true)}
        {area('verified_claims','Verified business facts','Add approved claims or testimonials the AI may use.')}
      </div></>}
      {stage!==0&&<><h2>Brand & channels</h2><div className="form-grid">
        {input('voice','Brand voice','Professional, friendly and informative')}{input('language','Preferred language','English')}
        {input('primary','Primary brand colour','',false,'color')}{input('secondary','Secondary brand colour','',false,'color')}
        {!initial&&<><label>Content frequency<select value={frequency} onChange={e=>setFrequency(e.target.value)}>
          <option value="weekly">Weekly</option><option value="daily">Daily</option>
          <option value="three_weekly">Monday, Wednesday, Friday</option><option value="off">Only when requested</option>
        </select></label>
        <label>Brand logo<input type="file" accept="image/png,image/jpeg,image/webp" onChange={e=>setAssets({...assets,logo:e.target.files?.[0]})}/></label>
        <label>Reference image<input type="file" accept="image/png,image/jpeg,image/webp" onChange={e=>setAssets({...assets,reference:e.target.files?.[0]})}/></label></>}
      </div><fieldset><legend>Social platforms</legend><div className="actions">{allPlatforms.map(platform=><label className="check-label" key={platform}>
        <input type="checkbox" checked={form.platforms.includes(platform)} onChange={e=>setForm({...form,platforms:e.target.checked?[...form.platforms,platform]:form.platforms.filter(p=>p!==platform)})}/>
        <PlatformLabel platform={platform}/></label>)}</div></fieldset></>}
      <Feedback error={error} success={success}/>
      <div className="actions">{!initial&&stage===1&&<button className="button" type="button" onClick={()=>setStage(0)}><ArrowLeft size={16}/> Back</button>}
        {!initial&&stage===0&&cancel&&<button className="button" type="button" onClick={cancel}>Cancel</button>}
        <button className="primary" disabled={busy}>{initial?'Save business profile':stage===0?'Continue':'Create business'}{!initial&&<ArrowRight size={17}/>}</button></div>
    </form>
    {snapshot?.profile.strategy.positioning&&<section className="panel padded form-stack section-gap">
      <h2>Marketing strategy</h2><strong>{snapshot.profile.strategy.objective}</strong>
      <p>{snapshot.profile.strategy.positioning}</p>
      <div className="actions">{snapshot.profile.strategy.pillars?.map((pillar,i)=><span className="pill neutral" key={pillar+i}>{pillar}</span>)}</div>
    </section>}
    {snapshot&&<div className="assets-grid">{(['logo','reference'] as const).map(kind=>{
      const id=kind==='logo'?snapshot.profile.logo_id:snapshot.profile.reference_id;
      return <div className="panel padded form-stack" key={kind}><h2>{kind==='logo'?'Brand logo':'Reference image'}</h2>
        {id&&<img className="asset-preview" src={media(snapshot.business.id,id)} alt={kind==='logo'?'Current brand logo':'Current reference image'}/>}
        {kind==='reference'&&<p className="muted">Provide a subject photo or illustration to guide ComfyUI. References should be free of poster text.</p>}
        <label>{kind==='logo'?'Upload logo':'Upload reference image'}<input type="file" accept="image/png,image/jpeg,image/webp" onChange={e=>setAssets({...assets,[kind]:e.target.files?.[0]})}/></label>
        <button className="button" disabled={busy||!assets[kind]} onClick={()=>void upload(kind)}><Upload size={16}/> Save image</button></div>;
    })}</div>}
  </>;
}

/** A post's images: one at a time, so a carousel doesn't push everything below it out of view. */
function PostImages({urls}:{urls:string[]}) {
  const [index,setIndex]=useState(0),count=urls.length;
  if(count===1)return <div className="editor-images"><img src={urls[0]} alt="Post creative"/></div>;
  return <div className="editor-images"><div className="editor-slide"><img src={urls[index]} alt={`Carousel image ${index+1} of ${count}`}/>
      <button type="button" className="slide-step back" aria-label="Previous image" disabled={index===0} onClick={()=>setIndex(index-1)}><ChevronLeft size={18}/></button>
      <button type="button" className="slide-step next" aria-label="Next image" disabled={index===count-1} onClick={()=>setIndex(index+1)}><ChevronRight size={18}/></button></div>
    <div className="slide-thumbs">{urls.map((url,i)=><button type="button" key={i} aria-label={'Show image '+(i+1)} aria-current={i===index} onClick={()=>setIndex(i)}><img src={url} alt=""/></button>)}</div></div>;
}

export function Editor({initial,snap,close,refresh}:{initial:Post;snap:Snapshot;close:()=>void;refresh:()=>Promise<void>}) {
  const bid=snap.business.id,zone=snap.business.timezone,path=root(bid)+'/posts/'+initial.id;
  const [post,setPost]=useState(initial);
  const [topic,setTopic]=useState(initial.topic);
  const [caption,setCaption]=useState(initial.caption);
  const [tags,setTags]=useState(initial.hashtags.join(' '));
  const [schedule,setSchedule]=useState(dateInput(initial.scheduled_at,zone));
  const [account,setAccount]=useState(initial.account_id??0);
  const [assets,setAssets]=useState(initial.media_ids);
  const [headline,setHeadline]=useState(initial.creative.headline??'');
  const [cta,setCTA]=useState(initial.creative.call_to_action??'');
  const [prompt,setPrompt]=useState(initial.creative.image_prompt??'');
  const [support,setSupport]=useState(initial.creative.supporting_text??'');
  const [direction,setDirection]=useState<CreativeDirection|'auto'>(initial.creative.direction??'auto');
  const [imageTheme,setImageTheme]=useState(initial.creative.theme??AUTO_THEME);
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[success,setSuccess]=useState('');
  const [confirmDelete,setConfirmDelete]=useState(false);
  const [rejecting,setRejecting]=useState(false),[changes,setChanges]=useState(''),[picking,setPicking]=useState(false),[designing,setDesigning]=useState(false);
  // Opening or leaving the poster editor starts at the top, not where the other view was scrolled to.
  const heading=useRef<HTMLDivElement>(null),dialog=useRef<HTMLDialogElement>(null);
  useEffect(()=>{dialog.current??=heading.current?.closest('dialog')??null;dialog.current?.scrollTo(0,0);},[designing]);
  const locked=['published','publishing','generating'].includes(post.status)||post.uncertain;
  const dirty=topic!==post.topic||caption!==post.caption||tags!==post.hashtags.join(' ')||schedule!==dateInput(post.scheduled_at,zone)||
    account!==(post.account_id??0)||assets.join(',')!==post.media_ids.join(',')||headline!==(post.creative.headline??'')||
    cta!==(post.creative.call_to_action??'')||prompt!==(post.creative.image_prompt??'')||
    support!==(post.creative.supporting_text??'')||direction!==(post.creative.direction??'auto');
  useEffect(()=>{
    let active=true;
    api<Post>(path).then(p=>{if(active)setPost(p);}).catch(()=>{});
    return ()=>{active=false;};
  },[path]);
  async function run(task:()=>Promise<void>,message:string) {
    setBusy(true);setError('');setSuccess('');
    try {await task();setSuccess(message);await refresh();} catch(e){setError(errorMessage(e));}
    finally {setBusy(false);}
  }
  function save(e:FormEvent) {
    e.preventDefault();
    void run(async()=>{
      const updated=await api<Post>(path,'PUT',{revision:post.revision,topic,caption,hashtags:tags.split(/[\s,]+/).filter(Boolean),
        media_ids:assets,account_id:account||null,scheduled_at:schedule===dateInput(post.scheduled_at,zone)?post.scheduled_at:zonedISO(schedule,zone),
        headline,call_to_action:cta,image_prompt:prompt,supporting_text:support,direction});
      setTags(updated.hashtags.join(' '));setPost(await api<Post>(path));
    },'Changes saved. This revision is ready for approval.');
  }
  function decision(kind:string,reason='') {
    void run(async()=>{await api(path+'/'+kind,'POST',{revision:post.revision,reason});setRejecting(false);setPost(await api<Post>(path));},
      kind==='approve'?'Post approved.':'Post rejected. The next drafts will take your reason into account.');
  }
  function regenerate(kind:string,instructions='',theme?:string) {
    void run(async()=>{await api(path+'/regenerate/'+kind,'POST',{revision:post.revision,instructions,...(theme?{theme}:{})});close();},'Regeneration queued.');
  }
  const currentTheme=post.creative.theme??AUTO_THEME;
  // A theme the admin has since archived still shows for the post that uses it.
  const themeOptions=[...snap.image_themes,...(currentTheme!==AUTO_THEME&&!snap.image_themes.some(t=>t.key===currentTheme)?[{key:currentTheme,label:currentTheme,description:''}]:[])];
  async function upload(files:FileList|null) {
    if(!files?.length)return;
    setBusy(true);setError('');
    try {
      const list=Array.from(files);
      if(list.length>maxImages[post.platform])throw new Error(`${platformName[post.platform]} accepts at most ${maxImages[post.platform]} images per post.`);
      const ids:number[]=[];
      for(const file of list) {const body=new FormData();body.set('file',file);ids.push((await api<{id:number}>(root(bid)+'/media/creative','POST',body)).id);}
      setAssets(ids);
    } catch(e){setError(errorMessage(e));}
    finally{setBusy(false);}
  }
  // The poster editor needs the artwork without its text, and the poster it was used on.
  const canDesign=!locked&&!!post.creative.artwork_id&&post.media_ids.length>0&&assets.join(',')===post.media_ids.join(',');
  async function designed(message='Poster updated. This revision is ready for approval.') {
    const updated=await api<Post>(path);
    setPost(updated);setAssets(updated.media_ids);setHeadline(updated.creative.headline??'');setCTA(updated.creative.call_to_action??'');
    setSupport(updated.creative.supporting_text??'');setDirection(updated.creative.direction??'auto');
    setDesigning(false);setError('');setSuccess(message);await refresh();
  }
  if(designing)return <PosterEditor businessId={bid} path={path} done={()=>designed()} cancel={()=>setDesigning(false)}/>;
  return <><div className="editor-heading" ref={heading}><div><PlatformLabel platform={post.platform}/><h2>{post.topic}</h2><p>Created {timeLabel(post.created_at,zone)}</p></div><StatusPill status={post.status}/></div>
  <div className="editor-grid"><section className="editor-preview">
    {assets.length ? <PostImages key={assets.join()} urls={assets.map(id=>media(bid,id))}/>
      : <Empty title="No creative attached" body="Generate a creative or upload an image."/>}
    {canDesign&&<button type="button" className="button edit-poster" disabled={busy||dirty} title={dirty?'Save your changes first':undefined}
      onClick={()=>{setSuccess('');setDesigning(true);}}><Pencil size={15}/> Edit poster: text, pictures and colours</button>}
    {!locked&&<PosterHistory post={post} businessId={bid} busy={busy||dirty} when={at=>timeLabel(at,zone)} restored={()=>designed('The earlier poster is back. This revision is ready for approval.')}/>}
    {canDesign&&<CopyPoster post={post} businessId={bid} busy={busy||dirty} copied={refresh}/>}
    {!locked&&<div className="actions"><label className="upload-button"><ImagePlus size={16}/> Upload images<input aria-label="Upload images" type="file" multiple={maxImages[post.platform]>1} accept="image/png,image/jpeg,image/webp" onChange={e=>void upload(e.target.files)}/></label>
      <button type="button" className="button small" onClick={()=>setPicking(!picking)}><Images size={15}/> From library</button>
      {assets.length>0&&<button type="button" className="text-button" onClick={()=>setAssets([])}>Remove images</button>}</div>}
    {picking&&!locked&&<LibraryPicker businessId={bid} limit={maxImages[post.platform]} selected={assets} choose={ids=>{setAssets(ids);setPicking(false);}}/>}
    <small className="muted">{platformName[post.platform]} posters are {posterSize[post.platform]}{maxImages[post.platform]>1?`, up to ${maxImages[post.platform]} images (a carousel)`:', one image'}.</small>
    {!locked&&<div className="theme-regenerate"><label>Image theme<select value={imageTheme} onChange={e=>setImageTheme(e.target.value)}>
        <option value={AUTO_THEME}>Automatic (from the design direction)</option>
        {themeOptions.map(t=><option key={t.key} value={t.key}>{t.label}</option>)}</select></label>
      <button type="button" className="button small" disabled={busy||dirty} title={dirty?'Save your changes first':undefined}
        onClick={()=>regenerate('image','',imageTheme)}><Palette size={15}/> {imageTheme===currentTheme?'Redraw image':'Redraw in this theme'}</button></div>}
    {post.creative.experiment&&<small className="muted">This draft is an experiment: it tries something different from what has worked so far.</small>}
    {post.creative.image_error&&<p className="error">{post.creative.image_error}</p>}
    {post.history?.length ? <details className="history"><summary>Post activity</summary>{post.history.map((item,i)=><div key={i}><strong>{item.action.replaceAll('.',' ').replaceAll('_',' ')}</strong><small>{item.actor??APP_NAME} · {timeLabel(item.created_at,zone)}</small></div>)}</details>:null}
  </section>
  <form className="form-stack" onSubmit={save}>
    <label>Topic<input value={topic} maxLength={180} onChange={e=>setTopic(e.target.value)} disabled={locked} required/></label>
    <label>Caption<textarea value={caption} rows={6} onChange={e=>setCaption(e.target.value)} disabled={locked}/>
      <small className={'counter'+(caption.length>captionLimit[post.platform]?' over':'')}>{caption.length.toLocaleString()} / {captionLimit[post.platform].toLocaleString()} characters</small></label>
    <label>Hashtags<input value={tags} onChange={e=>setTags(e.target.value)} disabled={locked}/></label>
    <div className="form-grid"><label>Publishing time<input type="datetime-local" value={schedule} onChange={e=>setSchedule(e.target.value)} disabled={locked}/></label>
    <label>Destination<select value={account} disabled={locked} onChange={e=>setAccount(+e.target.value)}><option value={0}>No account selected</option>
      {snap.accounts.filter(a=>a.platform===post.platform).map(a=><option key={a.id} value={a.id} disabled={a.status!=='connected'}>{a.label}</option>)}</select></label></div>
    {!locked&&isLate({...post,scheduled_at:schedule?zonedISO(schedule,zone):null})?<small className="late">This time has passed. Pick a new time so the post can go out.</small>
      :<small className="muted">Time zone {zone}. A destination and future time are required to queue publishing.</small>}
    {!locked&&!snap.accounts.some(a=>a.platform===post.platform&&a.status==='connected')&&<small className="hint"><CircleAlert size={14}/> No {platformName[post.platform]} account is connected yet. You can approve now; it will publish once an account is connected and chosen here.</small>}
    <details className="creative-settings"><summary>Creative settings</summary><div className="form-stack">
      <label>Design direction<select value={direction} onChange={e=>setDirection(e.target.value as CreativeDirection|'auto')} disabled={locked}>
        <option value="auto">Choose from the topic</option>{Object.entries(creativeDirections).map(([key,label])=><option key={key} value={key}>{label}</option>)}
      </select></label>
      <label>Poster headline<input maxLength={94} value={headline} onChange={e=>setHeadline(e.target.value)} disabled={locked}/></label>
      <label>Supporting course or service details<textarea maxLength={240} value={support} onChange={e=>setSupport(e.target.value)} disabled={locked}/></label>
      <label>Call to action<input maxLength={110} value={cta} onChange={e=>setCTA(e.target.value)} disabled={locked}/></label>
      <label>Artwork prompt<textarea maxLength={800} value={prompt} onChange={e=>setPrompt(e.target.value)} disabled={locked}/></label>
      <small className="muted">Save changes, then regenerate the image to apply creative settings.</small></div></details>
    <Checks checks={post.creative.checks}/>
    <Feedback error={error||post.error||''} success={success}/>
    {!locked&&<><div className="actions">
      <button className={dirty?'primary':'button'} disabled={busy||!dirty}>Save changes</button>
      {post.status!=='rejected'&&!rejecting&&<><button type="button" className={dirty||problems(post).length?'button':'primary'} disabled={busy||dirty} title={dirty?'Save your changes first':problems(post).length?'This draft breaks a rule shown above. Edit it, or approve if you are sure it is right.':undefined} onClick={()=>decision('approve')}><Check size={16}/>{problems(post).length?' Approve anyway':post.account_id&&post.scheduled_at?' Approve & schedule':' Approve'}</button>
        <button type="button" className="button" disabled={busy||dirty} onClick={()=>setRejecting(true)}>Reject</button></>}</div>
      {rejecting&&<RejectReason busy={busy} submit={reason=>decision('reject',reason)} cancel={()=>setRejecting(false)}/>}
      <div className="rewrite-box"><label>Ask for changes<textarea rows={2} maxLength={500} value={changes} placeholder="For example: shorter, mention the weekend batch, friendlier tone"
        onChange={e=>setChanges(e.target.value)}/></label>
        <div className="actions"><button type="button" className="button small" disabled={busy||dirty||!changes.trim()} onClick={()=>regenerate('caption',changes)}><WandSparkles size={15}/> Rewrite with these changes</button>
          {post.platform!=='google_business'&&!post.creative.slides?.length&&<button type="button" className="button small" disabled={busy||dirty} onClick={()=>regenerate('carousel',changes)}><Layers size={15}/> Make it a carousel</button>}</div></div>
      <div className="actions"><button type="button" className="text-button" disabled={busy||dirty} onClick={()=>regenerate('caption')}><RefreshCw size={15}/> Regenerate caption</button>
      <button type="button" className="text-button" disabled={busy||dirty} onClick={()=>regenerate('image')}><RefreshCw size={15}/> Regenerate image</button></div>
      {['draft','awaiting_approval','rejected'].includes(post.status)&&<button className="danger-link" type="button" disabled={busy} onClick={()=>{
        if(!confirmDelete){setConfirmDelete(true);return;}
        void run(async()=>{await api(path+'?revision='+post.revision,'DELETE');close();},'Draft deleted.');
      }}><Trash2 size={15}/> {confirmDelete?'Confirm draft deletion':'Delete draft'}</button>}</>}
  </form></div></>;
}

export function Accounts({snap,refresh}:{snap:Snapshot;refresh:()=>Promise<void>}) {
  const params=new URLSearchParams(location.search);
  const initial=Number(params.get('choice'));
  const [choices,setChoices]=useState<{label:string;index:number;platform:keyof typeof platformName}[]>([]);
  const [error,setError]=useState(params.get('error')??''),[success,setSuccess]=useState(''),[busy,setBusy]=useState(false);
  const [choice,setChoice]=useState(initial);
  const path=root(snap.business.id);
  useEffect(()=>{if(choice)api<typeof choices>(path+'/oauth/choices/'+choice).then(setChoices).catch(e=>setError(errorMessage(e)));},[path,choice]);
  async function run(task:()=>Promise<void>,message:string) {
    setBusy(true);setError('');setSuccess('');
    try{await task();setSuccess(message);await refresh();}catch(e){setError(errorMessage(e));}
    finally{setBusy(false);}
  }
  const manager=canManage(snap.business);
  const admin=snap.business.role==='admin';
  return <><PageTitle title="Social accounts" body="Connect official platform accounts and choose where approved posts publish."/>
    <Feedback error={error} success={success}/>
    {!!choices.length&&<div className="panel padded form-stack"><h2>Select an account</h2>{choices.map(item=><button className="button" key={item.index} disabled={busy}
      onClick={()=>void run(async()=>{await api(path+'/oauth/choices/'+choice,'POST',{choice:item.index});setChoices([]);setChoice(0);
        history.replaceState(null,'','/?view=accounts&business='+snap.business.id);},'Account connected.')}>
      <PlatformLabel platform={item.platform}/>{item.label}<ArrowRight size={16}/></button>)}</div>}
    <div className="channels">{allPlatforms.map(platform=>{
      const accounts=snap.accounts.filter(a=>a.platform===platform);
      return <article className="panel padded channel-card" key={platform}><div className="between"><PlatformLabel platform={platform}/>
        <span className="pill neutral">{accounts.length?accounts.length+' connected':snap.providers[platform]?'Ready to connect':admin?'Setup required':'Not available yet'}</span></div>
        <p>{{linkedin:'Personal profiles and authorized organization pages.',instagram:'Professional accounts linked to a Facebook Page.',
          facebook:'Facebook Pages you have permission to manage.',google_business:'Business Profile locations on Google Search and Maps.'}[platform]}</p>
        {accounts.map(a=><div key={a.id}><div className="account-row"><div><strong>{a.label}</strong><small>{a.status==='expired'?'Reauthorization required':a.is_default?'Default account':'Connected'}</small></div>
          {manager&&<div className="actions">{!a.is_default&&a.status==='connected'&&<button className="button small" disabled={busy}
            onClick={()=>void run(()=>api(path+'/accounts/'+a.id+'/default','POST'),'Default account updated.')}>Make default</button>}
            <button className="danger-link" disabled={busy} onClick={()=>void run(()=>api(path+'/accounts/'+a.id+'/disconnect','POST'),'Account disconnected.')}>Disconnect</button></div>}</div>
          {manager&&a.status==='connected'&&importable(a)&&<ImportHistory account={a} busy={busy}
            start={months=>void run(()=>api(path+'/accounts/'+a.id+'/import','POST',{months}),'Import started. You\'ll get a notification when it finishes.')}/>}</div>)}
        {manager&&<button className="button" disabled={busy||!snap.providers[platform]} onClick={()=>void run(async()=>{
          const {url}=await api<{url:string}>(path+'/oauth/'+platform,'POST');location.assign(url);
        },'Opening account authorization…')}><ExternalLink size={16}/> {accounts.length?'Connect or reauthorize':'Connect '+platformName[platform]}</button>}
        {!snap.providers[platform]&&<small className="muted">{admin?`Add ${{linkedin:'LinkedIn',google_business:'Google'}[platform as string]??'Meta'} app credentials to the server environment.`
          :'Your account manager will switch this on for you.'}</small>}
        {admin&&(platform==='instagram'||platform==='google_business')&&!snap.public_media_configured&&<small className="warning"><CircleAlert size={15}/> Publishing requires a public HTTPS image endpoint.</small>}
      </article>;
    })}</div></>;
}

const importable=(a:Account)=>a.platform==='facebook'||a.platform==='instagram'||(a.platform==='linkedin'&&a.external_id.startsWith('urn:li:organization:'));

// Bring in posts published before the workspace existed, so learning starts from real results.
function ImportHistory({account,busy,start}:{account:Account;busy:boolean;start:(months:number)=>void}) {
  const [months,setMonths]=useState(6);
  const running=!!account.import_requested_at&&(!account.imported_at||account.imported_at<account.import_requested_at);
  const done=account.import_result;
  return <div className="import-row">
    {running?<small className="muted"><RefreshCw size={14} className="spin"/> Importing past posts… this can take a few minutes.</small>
    :<>{account.imported_at&&<small className={done.error?'warning':'muted'}>{done.error?'Last import failed: '+done.error
        :`Imported ${done.imported??0} past posts on ${new Date(account.imported_at).toLocaleDateString(undefined,{day:'numeric',month:'short'})}`
         +(done.videos?` (${done.videos} videos skipped)`:'')+'.'}</small>}
      <div className="import-controls"><select value={months} disabled={busy} onChange={e=>setMonths(+e.target.value)} aria-label="How far back">
        {[3,6,12].map(m=><option key={m} value={m}>Last {m} months</option>)}</select>
        <button className="button small" disabled={busy} onClick={()=>start(months)}><Download size={14}/> {account.imported_at?'Import again':'Import past posts'}</button></div></>}
  </div>;
}

// Standard Comfy-Org file names for each open image model family; owners can override them.
const IMAGE_DEFAULTS:Record<AISettings['image_family'],Pick<AISettings,'image_model'|'image_text_encoder'|'image_vae'|'steps'>>={
  qwen_image:{image_model:'qwen_image_2512_fp8_e4m3fn.safetensors',image_text_encoder:'',image_vae:'',steps:20},
  z_image:{image_model:'z_image_turbo_int8_convrot.safetensors',image_text_encoder:'',image_vae:'',steps:8},
  sdxl:{image_model:'sd_xl_base_1.0.safetensors',image_text_encoder:'',image_vae:'',steps:18},
};

export function AI({snap,refresh}:{snap:Snapshot;refresh:()=>Promise<void>}) {
  const [cfg,setCfg]=useState(snap.ai.settings),[error,setError]=useState(''),[success,setSuccess]=useState(''),[busy,setBusy]=useState(false);
  type Health={text:{ok:boolean;message:string;models:string[]};image:{ok:boolean;message:string;models:string[]}};
  const [health,setHealth]=useState<Health>(),[installed,setInstalled]=useState<{text:string[];image:string[]}>({text:[],image:[]});
  const locked=!snap.ai.editable;
  const path=root(snap.business.id)+'/ai';
  const dirty=JSON.stringify(cfg)!==JSON.stringify(snap.ai.settings);
  // Test the settings as they are on screen, whether or not they are saved yet.
  async function test(settings:AISettings){
    const result:Health=await api(path+'/health','POST',settings);
    setHealth(result);
    setInstalled(old=>({text:result.text.models.length?result.text.models:old.text,image:result.image.models.length?result.image.models:old.image}));
  }
  useEffect(()=>{void test(snap.ai.settings).catch(()=>undefined);},[snap.business.id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(()=>{setHealth(undefined);setSuccess('');},[cfg]);
  const input=(key:keyof AISettings,label:string,type='text',min?:number,max?:number,step?:number)=><label>{label}
    <input type={type} value={String(cfg[key])} min={min} max={max} step={step} disabled={locked} required onChange={e=>setCfg({...cfg,[key]:type==='number'?+e.target.value:e.target.value})}/></label>;
  const choice=(key:'model'|'server_model'|'image_model',label:string,options:string[],hint:string)=><label>{label}
    <input list={'options-'+key} value={cfg[key]} disabled={locked} required onChange={e=>setCfg({...cfg,[key]:e.target.value})}/>
    <datalist id={'options-'+key}>{options.map(o=><option key={o} value={o}/>)}</datalist>
    {options.length>0&&<small className="muted">{hint}: {options.slice(0,6).join(', ')}{options.length>6?'…':''}</small>}</label>;
  async function run(task:()=>Promise<void>){
    setBusy(true);setError('');setSuccess('');
    try{await task();}catch(e){setError(errorMessage(e));}finally{setBusy(false);}
  }
  return <><PageTitle title="AI settings" body="Choose the open models that write and illustrate posts, and how often new drafts arrive."
    actions={<button className="button" disabled={busy} onClick={()=>void run(()=>test(cfg))}><RefreshCw size={16}/> Test {dirty?'these':'saved'} settings</button>}/>
    {health&&<div className={'health '+(health.text.ok&&health.image.ok?'success':'warning')}>{dirty?'Unsaved settings: ':''}{health.text.message} {health.image.message}</div>}
    <form className="form-stack" onSubmit={e=>{e.preventDefault();void run(async()=>{await api(path,'PUT',cfg);await refresh();await test(cfg).catch(()=>undefined);setSuccess('AI settings saved.');});}}>
      <section className="panel padded form-stack"><h2>Text generation</h2><div className="form-grid">
        <label>Text engine<select value={cfg.text_engine} disabled={locked} onChange={e=>setCfg({...cfg,text_engine:e.target.value as AISettings['text_engine']})}>
          <option value="ollama">Ollama (open model on this machine)</option><option value="server">Model server (vLLM, SGLang or a hosted open model)</option>
          <option value="claude">Claude via Claude Code (personal testing only, not for client work)</option></select></label>
        {cfg.text_engine==='claude'&&input('claude_model','Claude model (sonnet, opus, haiku)')}
        {cfg.text_engine==='ollama'&&<>{input('ollama_url','Ollama endpoint')}{choice('model','Ollama model',installed.text,'Installed models')}</>}
        {cfg.text_engine==='server'&&<>{input('server_url','Model server address')}{choice('server_model','Model or adapter name',installed.text,'Served models')}</>}
        {cfg.text_engine!=='claude'&&input('temperature','Temperature','number',0,1.5,.05)}
        {input('timeout','Generation timeout (seconds)','number',20,600)}
      </div></section>
      <section className="panel padded form-stack"><h2>Creative generation</h2><div className="form-grid">
        <label>Image engine<select value={cfg.image_mode} disabled={locked} onChange={e=>setCfg({...cfg,image_mode:e.target.value as AISettings['image_mode']})}>
          <option value="comfyui">ComfyUI (open image model)</option><option value="template">Use uploaded reference as artwork</option>
          <option value="claude">Claude vector illustration (personal testing only)</option></select></label>
        {input('width','Image width','number',384,1200)}{input('height','Image height','number',384,1350)}
        {cfg.image_mode==='claude'&&<>{cfg.text_engine!=='claude'&&input('claude_model','Claude model (sonnet, opus, haiku)')}{input('image_timeout','Artwork timeout (seconds)','number',30,1800)}</>}
        {cfg.image_mode==='comfyui'&&<><label>Image model family<select value={cfg.image_family} disabled={locked} onChange={e=>{const family=e.target.value as AISettings['image_family'];
          setCfg({...cfg,image_family:family,...IMAGE_DEFAULTS[family]});}}>
          <option value="qwen_image">Qwen-Image (best quality)</option><option value="z_image">Z-Image Turbo (runs on 4 GB GPUs)</option><option value="sdxl">SDXL (older)</option></select></label>
        {input('image_url','ComfyUI endpoint')}{choice('image_model',cfg.image_family==='sdxl'?'Checkpoint filename':'Diffusion model filename',installed.image,'Files in ComfyUI')}
        {cfg.image_family!=='sdxl'&&<><label>Text encoder filename<input value={cfg.image_text_encoder} placeholder="Standard file for this family" disabled={locked} onChange={e=>setCfg({...cfg,image_text_encoder:e.target.value})}/></label>
          <label>VAE filename<input value={cfg.image_vae} placeholder="Standard file for this family" disabled={locked} onChange={e=>setCfg({...cfg,image_vae:e.target.value})}/></label></>}{input('steps','Sampling steps','number',4,60)}{input('reference_strength','Reference strength','number',.10,.65,.01)}{input('image_timeout','Artwork timeout (seconds)','number',30,1800)}</>}
      </div></section>
      <section className="panel padded form-stack"><h2>Recurring content</h2><div className="form-grid">
        <label>Generation frequency<select value={cfg.frequency} disabled={locked} onChange={e=>setCfg({...cfg,frequency:e.target.value})}>
          <option value="off">Off</option><option value="daily">Daily</option><option value="three_weekly">Monday, Wednesday, Friday</option>
          <option value="weekly">Weekly on Monday</option><option value="custom">Custom weekdays</option></select></label>
        {input('run_hour','Local hour (0–23)','number',0,23)}{input('batch_size','Drafts per batch','number',1,14)}
        {input('carousel_every','Carousel every Nth post (0 = off)','number',0,10)}
      </div>{cfg.frequency==='custom'&&<fieldset><legend>Weekdays</legend><div className="actions">{['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map((day,i)=>
        <label className="check-label" key={day}><input type="checkbox" disabled={locked} checked={cfg.custom_days.includes(i)}
          onChange={e=>setCfg({...cfg,custom_days:e.target.checked?[...cfg.custom_days,i]:cfg.custom_days.filter(d=>d!==i)})}/>{day}</label>)}</div></fieldset>}
        {snap.ai.next_run_at&&<small className="muted">Next run {timeLabel(snap.ai.next_run_at,snap.business.timezone)}</small>}</section>
      {!locked&&<div className={'save-bar'+(dirty?' dirty':'')}>
        <span className="save-state">{dirty?'You have unsaved changes':'All changes saved'}</span>
        <Feedback error={error} success={success}/>
        <div className="actions">{dirty&&<button type="button" className="button" disabled={busy} onClick={()=>setCfg(snap.ai.settings)}>Discard changes</button>}
          <button className="primary" disabled={busy||!dirty}>Save AI settings</button></div>
      </div>}
      {locked&&<Feedback error={error} success={success}/>}
    </form></>;
}

export function SettingsPage({business,refresh,manager,support,user,whatsappLive}:{business:Business;refresh:()=>Promise<void>;manager:boolean;support:Support;user:User;whatsappLive:boolean}) {
  const [phone,setPhone]=useState(business.whatsapp),[alerts,setAlerts]=useState(business.whatsapp_alerts);
  const [zone,setZone]=useState(business.timezone),[notifications,setNotifications]=useState(business.notifications);
  const [team,setTeam]=useState<(User&{role:string;active:boolean})[]>([]),[email,setEmail]=useState(''),[name,setName]=useState('');
  const [hidden,setHidden]=useState<Section[]>(business.hidden_sections),[link,setLink]=useState('');
  const [current,setCurrent]=useState(''),[password,setPassword]=useState('');
  const [error,setError]=useState(''),[success,setSuccess]=useState(''),[busy,setBusy]=useState(false);
  const path=root(business.id), included=packSections[business.pack], owner=canManage(business);
  async function load(){setTeam(await api(path+'/members'));}
  useEffect(()=>{if(manager)void api<typeof team>(path+'/members').then(setTeam).catch(e=>setError(errorMessage(e)));},[path,manager]);
  async function run(task:()=>Promise<void>,message:string) {
    setBusy(true);setError('');setSuccess('');
    try{await task();setSuccess(message);}catch(e){setError(errorMessage(e));}
    finally{setBusy(false);}
  }
  const shown=included.filter(key=>!business.hidden_sections.includes(key));
  return <><PageTitle title="Settings" body={manager?'Manage workspace preferences, team access, and your password.':'Your plan, notifications and password.'}/><Feedback error={error} success={success}/>
    <section className="panel padded form-stack"><h2>Your plan</h2>
      <p>You are on the <strong>{packName[business.pack]}</strong> plan: content drafted for your approval, approved posts published on schedule,
        {shown.length?' plus '+shown.map(key=>sectionName[key].toLowerCase()).join(', ')+'.':'.'}</p>
      {!manager&&<p className="muted">To change your plan, turn features on or off, add a teammate or change the posting schedule, contact your account manager.</p>}
      {!manager&&<Contact support={support}/>}
    </section>
    <form className="panel padded form-stack section-gap" onSubmit={e=>{e.preventDefault();void run(async()=>{
      await api(path+'/settings','PUT',{timezone:zone,notifications});await refresh();},'Settings saved.');}}>
      <h2>Notifications</h2><div className="form-grid">
      {manager&&<label>Timezone<input value={zone} required onChange={e=>setZone(e.target.value)}/></label>}
      <label className="check-label"><input type="checkbox" checked={notifications} disabled={!owner} onChange={e=>setNotifications(e.target.checked)}/> Show notifications in the dashboard</label></div>
      {owner&&<button className="primary" disabled={busy}>Save</button>}</form>
    {owner&&<form className="panel padded form-stack section-gap" onSubmit={e=>{e.preventDefault();void run(async()=>{
      await api(path+'/whatsapp','PUT',{whatsapp:phone,whatsapp_alerts:alerts});await refresh();},'WhatsApp settings saved.');}}>
      <h2><MessageCircle size={19}/> WhatsApp</h2>
      <p className="muted">Get new drafts on WhatsApp with a link to approve, reject or ask for changes in one tap, without signing in. Enquiries, complaints and connection problems are sent too.</p>
      <div className="form-grid"><label>WhatsApp number<input type="tel" value={phone} placeholder="+91 98765 43210" onChange={e=>setPhone(e.target.value)}/></label>
        <label className="check-label"><input type="checkbox" checked={alerts} onChange={e=>setAlerts(e.target.checked)}/> Send me drafts and alerts on WhatsApp</label></div>
      {!whatsappLive&&<small className="muted">WhatsApp sending isn't switched on for this workspace yet; messages wait in a test outbox your account manager can see.</small>}
      <button className="button" disabled={busy}>Save WhatsApp settings</button></form>}
    {manager&&business.pack==='max'&&<form className="panel padded form-stack section-gap" onSubmit={e=>{e.preventDefault();void run(async()=>{
      await api(path+'/sections','PUT',{hidden});await refresh();},'Menu updated.');}}><h2>Sections</h2>
      <fieldset><legend>Sections in the menu</legend><div className="actions">{included.map(key=><label className="check-label" key={key}>
        <input type="checkbox" checked={!hidden.includes(key)} onChange={e=>setHidden(e.target.checked?hidden.filter(h=>h!==key):[...hidden,key])}/>{sectionName[key]}</label>)}</div></fieldset>
      <button className="button" disabled={busy}>Save sections</button></form>}
    {manager&&<div className="panel padded form-stack section-gap"><h2>Team access</h2>{team.map(person=><div className="account-row" key={person.id}>
      <div><strong>{person.name}</strong><small>{person.email} · {person.role}{person.active?'':' · invite not accepted yet'}</small></div>{person.role==='editor'&&
      <button className="danger-link" disabled={busy} onClick={()=>void run(async()=>{await api(path+'/members/'+person.id,'DELETE');await load();},'Collaborator removed.')}>Remove</button>}</div>)}
      <form className="form-stack" onSubmit={e=>{e.preventDefault();void run(async()=>{
        const added=await api<{link:{url:string}|null}>(path+'/members','POST',{email,name});setLink(added.link?.url??'');setEmail('');setName('');await load();},
        'Teammate added.');}}><div className="form-grid"><label>Teammate name<input value={name} onChange={e=>setName(e.target.value)} maxLength={120}/></label>
        <label>Teammate email<input type="email" value={email} onChange={e=>setEmail(e.target.value)} required/></label></div>
        <button className="button" disabled={busy}>Add editor</button></form>
      {link&&<CopyLink url={link} note="Send this one-time link to your teammate. It lets them set a password and expires in 7 days."/>}</div>}
    <form className="panel padded form-stack section-gap" onSubmit={e=>{e.preventDefault();void run(async()=>{
      await api('/api/auth/password','POST',{current,password});setCurrent('');setPassword('');},'Password changed. Other sessions were signed out.');}}>
      <h2><ShieldCheck size={19}/> Password</h2><div className="form-grid"><label>Current password<input type="password" autoComplete="current-password" value={current} onChange={e=>setCurrent(e.target.value)} required/></label>
      <label>New password<input type="password" autoComplete="new-password" minLength={12} value={password} onChange={e=>setPassword(e.target.value)} required/></label></div>
      <button className="button" disabled={busy}>Change password</button></form>
    <TwoFactor user={user}/></>;
}

/** How a client reaches their account manager. */
export function Contact({support}:{support:Support}) {
  const phone=support.phone.replace(/[^\d+]/g,'');
  if(!support.phone&&!support.email)return <p className="muted">Your account manager's contact details will appear here.</p>;
  return <div className="contact-card"><strong>{support.name||'Your account manager'}</strong>
    <div className="actions">{support.phone&&<a className="button small" href={'tel:'+phone}><Phone size={14}/> {support.phone}</a>}
      {support.phone&&<a className="button small" href={'https://wa.me/'+phone.replace('+','')} target="_blank" rel="noreferrer"><MessageCircle size={14}/> WhatsApp</a>}
      {support.email&&<a className="button small" href={'mailto:'+support.email}><Mail size={14}/> {support.email}</a>}</div></div>;
}

export function Analytics({snap}:{snap:Snapshot}) {
  type Row={id:number;topic:string;platform:keyof typeof platformName;published_at:string;values:Record<string,number>|null;collected_at:string|null};
  const [rows,setRows]=useState<Row[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState<number|null>(null);
  const path=root(snap.business.id)+'/analytics';
  const [overview,setOverview]=useState<AnalyticsOverview|null>(null);
  useEffect(()=>{let current=true;api<Row[]>(path).then(r=>{if(current)setRows(r);}).catch(e=>{if(current)setError(errorMessage(e));});
    api<AnalyticsOverview>(path+'/overview').then(o=>{if(current)setOverview(o);}).catch(()=>{});
    return()=>{current=false;};},[path]);
  // Averages such as watch time and skip rate don't add up across posts.
  const stats=rows.reduce<Record<string,number>>((all,row)=>{
    Object.entries(row.values??{}).forEach(([key,value])=>{if(typeof value==='number'&&!['avg_watch_seconds','skip_rate'].includes(key))all[key]=(all[key]??0)+value;});return all;
  },{});
  const months=Array.from({length:6},(_,i)=>{const d=new Date();d.setDate(1);d.setMonth(d.getMonth()-i);return d.toISOString().slice(0,7);});
  const [month,setMonth]=useState(months[1]);
  return <><PageTitle title="Analytics" body="Track publication and metrics reported by connected platforms."
    actions={<div className="actions"><select aria-label="Report month" value={month} onChange={e=>setMonth(e.target.value)}>{months.map(m=>
      <option key={m} value={m}>{new Intl.DateTimeFormat('en-GB',{month:'long',year:'numeric',timeZone:'UTC'}).format(new Date(m+'-01T00:00:00Z'))}</option>)}</select>
      <a className="button" href={root(snap.business.id)+'/report?month='+month} download><Download size={16}/> Monthly report (PDF)</a></div>}/>
    <Feedback error={error}/>
    <div className="metrics">{Object.entries({Published:snap.counts.published??0,...stats}).map(([key,value])=>
      <div className="metric compact-metric" key={key}><strong>{value.toLocaleString()}</strong><span className="metric-label capitalize">{metricName(key)}</span></div>)}</div>
    {overview&&<MetaOverview data={overview}/>}
    <div className="panel">{rows.length?<><div className="panel-head"><h2>Published posts</h2></div>
      {rows.map(row=><div className="analytics-row" key={row.id}><PlatformLabel platform={row.platform}/><div><strong>{row.topic}</strong>
        <small>{timeLabel(row.published_at,snap.business.timezone)}</small></div><div className="analytics-values">
          {Object.entries(row.values??{}).filter(([,value])=>typeof value==='number').map(([key,value])=><span key={key}>{value.toLocaleString()} {metricName(key)}</span>)}
          {!Object.keys(row.values??{}).length&&<small>Metrics unavailable</small>}</div>
        <button className="button small" disabled={busy!==null} onClick={async()=>{setBusy(row.id);setError('');try{await api(path+'/'+row.id,'POST');setRows(await api(path));}
          catch(e){setError(errorMessage(e));}finally{setBusy(null);}}}><RefreshCw size={14}/> Refresh</button></div>)}</>
      : <Empty title="No published posts yet" body="Once a post is published, available engagement metrics will appear here."/>}</div></>;
}

const HOURS_SOURCE={followers:'when your Instagram followers are most often online',past_posts:'when your best posts went out',
  default:'the usual times, until Meta reports when your followers are online'};

/** Account numbers, the followers' demographics and posting times, from Meta. */
function MetaOverview({data}:{data:AnalyticsOverview}) {
  const missing=data.accounts.filter(a=>!a.insights);
  const groups=([['age','Ages'],['gender','Gender'],['city','Cities'],['country','Countries']] as const).filter(([key])=>data.audience[key]?.length);
  const genderName=(label:string)=>({F:'Women',M:'Men',U:'Not given'} as Record<string,string>)[label]??label;
  return <>
    {missing.length>0&&<p className="warning-text section-gap">Reconnect {missing.map(a=>a.label).join(', ')} in Social accounts so Meta shares reach, saves, shares and who your followers are.</p>}
    {data.accounts.some(a=>a.history.length)&&<div className="metrics section-gap">{data.accounts.filter(a=>a.history.length).map(a=>{
      const known=a.history.filter(h=>typeof h.followers==='number'), last=known[known.length-1], change=last&&known.length>1?last.followers-known[0].followers:0;
      const latest=a.history[a.history.length-1];
      return <div className="metric compact-metric" key={a.id}><strong>{last?last.followers.toLocaleString():'—'}</strong>
        <span className="metric-label">{a.label} followers{change?` (${change>0?'+':''}${change.toLocaleString()} since ${new Date(known[0].day).toLocaleDateString('en-GB',{day:'numeric',month:'short'})})`:''}</span>
        {typeof latest.reach==='number'&&<small className="muted block">{latest.reach.toLocaleString()} reached on {new Date(latest.day).toLocaleDateString('en-GB',{day:'numeric',month:'short'})}</small>}</div>;})}</div>}
    {groups.length>0&&<div className="panel padded section-gap"><h2>Who follows you</h2><p className="muted">From Meta, for accounts with at least 100 followers. New posts and ads are written for this audience.</p>
      <div className="audience-grid">{groups.map(([key,title])=><div key={key}><strong>{title}</strong>{data.audience[key].map(([label,pct])=>
        <div className="audience-row" key={label}><span>{key==='gender'?genderName(label):label.split(',')[0]}</span><div className="budget-bar"><i style={{width:pct+'%'}}/></div><small>{pct}%</small></div>)}</div>)}</div></div>}
    <p className="muted section-gap">New posts are scheduled at {data.best_hours.map(hourLabel).join(', ')}: {HOURS_SOURCE[data.hours_source]}.</p>
  </>;
}

export function FormShell({children}:{children:ReactNode}) {return <div className="reading-width">{children}</div>;}
