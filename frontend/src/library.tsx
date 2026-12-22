import {Archive, Check, ImagePlus, Save} from 'lucide-react';
import {useCallback,useEffect,useState} from 'react';
import {AUTO_THEME,api,defaultBrandKit,errorMessage,media,root,type BrandKit,type LibraryPhoto,type Snapshot} from './data';
import {Empty,PageTitle} from './common';

const FONT_NAMES:Record<BrandKit['font'],string> = {sans:'Clean sans-serif', serif:'Classic serif', rounded:'Friendly rounded', condensed:'Bold condensed'};
const FONT_STACKS:Record<BrandKit['font'],string> = {sans:'Arial,"Helvetica Neue",sans-serif', serif:'Georgia,"Times New Roman",serif',
  rounded:'"Trebuchet MS",Verdana,sans-serif', condensed:'"Arial Narrow","Roboto Condensed",Impact,sans-serif'};

function useLibrary(businessId:number) {
  const [photos,setPhotos]=useState<LibraryPhoto[]>([]),[next,setNext]=useState<number|null>(null),[error,setError]=useState('');
  const load=useCallback(async(before=0)=>{
    try {
      const page=await api<{media:LibraryPhoto[];next:number|null}>(root(businessId)+'/media?kind=library'+(before?'&before='+before:''));
      setPhotos(old=>before?[...old,...page.media]:page.media);setNext(page.next);
    } catch(e){setError(errorMessage(e));}
  },[businessId]);
  useEffect(()=>{void load();},[load]);
  return {photos,next,error,setError,load};
}

/** Pick photos from the library for a post, in order. */
export function LibraryPicker({businessId,limit,choose}:{businessId:number;limit:number;selected?:number[];choose:(ids:number[])=>void}) {
  const {photos,error}=useLibrary(businessId);
  const [chosen,setChosen]=useState<number[]>([]);
  function toggle(id:number) {
    setChosen(c=>c.includes(id)?c.filter(x=>x!==id):limit===1?[id]:c.length<limit?[...c,id]:c);
  }
  return <div className="library-picker panel padded">
    {error&&<div className="error">{error}</div>}
    {photos.length?<div className="photo-grid small">{photos.map(photo=><button type="button" key={photo.id} className={'photo'+(chosen.includes(photo.id)?' chosen':'')}
      onClick={()=>toggle(photo.id)} aria-pressed={chosen.includes(photo.id)}><img src={media(businessId,photo.id)} alt={photo.label||'Library photo'}/>
      {chosen.includes(photo.id)&&<b>{chosen.indexOf(photo.id)+1}</b>}</button>)}</div>
      :<p className="muted">No photos yet. Add them in Brand & media.</p>}
    <div className="actions"><button type="button" className="button small" disabled={!chosen.length} onClick={()=>choose(chosen)}><Check size={14}/> Use {chosen.length||''} {chosen.length===1?'photo':'photos'}</button>
      <small className="muted">{limit>1?`Up to ${limit}, in the order you pick them.`:'One photo.'}</small></div>
  </div>;
}

