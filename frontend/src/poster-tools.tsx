import {ChevronDown,ChevronUp,Copy,GripVertical,History,LayoutTemplate,Lock,Trash2} from 'lucide-react';
import {useCallback,useEffect,useState} from 'react';
import type {LayerKey,PosterDesign} from '../posters/poster.mjs';
import {allPlatforms,api,errorMessage,media,platformName,posterSize,root,type Platform,type Post} from './data';

import {withoutEmpty,type Selection} from './poster-checks';

export type Template = {id:number; name:string; direction:string; logo_id:number|null; design:PosterDesign};

/** What lies on what, the top one first. Drag a row, or use its arrows, to change it. */
export function Layers({layers,select,move}:{layers:{key:LayerKey;select:Selection;name:string;active:boolean;locked:boolean}[];
  select:(key:Selection)=>void; move:(key:LayerKey,side:'above'|'below',other:LayerKey)=>void}) {
  const [held,setHeld]=useState<LayerKey>(),[over,setOver]=useState<{key:LayerKey;side:'above'|'below'}>();
  const clear=()=>{setHeld(undefined);setOver(undefined);};
  return <fieldset className="poster-group"><legend>Layers</legend>
    <ol className="poster-layers">{layers.map((layer,i)=><li key={layer.key} draggable data-drop={held&&held!==layer.key&&over?.key===layer.key?over.side:undefined}
      className={(layer.active?'active':'')+(held===layer.key?' held':'')}
      onDragStart={e=>{e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',layer.name);setHeld(layer.key);}} onDragEnd={clear}
      onDragOver={e=>{if(!held)return;e.preventDefault();const box=e.currentTarget.getBoundingClientRect(),side=e.clientY<box.top+box.height/2?'above':'below';
        if(over?.key!==layer.key||over.side!==side)setOver({key:layer.key,side});}}
      onDrop={e=>{e.preventDefault();if(held&&over&&held!==over.key)move(held,over.side,over.key);clear();}}>
      <GripVertical size={14} aria-hidden="true"/><button type="button" className="layer-name" aria-pressed={layer.active} onClick={()=>select(layer.select)}>{layer.name}</button>
      {layer.locked&&<Lock size={13} aria-label="Locked in place"/>}
      <button type="button" className="icon-button" aria-label={'Bring '+layer.name+' forward'} title="Forward" disabled={i===0} onClick={()=>move(layer.key,'above',layers[i-1].key)}><ChevronUp size={15}/></button>
      <button type="button" className="icon-button" aria-label={'Send '+layer.name+' back'} title="Back" disabled={i===layers.length-1} onClick={()=>move(layer.key,'below',layers[i+1].key)}><ChevronDown size={15}/></button></li>)}</ol>
    <small className="muted">The top one covers those below it. Drag to change the order.</small></fieldset>;
}

/** Saved looks: use one on this poster, or save this poster's. */
export function Templates({businessId,current,apply}:{businessId:number; current:Omit<Template,'id'|'name'>; apply:(template:Template)=>void}) {
  const path=root(businessId)+'/poster-templates';
  const [list,setList]=useState<Template[]>([]),[chosen,setChosen]=useState(0),[name,setName]=useState('');
  const [note,setNote]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false),[sure,setSure]=useState(false);
  const load=useCallback(()=>api<Template[]>(path).then(setList).catch(e=>setError(errorMessage(e))),[path]);
  useEffect(()=>{void load();},[load]);
  const template=list.find(item=>item.id===chosen);
  async function run(task:()=>Promise<void>,done:string) {
    setBusy(true);setError('');setNote('');setSure(false);
    try{await task();await load();setNote(done);}catch(e){setError(errorMessage(e));}finally{setBusy(false);}
  }
  const save=()=>run(async()=>{
    // A template is for any post, so things on one image of a carousel go on all of them.
    const filled=withoutEmpty(current.design),design={...filled,images:filled.images?.map(item=>({...item,pages:null})),texts:filled.texts?.map(item=>({...item,pages:null}))};
    const saved=await api<Template>(path,'POST',{name:name.trim(),...current,design});setChosen(saved.id);setName('');
  },'Template saved. You can use it on any post.');
  return <fieldset className="poster-group"><legend>Templates</legend>
    {list.length>0&&<><div className="poster-row"><label>Use a template<select value={chosen} onChange={e=>{setChosen(+e.target.value);setSure(false);setNote('');}}><option value={0}>Choose…</option>
      {list.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label></div>
      {template&&<div className="actions"><button type="button" className="button small" disabled={busy} onClick={()=>{apply(template);setNote('Applied. Undo brings the old design back.');}}><LayoutTemplate size={14}/> Apply</button>
        <button type="button" className="button small" disabled={busy} onClick={()=>{if(!sure){setSure(true);return;}void run(async()=>{await api(path+'/'+template.id,'DELETE');setChosen(0);},'Template deleted.');}}><Trash2 size={14}/> {sure?'Confirm':'Delete'}</button></div>}</>}
    <label>Save this design as<input value={name} maxLength={60} placeholder="For example: Weekend offer" onChange={e=>setName(e.target.value)}
      onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();if(name.trim()&&!busy)void save();}}}/></label>
    <div className="actions"><button type="button" className="button small" disabled={busy||!name.trim()} onClick={()=>void save()}>
      {list.some(item=>item.name===name.trim())?'Replace template':'Save template'}</button></div>
    <small className="muted">Keeps the layout, colours, fonts, sizes, positions, logo, and added images and texts. The headline and main picture stay each post’s own.</small>
    {note&&<small role="status">{note}</small>}{error&&<small className="late" role="alert">{error}</small>}</fieldset>;
}

