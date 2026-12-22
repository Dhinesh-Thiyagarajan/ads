import {useState,type ReactNode} from 'react';
import {AlertTriangle, Check, Copy, Facebook, Info, Instagram, Layers, Linkedin, MapPin, Palette, PanelsTopLeft, Sparkles} from 'lucide-react';
import {AUTO_THEME, media, platformName, statusName, type Check as QualityCheck, type Platform, type Post, type Status, type ThemeChoice} from './data';

export const APP_NAME = 'TwoByte Ads';

export function Brand() {
  return <span className="brand"><img className="brand-mark" src="/assets/twobyte-mark.svg" alt="" width={52} height={28}/><span>{APP_NAME}</span></span>;
}
export function PlatformIcon({platform}:{platform:Platform}) {
  const Icon = {linkedin:Linkedin,instagram:Instagram,facebook:Facebook,google_business:MapPin}[platform];
  return <span className={'platform-icon '+platform} title={platformName[platform]}><Icon size={15}/></span>;
}
export function PlatformLabel({platform}:{platform:Platform}) {
  return <span className="platform-label"><PlatformIcon platform={platform}/>{platformName[platform]}</span>;
}
export function StatusPill({status}:{status:Status}) {
  return <span className={'pill '+status}><i/>{statusName[status]}</span>;
}
export function PageTitle({title,body,actions}:{title:string;body:string;actions?:ReactNode}) {
  return <div className="page-title"><div><h1>{title}</h1><p>{body}</p></div>{actions && <div className="actions">{actions}</div>}</div>;
}
export function Empty({title,body,action}:{title:string;body:string;action?:ReactNode}) {
  return <div className="empty"><div className="empty-icon"><PanelsTopLeft size={24}/></div><h3>{title}</h3><p>{body}</p>{action}</div>;
}
export function Creative({post,businessId}:{post:Post;businessId:number}) {
  return post.media_ids[0]
    ? <span className="creative-wrap"><img className="creative" alt={post.creative.headline || post.topic} src={media(businessId,post.media_ids[0])}/>
      {post.media_ids.length>1&&<span className="slide-count" title={post.media_ids.length+' slides'}><Layers size={13}/>{post.media_ids.length}</span>}</span>
    : <div className={'creative placeholder '+post.platform}><Sparkles size={22}/><span>{post.topic}</span></div>;
}
/** Automatic checks on a draft (invented prices, promises, other phone numbers…). */
export function Checks({checks,compact=false}:{checks?:QualityCheck[];compact?:boolean}) {
  if(!checks?.length)return null;
  const serious=checks.filter(c=>c.level==='problem').length;
  const warnings=checks.filter(c=>c.level==='warning').length;
  if(compact)return serious?<span className="check-badge problem" title={checks.map(c=>c.message).join('\n')}><AlertTriangle size={13}/> {serious} to fix</span>
    :warnings?<span className="check-badge" title={checks.map(c=>c.message).join('\n')}><AlertTriangle size={13}/> {warnings} to check</span>:null;
  return <ul className="checks">{checks.map((c,i)=><li key={i} className={c.level}>{c.level==='info'?<Info size={14}/>:<AlertTriangle size={14}/>}{c.message}</li>)}</ul>;
}
/** A one-time sign-in link with a copy button. */
export function CopyLink({url,note}:{url:string;note:string}) {
  const [copied,setCopied]=useState(false);
  return <div className="copy-link"><small>{note}</small><div className="copy-row"><input readOnly value={url} aria-label="One-time link" onFocus={e=>e.target.select()}/>
    <button type="button" className="button small" onClick={()=>void navigator.clipboard.writeText(url).then(()=>setCopied(true))}>
      {copied?<><Check size={14}/> Copied</>:<><Copy size={14}/> Copy</>}</button></div></div>;
}

/** Choose the art style of the poster artwork. Each option is a card with what the style looks like. */
export function ThemePicker({themes,value,onChange,extra=[],disabled=false}:{themes:ThemeChoice[];value:string;onChange:(key:string)=>void;
  extra?:ThemeChoice[];disabled?:boolean}) {
  const options=[...extra,{key:AUTO_THEME,label:'Automatic',description:'Each post\'s design direction picks the style.'},...themes];
  return <div className="theme-grid" role="radiogroup" aria-label="Image theme">
    {options.map(theme=><label key={theme.key} className={'theme-option'+(value===theme.key?' selected':'')}>
      <input type="radio" name="image-theme" value={theme.key} checked={value===theme.key} disabled={disabled} onChange={()=>onChange(theme.key)}/>
      <strong><Palette size={14}/> {theme.label}</strong><small>{theme.description}</small></label>)}
  </div>;
}