/** The client's own photos and the brand kit that shapes every poster. */
export function BrandMedia({snap,refresh}:{snap:Snapshot;refresh:()=>Promise<void>}) {
  const id=snap.business.id;
  const {photos,next,error,setError,load}=useLibrary(id);
  const [kit,setKit]=useState<BrandKit>({...defaultBrandKit,...snap.profile.brand_kit});
  const [busy,setBusy]=useState(false),[success,setSuccess]=useState('');
  const saved=JSON.stringify({...defaultBrandKit,...snap.profile.brand_kit})===JSON.stringify(kit);
  async function run(task:()=>Promise<void>,message:string) {
    setBusy(true);setError('');setSuccess('');
    try{await task();setSuccess(message);}catch(e){setError(errorMessage(e));}finally{setBusy(false);}
  }
  async function upload(files:FileList|null) {
    if(!files?.length)return;
    await run(async()=>{
      for(const file of Array.from(files).slice(0,20)){const body=new FormData();body.set('file',file);await api(root(id)+'/media/library','POST',body);}
      await load();
    },files.length===1?'Photo added.':`${Math.min(files.length,20)} photos added.`);
  }
  return <><PageTitle title="Brand & media" body="Your photos and the look of every poster."/>
    {error&&<div className="error" role="alert">{error}</div>}{success&&<div className="success" role="status">{success}</div>}
    <form className="panel padded form-stack" onSubmit={e=>{e.preventDefault();void run(async()=>{await api(root(id)+'/brand-kit','PUT',kit);await refresh();},'Brand kit saved. New posters will use it.');}}>
      <h2>Brand kit</h2>
      <div className="form-grid">
        <label>Poster font<select value={kit.font} onChange={e=>setKit({...kit,font:e.target.value as BrandKit['font']})}>
          {Object.entries(FONT_NAMES).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select>
          <span className="font-sample" style={{fontFamily:FONT_STACKS[kit.font]}}>Admissions open for the new batch</span></label>
        <label>Poster artwork<select value={kit.artwork} onChange={e=>setKit({...kit,artwork:e.target.value as BrandKit['artwork']})}>
          <option value="ai">AI-made images</option><option value="library">My photos (AI when the library is empty)</option><option value="mixed">Half my photos, half AI</option></select>
          <small className="muted">Real photos of your place and people usually do better than generated ones.</small></label>
        <label>Call to action on every poster<input maxLength={60} value={kit.default_cta} placeholder="Leave empty to let each post choose" onChange={e=>setKit({...kit,default_cta:e.target.value})}/></label>
        <label>Default image theme<select value={kit.theme} onChange={e=>setKit({...kit,theme:e.target.value})}>
          <option value={AUTO_THEME}>Automatic (from each post's design direction)</option>
          {snap.image_themes.map(t=><option key={t.key} value={t.key}>{t.label}</option>)}</select>
          <small className="muted">{snap.image_themes.find(t=>t.key===kit.theme)?.description??'The art style of new posters, unless a plan picks another.'}</small></label>
        <label className="check-label"><input type="checkbox" checked={kit.show_contact} onChange={e=>setKit({...kit,show_contact:e.target.checked})}/> Show phone or website on posters</label>
      </div>
      <p className="muted">Colours and logo come from the Business profile.</p>
      <button className="primary" disabled={busy||saved}><Save size={16}/> Save brand kit</button>
    </form>
    <section className="panel padded form-stack section-gap"><div className="between"><h2>Photo library</h2>
      <label className="upload-button"><ImagePlus size={16}/> Add photos<input type="file" multiple accept="image/png,image/jpeg,image/webp" aria-label="Add photos" onChange={e=>void upload(e.target.files)}/></label></div>
      <p className="muted">Photos of your classrooms, team, students' work or products. They can be used as poster artwork or put on a post as they are. JPEG, PNG or WebP up to 10 MB.</p>
      {photos.length?<div className="photo-grid">{photos.map(photo=><figure key={photo.id} className="photo">
        <img src={media(id,photo.id)} alt={photo.label||'Library photo'} loading="lazy"/>
        <figcaption><input aria-label="Photo name" defaultValue={photo.label} maxLength={120} onBlur={e=>{
          if(e.target.value!==photo.label)void run(()=>api(root(id)+'/media/'+photo.id,'PUT',{label:e.target.value,archived:false}),'Name saved.');}}/>
          <small>{photo.used_count?`Used ${photo.used_count}×`:'Not used yet'}</small>
          <button type="button" className="icon-button" aria-label="Remove from library" title="Remove from library" disabled={busy}
            onClick={()=>void run(async()=>{await api(root(id)+'/media/'+photo.id,'PUT',{label:photo.label,archived:true});await load();},'Photo removed from the library.')}><Archive size={15}/></button></figcaption>
      </figure>)}</div>:<Empty title="No photos yet" body="Add a few real photos to use them on posters."/>}
      {next!==null&&<div className="center-row"><button className="button" onClick={()=>void load(next)}>Show more</button></div>}
    </section></>;
}
