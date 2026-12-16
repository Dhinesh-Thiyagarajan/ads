import {KeyRound} from 'lucide-react';
import {useState} from 'react';
import {api,errorMessage,type User} from './data';

/** Turn on sign-in codes from an authenticator app (Google Authenticator, Microsoft Authenticator and others). */
export function TwoFactor({user,onChange}:{user:User;onChange?:()=>void}) {
  const [enabled,setEnabled]=useState(!!user.totp_enabled);
  const [setup,setSetup]=useState<{secret:string;uri:string}>(),[code,setCode]=useState('');
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[success,setSuccess]=useState('');
  async function run(task:()=>Promise<void>,message:string) {
    setBusy(true);setError('');setSuccess('');
    try{await task();setSuccess(message);onChange?.();}catch(e){setError(errorMessage(e));}finally{setBusy(false);}
  }
  const grouped=setup?.secret.match(/.{1,4}/g)?.join(' ');
  return <section className="panel padded form-stack section-gap"><h2><KeyRound size={19}/> Two-step sign-in</h2>
    {enabled?<p>On. Signing in asks for a code from your authenticator app.</p>
      :<p className="muted">Add a 6-digit code from an authenticator app to every sign-in, so a stolen password isn't enough.{user.is_admin?' Strongly recommended for account managers.':''}</p>}
    {error&&<div className="error" role="alert">{error}</div>}{success&&<div className="success" role="status">{success}</div>}
    {!enabled&&!setup&&<button className="button" disabled={busy} onClick={()=>void run(async()=>setSetup(await api('/api/auth/2fa/setup','POST')),'')}>Set up two-step sign-in</button>}
    {!enabled&&setup&&<form className="form-stack" onSubmit={e=>{e.preventDefault();void run(async()=>{
      await api('/api/auth/2fa/enable','POST',{code});setEnabled(true);setSetup(undefined);setCode('');},'Two-step sign-in is on. Other devices were signed out.');}}>
      <ol className="instructions"><li>Open your authenticator app and add an account, choosing to enter a setup key.</li>
        <li>Enter this key: <code className="setup-key">{grouped}</code> (time-based). On a phone you can <a href={setup.uri}>open it in the app</a> directly.</li>
        <li>Type the 6-digit code the app shows.</li></ol>
      <label>Code<input inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]{6,7}" maxLength={7} required value={code} onChange={e=>setCode(e.target.value)}/></label>
      <div className="actions"><button className="primary" disabled={busy}>Turn on</button><button type="button" className="text-button" onClick={()=>setSetup(undefined)}>Cancel</button></div></form>}
    {enabled&&<form className="form-stack" onSubmit={e=>{e.preventDefault();void run(async()=>{
      await api('/api/auth/2fa/disable','POST',{code});setEnabled(false);setCode('');},'Two-step sign-in is off.');}}>
      <div className="form-grid"><label>Current code, to turn it off<input inputMode="numeric" autoComplete="one-time-code" maxLength={7} required value={code} onChange={e=>setCode(e.target.value)}/></label></div>
      <button className="button" disabled={busy}>Turn off</button></form>}
  </section>;
}