type Version = {id:number; media_ids:number[]; created_at:string};
/** The posters a post had before, to go back to one. */
export function PosterHistory({post,businessId,busy,when,restored}:{post:Post;businessId:number;busy:boolean;when:(at:string)=>string;restored:()=>Promise<void>}) {
  const path=root(businessId)+'/posts/'+post.id+'/poster/versions',images=post.media_ids.join();
  const [versions,setVersions]=useState<Version[]>([]),[error,setError]=useState(''),[working,setWorking]=useState(false);
  useEffect(()=>{let active=true;api<Version[]>(path).then(list=>{if(active)setVersions(list);}).catch(()=>{});return ()=>{active=false;};},[path,images]);
  if(!versions.length)return null;
  async function restore(id:number) {
    setWorking(true);setError('');
    try{await api(path+'/'+id,'POST',{revision:post.revision});await restored();}catch(e){setError(errorMessage(e));}finally{setWorking(false);}
  }
  return <details className="poster-history"><summary><History size={14}/> Earlier posters ({versions.length})</summary>
    <div className="poster-versions">{versions.map(version=><figure key={version.id}><a href={media(businessId,version.media_ids[0])} target="_blank" rel="noreferrer"><img loading="lazy" src={media(businessId,version.media_ids[0])} alt={'Poster from '+when(version.created_at)}/></a>
      <figcaption>{when(version.created_at)}</figcaption>
      <button type="button" className="button small" disabled={busy||working} onClick={()=>void restore(version.id)}>Use this one</button></figure>)}</div>
    {error&&<small className="late" role="alert">{error}</small>}</details>;
}

/** Make the same post, with its poster redrawn in the right shape, for other platforms. */
export function CopyPoster({post,businessId,busy,copied}:{post:Post;businessId:number;busy:boolean;copied:()=>Promise<void>}) {
  const [chosen,setChosen]=useState<Platform[]>([]),[working,setWorking]=useState(false),[note,setNote]=useState(''),[error,setError]=useState('');
  async function copy() {
    setWorking(true);setNote('');setError('');
    try {
      const {made,skipped}=await api<{made:{platform:Platform}[];skipped:{platform:Platform;reason:string}[]}>(root(businessId)+'/posts/'+post.id+'/poster/copy','POST',{revision:post.revision,platforms:chosen});
      if(made.length)setNote('New drafts for '+made.map(item=>platformName[item.platform]).join(', ')+' are in the approval queue. Look at each poster before approving.');
      if(skipped.length)setError(skipped.map(item=>platformName[item.platform]+': '+item.reason).join(' '));
      setChosen([]);await copied();
    } catch(e){setError(errorMessage(e));} finally{setWorking(false);}
  }
  return <details className="poster-history"><summary><Copy size={14}/> Copy to other platforms</summary>
    <div className="copy-platforms">{allPlatforms.filter(platform=>platform!==post.platform).map(platform=><label key={platform}><input type="checkbox" checked={chosen.includes(platform)} disabled={working}
      onChange={e=>setChosen(e.target.checked?[...chosen,platform]:chosen.filter(item=>item!==platform))}/>{platformName[platform]} <small className="muted">{posterSize[platform]}</small></label>)}</div>
    {!!post.creative.slides?.length&&chosen.includes('google_business')&&<small className="muted">Google Business takes one image, so it gets the cover only.</small>}
    <div className="actions"><button type="button" className="button small" disabled={busy||working||!chosen.length} onClick={()=>void copy()}>{working?'Making the posters…':'Make drafts'}</button></div>
    {note&&<small role="status">{note}</small>}{error&&<small className="late" role="alert">{error}</small>}</details>;
}
