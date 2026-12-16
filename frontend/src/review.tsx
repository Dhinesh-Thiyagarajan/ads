import {Check, Layers, MessageSquareText, X} from 'lucide-react';
import {useEffect,useState} from 'react';
import {api,errorMessage,platformName,timeLabel,type Check as QualityCheck,type Platform,type Status} from './data';
import {Brand,Checks,PlatformLabel} from './common';
import {REJECT_REASONS} from './overview';

type ReviewPost = {id:number;revision:number;platform:Platform;topic:string;caption:string;hashtags:string[];scheduled_at:string|null;
  status:Status;checks:QualityCheck[];images:string[]};
type Opened = {business:string;timezone:string;expires_at:string;posts:ReviewPost[]};

export function reviewToken() {
  const match=location.hash.match(/^#review=([A-Za-z0-9_-]{20,100})$/);
  return match?match[1]:'';
}

/** Opened from a WhatsApp link: approve, reject or ask for changes without signing in. */
export function ReviewLink({token}:{token:string}) {
  const [data,setData]=useState<Opened>(),[error,setError]=useState('');
  const [done,setDone]=useState<Record<number,string>>({});
  const [mode,setMode]=useState<Record<number,'reject'|'change'|undefined>>({});
  const [text,setText]=useState<Record<number,string>>({});
  const [busy,setBusy]=useState<number|null>(null),[slide,setSlide]=useState<Record<number,number>>({});
  useEffect(()=>{void api<Opened>('/api/review/open','POST',{token}).then(setData).catch(e=>setError(errorMessage(e)));},[token]);
  async function decide(post:ReviewPost,decision:'approve'|'reject'|'change') {
    setBusy(post.id);setError('');
    try {
      await api('/api/review/decide','POST',{token,post_id:post.id,revision:post.revision,decision,reason:text[post.id]??''});
      setDone(d=>({...d,[post.id]:{approve:'Approved',reject:'Rejected',change:'Changes requested: a new version is being made'}[decision]}));
    } catch(e){setError(errorMessage(e));}
    finally{setBusy(null);}
  }
  const open=data?.posts.filter(p=>p.status==='awaiting_approval'&&!done[p.id]).length??0;
  return <div className="review-page">
    <header><Brand/>{data&&<span>{data.business}</span>}</header>
    <main>
      {error&&<div className="error" role="alert">{error}</div>}
      {!data&&!error&&<p className="muted">Opening your drafts…</p>}
      {data&&<><h1>{open?`${open} ${open===1?'post needs':'posts need'} your OK`:'All done. Thank you!'}</h1>
        <p className="muted">Link valid until {timeLabel(data.expires_at,data.timezone)}.</p>
        {data.posts.map(post=>{
          const index=slide[post.id]??0;
          const state=done[post.id]??(post.status!=='awaiting_approval'?{approved:'Approved',scheduled:'Approved and scheduled',rejected:'Rejected',generating:'Being rewritten'}[post.status as string]??'Already handled':'');
          return <article key={post.id} className="panel review-item">
            {post.images.length>0&&<div className="review-image"><img src={post.images[index]} alt={post.topic}/>
              {post.images.length>1&&<div className="slide-dots"><Layers size={14}/>{post.images.map((_,i)=><button key={i} aria-label={'Slide '+(i+1)}
                className={i===index?'on':''} onClick={()=>setSlide(s=>({...s,[post.id]:i}))}/>)}</div>}</div>}
            <div className="review-body"><div className="between"><PlatformLabel platform={post.platform}/>
              <small>{post.scheduled_at?timeLabel(post.scheduled_at,data.timezone):'No date yet'}</small></div>
              <h2>{post.topic}</h2><p className="caption">{post.caption}</p>
              {post.hashtags.length>0&&<p className="muted">{post.hashtags.join(' ')}</p>}
              <Checks checks={post.checks}/>
              {state?<div className="success">{state}</div>:mode[post.id]?<div className="form-stack">
                {mode[post.id]==='reject'&&<div className="chips">{REJECT_REASONS.map(r=><button key={r} className={'chip'+(text[post.id]===r?' selected':'')} onClick={()=>setText(t=>({...t,[post.id]:r}))}>{r}</button>)}</div>}
                <textarea rows={3} maxLength={500} placeholder={mode[post.id]==='change'?'What should change? For example: shorter, mention Saturday classes':'Why? (optional)'}
                  value={text[post.id]??''} onChange={e=>setText(t=>({...t,[post.id]:e.target.value}))}/>
                <div className="actions"><button className="primary" disabled={busy!==null||(mode[post.id]==='change'&&!(text[post.id]??'').trim())}
                  onClick={()=>void decide(post,mode[post.id]!)}>{mode[post.id]==='change'?'Send changes':'Reject'}</button>
                  <button className="text-button" onClick={()=>setMode(m=>({...m,[post.id]:undefined}))}>Back</button></div></div>
              :<div className="review-actions"><button className="primary" disabled={busy!==null} onClick={()=>void decide(post,'approve')}><Check size={18}/> {post.checks.some(c=>c.level==='problem')?'Approve anyway':'Approve'}</button>
                <button className="button" disabled={busy!==null} onClick={()=>setMode(m=>({...m,[post.id]:'change'}))}><MessageSquareText size={18}/> Change</button>
                <button className="button" disabled={busy!==null} onClick={()=>setMode(m=>({...m,[post.id]:'reject'}))}><X size={18}/> Reject</button></div>}
            </div></article>;})}
        <p className="muted small">Approved posts publish at the time shown on {Array.from(new Set(data.posts.map(p=>platformName[p.platform]))).join(', ')}. To edit a post yourself, sign in to your workspace.</p></>}
    </main></div>;
}
