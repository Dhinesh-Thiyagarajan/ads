/// <reference types="vite/client" />
import {Copy,ImagePlus,Images,MoveDown,MoveUp,Redo2,RotateCcw,Scissors,Trash2,TriangleAlert,Type,Undo2} from 'lucide-react';
import {useCallback,useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {flushSync} from 'react-dom';
import {applyDesign,applyFonts,designFonts,fitText,fontChoices,fontFaces,markup,posterClass,type LayerKey,type PartDesign,type PosterDesign,type PosterImage,type PosterPart,type PosterShape,type PosterText,type Removable} from '../posters/poster.mjs';
import posterCSS from '../posters/poster.css?raw';
import {api,creativeDirections,errorMessage,media,root as businessPath} from './data';
import {LibraryPicker} from './library';
import {alignmentLines,extent,extraDesign,extraOf,findProblems,hex,partOf,isBehind,layerOf,layersOf,moveLayer,readable,setBehind,snap,topLayer,wayClear,withoutEmpty,withoutExtra,wordBox,wordKeys,type Box,type ExtraKey,type Problem,type Selection} from './poster-checks';
import {Layers,Templates,type Template} from './poster-tools';

type Layout = {direction:string; name:string; primary:string; secondary:string; headline:string; support:string; cta:string;
  contact:string; font:string; counter:string; design:PosterDesign|null};
type Source = {revision:number; width:number; height:number; logo_id:number|null; brand_logo_id:number|null; art_id:number; name:string|null; contact:string|null; pages:Layout[]};
type TextKey = 'name'|'headline'|'support'|'cta'|'contact';
/** Everything the editor can change. A null name, contact line or logo follows the business profile. */
type Draft = {pages:{headline:string;support:string}[]; cta:string; name:string|null; contact:string|null; art_id:number; logo_id:number|null; direction:string; design:PosterDesign};
type Values = PartDesign&Omit<Partial<PosterImage>,'media_id'>&Omit<Partial<PosterText>,'text'>;
const MAX_EXTRAS = 8;
const partDesign = (design:PosterDesign|undefined,key:Selection):Values|undefined => extraOf(key)?extraDesign(design,key):design?.elements?.[key as PosterPart];
const NOTES:{label:string;note:PosterText}[] = [
  {label:'Text',note:{text:'Your text'}}, {label:'Offer badge',note:{text:'50%\nOFF',shape:'burst',rotate:-8}}, {label:'New',note:{text:'New',shape:'pill'}},
  {label:'Price',note:{text:'₹499',shape:'circle',size:1.2}}, {label:'Phone',note:{text:'Call 98765 43210',shape:'box',size:.8}}];
const shapes:Record<PosterShape,string> = {plain:'None',pill:'Rounded',box:'Box',circle:'Circle',burst:'Starburst'};

const parts:Record<PosterPart,{label:string;text:TextKey;limit:number}> = {
  logo:{label:'Logo & name',text:'name',limit:120}, headline:{label:'Headline',text:'headline',limit:94},
  support:{label:'Supporting text',text:'support',limit:240}, cta:{label:'Button',text:'cta',limit:110}, contact:{label:'Contact line',text:'contact',limit:200},
};
const partKeys = Object.keys(parts) as PosterPart[];
const movable = (key:Selection|null):key is PosterPart => !!key&&key in parts;
/** What removing a selection takes off the poster. The logo part is a picture and a name. */
const removes = (key:Selection):Removable[] => key==='logo'?['mark','name']:extraOf(key)?[]:[key as Removable];
/** The layout's coloured area, by what it looks like. Wide posters have it down one side. */
function panelName(direction:string,wide:boolean) {
  if(wide)return 'Colour block';
  return ({photographic:'Bottom banner',coaching:'Bottom banner',editorial:'Line',infographic:'Grid'} as Record<string,string>)[direction]??'Colour block';
}
/** Layouts with a second coloured area, besides the background behind the text. */
const secondColour = ['illustrated','split','coaching','technology','collage','corporate'];
const fontFiles = import.meta.glob<string>('../posters/fonts/*.woff2',{eager:true,query:'?url&no-inline',import:'default'});
const FONT_CSS = fontFaces(Object.keys(fontChoices),file=>new URL(fontFiles['../posters/fonts/'+file],location.origin).href);
/** The way a layout's coloured area is resized: by its top edge, its left edge, or only with the slider. */
const panelEdge = (direction:string|undefined,wide:boolean) =>
  wide||['split','technology','corporate'].includes(direction??'')?'w':['photographic','illustrated','coaching'].includes(direction??'')?'n':'none';
const within = (value:number,low:number,high:number) => Math.round(Math.max(low,Math.min(high,value))*100)/100;
const area = (box:Box) => (box.right-box.left)*(box.bottom-box.top);
const HANDLES = ['nw','ne','sw','se','n','e','w'];
const EDIT_CSS = `
  [data-el]{cursor:move;touch-action:none;user-select:none;-webkit-user-select:none}
  [data-part]{cursor:pointer;user-select:none;-webkit-user-select:none}
  .poster .geometry{pointer-events:auto}

  [contenteditable]{white-space:pre-wrap;cursor:text;user-select:text;-webkit-user-select:text;outline:none}
  #frame,#guide-x,#guide-y{position:fixed;z-index:20;pointer-events:none;display:none}
  #frame{border:4px solid #2684ff;border-radius:6px}
  #frame[data-locked]{border-style:dashed}
  [data-text]:empty{min-width:1em}
  #frame i{position:absolute;display:none;width:34px;height:34px;background:#fff;border:5px solid #2684ff;border-radius:50%;pointer-events:auto;touch-action:none}
  #frame[data-handles~=nw] .nw,#frame[data-handles~=ne] .ne,#frame[data-handles~=sw] .sw,#frame[data-handles~=se] .se,
  #frame[data-handles~=n] .n,#frame[data-handles~=e] .e,#frame[data-handles~=w] .w{display:block}
  #frame .nw,#frame .ne,#frame .n{top:-10px}#frame .sw,#frame .se{bottom:-10px}
  #frame .nw,#frame .sw,#frame .w{left:-10px}#frame .ne,#frame .se,#frame .e{right:-10px}
  #frame .n{left:calc(50% - 32px);width:64px;height:24px;border-radius:12px;cursor:ns-resize}
  #frame .e,#frame .w{top:calc(50% - 32px);height:64px;width:24px;border-radius:12px;cursor:ew-resize}
  #frame .nw,#frame .se{cursor:nwse-resize}#frame .ne,#frame .sw{cursor:nesw-resize}
  #guide-x{left:50%;top:0;bottom:0;border-left:3px dashed #ff3d8b}
  #guide-y{top:50%;left:0;right:0;border-top:3px dashed #ff3d8b}`;

export function PosterEditor({businessId,path,done,cancel}:{businessId:number;path:string;done:()=>Promise<void>;cancel:()=>void}) {
  const [source,setSource]=useState<Source>(),[draft,setDraft]=useState<Draft>(),[page,setPage]=useState(0);
  const [selected,setSelected]=useState<Selection|null>(null),[history,setHistory]=useState<Draft[]>([]),[future,setFuture]=useState<Draft[]>([]);
  const [problems,setProblems]=useState<Problem[]>([]),[working,setWorking]=useState('');
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[fit,setFit]=useState(''),[scale,setScale]=useState(0);
  const [picking,setPicking]=useState<'art'|'extra'|'note'|''>('');
  const [loaded,setLoaded]=useState(0),[shown,setShown]=useState<Record<string,string|undefined>>({});
  const stage=useRef<HTMLDivElement>(null),frame=useRef<HTMLIFrameElement>(null);
  const lastChange=useRef({key:'',at:0});

  useEffect(()=>{
    let active=true;
    api<Source>(path+'/poster').then(data=>{
      if(!active)return;
      setSource(data);
      setDraft({pages:data.pages.map(({headline,support})=>({headline,support})),cta:data.pages[data.pages.length-1].cta,
        name:data.name,contact:data.contact,art_id:data.art_id,logo_id:data.logo_id,direction:data.pages[0].direction,design:data.pages[0].design??{}});
    }).catch(e=>{if(active)setError(errorMessage(e));});
    return ()=>{active=false;};
  },[path]);

  /** Change the draft. Quick changes to the same thing (typing, dragging a slider) are one undo step. */
  const change=useCallback((key:string,update:(draft:Draft)=>Draft)=>{
    const now=Date.now(),same=lastChange.current.key===key&&now-lastChange.current.at<900;
    lastChange.current={key,at:now};
    setFuture(list=>list.length?[]:list);
    setDraft(current=>{
      if(!current)return current;
      if(!same)setHistory(list=>list[list.length-1]===current?list:[...list.slice(-49),current]);
      return update(current);
    });
  },[]);
  const undo=useCallback(()=>{
    lastChange.current={key:'',at:0};
    if(!history.length||!draft)return;
    setDraft(history[history.length-1]);setHistory(history.slice(0,-1));setFuture([...future,draft]);
  },[history,future,draft]);
  const redo=useCallback(()=>{
    lastChange.current={key:'',at:0};
    if(!future.length||!draft)return;
    setDraft(future[future.length-1]);setFuture(future.slice(0,-1));setHistory([...history,draft]);
  },[history,future,draft]);
  const setPart=useCallback((part:Selection,values:Values,key=part+Object.keys(values).join())=>change(key,d=>({...d,design:{...d.design,
    ...(extraOf(part)?{[extraOf(part)!.list]:d.design[extraOf(part)!.list]?.map((item,i)=>i===extraOf(part)!.index?{...item,...values}:item)}
      :{elements:{...d.design.elements,[part]:{...partDesign(d.design,part),...values}}})}})),[change]);
  const setText=useCallback((key:TextKey|ExtraKey,value:string)=>change('text'+key+page,d=>extraOf(key)
    ?{...d,design:{...d.design,texts:d.design.texts?.map((note,i)=>i===extraOf(key)!.index?{...note,text:value}:note)}}:key==='headline'||key==='support'
    ?{...d,pages:d.pages.map((p,i)=>i===page?{...p,[key]:value}:p)}:{...d,[key]:value}),[change,page]);

  /** Take parts off the poster, or put them back. */
  const setHidden=useCallback((keys:Removable[],hide:boolean)=>change('hide'+keys.join()+hide,d=>{
    const others=(d.design.hidden??[]).filter(key=>!keys.includes(key));
    return {...d,design:{...d.design,hidden:hide?[...others,...keys]:others}};
  }),[change]);

  /** Take what is selected off the poster. An added thing goes for good; the layout's own parts can be put back. */
  const remove=useCallback((key:Selection)=>{
    const extra=extraOf(key);
    if(!extra){setHidden(removes(key),true);return;}
    change('remove'+Date.now(),d=>({...d,design:withoutExtra(d.design,key as ExtraKey)}));setSelected(null);
  },[change,setHidden]);

  const direction=draft?.direction;
  const layout=useMemo(()=>source&&{...source.pages[page],direction:direction??source.pages[page].direction},[source,page,direction]);
  const last=!!source&&page===source.pages.length-1;
  const text=useCallback((key:TextKey|ExtraKey)=>{
    if(!draft||!layout||!source)return '';
    if(extraOf(key))return draft.design.texts?.[extraOf(key)!.index]?.text??'';
    if(key==='headline'||key==='support')return draft.pages[page][key];
    // On a carousel only the cover and the last image have the button.
    if(key==='cta')return page===0||last?draft.cta:'';
    return draft[key as 'name'|'contact']??layout[key as 'name'|'contact'];
  },[draft,layout,source,page,last]);

  // The poster is drawn at full size in a frame, so its layout rules match the final image, and scaled down to fit.
  useLayoutEffect(()=>{
    if(!source||!stage.current)return;
    const measure=()=>setScale((stage.current?.clientWidth??0)/source.width);
    measure();
    const observer=new ResizeObserver(measure);observer.observe(stage.current);
    return ()=>observer.disconnect();
  },[source]);
  const [html,setHTML]=useState(''),artId=draft?.art_id,logoId=draft?.logo_id??source?.brand_logo_id;
  const imageIds=(draft?.design.images??[]).map(image=>image.media_id).join(),textCount=draft?.design.texts?.length??0;
  useEffect(()=>{
    if(!source||!layout||!artId)return;
    setHTML(markup({...layout,editing:true,page,design:{texts:Array.from({length:textCount},()=>({text:''}))},art:media(businessId,artId),
      logo:logoId?media(businessId,logoId):null,
      images:imageIds?imageIds.split(',').map(id=>media(businessId,+id)):[]},posterCSS+FONT_CSS+EDIT_CSS)
      .replace('</main>','</main><div id="guide-x"></div><div id="guide-y"></div><div id="frame">'+HANDLES.map(name=>`<i class="${name}" data-handle="${name}"></i>`).join('')+'</div>'));
  },[source,layout,businessId,artId,logoId,imageIds,textCount,page]);

  // Redraw the frame from the draft: text first, then fitting, then the manual changes, as the renderer does.
  useLayoutEffect(()=>{
    const doc=frame.current?.contentDocument;
    if(!doc?.querySelector('.poster')||!draft||!loaded)return;
    doc.querySelector('.poster')?.setAttribute('style',doc.querySelector('.poster')?.getAttribute('data-style')??'');
    doc.querySelector('.poster')?.setAttribute('class',posterClass(layout?.direction??'',draft.design));
    for(const element of doc.querySelectorAll<HTMLElement>('[data-text]')) {
      const value=text(element.dataset.text as TextKey|ExtraKey);
      if(element.textContent!==value)element.textContent=value;
    }
    for(const key of partKeys) {
      const element=partOf(doc,key);if(!element)continue;
      const editing=!!element.querySelector('[contenteditable]')||element.hasAttribute('contenteditable');
      element.removeAttribute('style');
      if(key!=='logo'&&!text(parts[key].text)&&!editing)element.style.display='none';
    }
    for(const element of doc.querySelectorAll('.art,.art > .subject,.art-fragment,.geometry,.copy,footer,.extra,.note'))element.removeAttribute('style');

    applyFonts(designFonts(draft.design),doc);
    try{fitText(doc);setFit('');}catch(e){setFit(errorMessage(e));}
    applyDesign(draft.design,doc);
    const colours:Record<string,string|undefined>={};
    for(const key of partKeys) {
      const element=partOf(doc,key);if(!element)continue;
      const style=getComputedStyle(element);
      colours[key+'.color']=hex(style.color);colours[key+'.fill']=hex(style.backgroundColor);
    }
    const colourOf=(selector:string)=>{const found=doc.querySelector(selector);return found?hex(getComputedStyle(found).backgroundColor):undefined;};
    for(const [i] of (draft.design.texts??[]).entries()) {
      const note=partOf(doc,`text-${i}`);if(!note)continue;
      const style=getComputedStyle(note);
      colours[`text-${i}.color`]=hex(style.color);colours[`text-${i}.fill`]=hex(style.backgroundColor);
    }
    const direction=layout?.direction;
    colours.art=colourOf('.art');
    colours.background=colourOf(direction==='photographic'?'.geometry':direction==='collage'?'.copy':'.poster');
    colours.panel=colourOf(direction==='collage'?'.poster':'.geometry');
    setShown(old=>JSON.stringify(old)===JSON.stringify(colours)?old:colours);
    const box=doc.getElementById('frame'),target=selected&&partOf(doc,selected);
    if(box) {
      if(target&&target.getClientRects().length) {
        const locked=!!partDesign(draft.design,selected)?.locked;
        box.toggleAttribute('data-locked',locked);
        box.dataset.handles=locked?'':selected==='panel'?panelEdge(direction,source!.width>=source!.height*1.2)
          :'nw ne sw se'+(selected==='headline'||selected==='support'||extraOf(selected)?.list==='texts'?' e':'');
        // Kept on the poster, so the frame also shows around a picture that fills it.
        const rect=extent(target),left=Math.max(0,rect.left-10),top=Math.max(0,rect.top-10);
        Object.assign(box.style,{display:'block',left:left+'px',top:top+'px',width:Math.min(source!.width,rect.right+10)-left+'px',
          height:Math.min(source!.height,rect.bottom+10)-top+'px'});
      } else box.style.display='none';
    }
  },[draft,loaded,selected,text,layout,source]);

  // Look for mistakes once the poster has been still for a moment.
  useEffect(()=>{
    const timer=setTimeout(()=>{
      const doc=frame.current?.contentDocument;
      if(!doc?.querySelector('.poster')||!draft||!loaded||!source)return;
      const found=findProblems(doc,draft.design,source.width,source.height);
      setProblems(old=>JSON.stringify(old)===JSON.stringify(found)?old:found);
    },350);
    return ()=>clearTimeout(timer);
  },[draft,loaded,source,html]);

  // Pointer and keyboard handling inside the frame. It has no scripts of its own.
  const live=useRef({draft,setPart,setText,remove,undo,redo,selected});
  live.current={draft,setPart,setText,remove,undo,redo,selected};
  const nudge=useCallback((event:KeyboardEvent)=>{
    const {draft,selected,setPart,remove,undo,redo}=live.current,target=event.target as HTMLElement;
    if(target.isContentEditable||['INPUT','TEXTAREA','SELECT'].includes(target.tagName))return;
    if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='z'){event.preventDefault();if(event.shiftKey)redo();else undo();return;}
    if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='y'){event.preventDefault();redo();return;}
    if(selected&&partDesign(draft?.design,selected)?.locked)return;
    if((event.key==='Delete'||event.key==='Backspace')&&selected){event.preventDefault();remove(selected);return;}
    const step=event.shiftKey?2:.5,move={ArrowLeft:[-step,0],ArrowRight:[step,0],ArrowUp:[0,-step],ArrowDown:[0,step]}[event.key];
    if(!move||!selected||selected==='panel'||!draft)return;
    event.preventDefault();
    const at=partDesign(draft.design,selected),limit=(v:number)=>Math.max(-100,Math.min(100,v));
    setPart(selected,{x:limit((at?.x??0)+move[0]),y:limit((at?.y??0)+move[1])});
  },[]);
  useEffect(()=>{window.addEventListener('keydown',nudge);return ()=>window.removeEventListener('keydown',nudge);},[nudge]);

  // Escape, or a click beside the dialog, would close it and lose the changes: only Save and Cancel leave once there are some.
  // On a carousel, things are added to the image that is open.
  const onThisPage=source&&source.pages.length>1?{pages:[page]}:{};
  const root=useRef<HTMLDivElement>(null),changed=history.length>0;
  useEffect(()=>{
    const dialog=root.current?.closest('dialog');if(!dialog||!changed)return;
    const stay=(event:Event)=>{if(event.type==='cancel'||event.target===dialog){event.preventDefault();event.stopImmediatePropagation();setSelected(null);}};
    dialog.addEventListener('cancel',stay,true);dialog.addEventListener('click',stay,true);
    return ()=>{dialog.removeEventListener('cancel',stay,true);dialog.removeEventListener('click',stay,true);};
  },[changed]);

  function ready() {
    const doc=frame.current?.contentDocument,view=doc?.defaultView,poster=doc?.querySelector<HTMLElement>('.poster');
    if(!doc||!view||!poster||!source)return;
    poster.dataset.style=poster.getAttribute('style')??'';
    const find=(event:Event)=>(event.target as Element).closest?.('[data-el]') as HTMLElement|null;
    const guides=(x?:number,y?:number)=>{
      Object.assign(doc.getElementById('guide-x')!.style,{display:x===undefined?'none':'block',left:x+'px'});
      Object.assign(doc.getElementById('guide-y')!.style,{display:y===undefined?'none':'block',top:y+'px'});
    };
    // A font that loads late changes how the text fits.
    doc.fonts.addEventListener('loadingdone',()=>setLoaded(n=>n+1));
    doc.addEventListener('keydown',nudge);
    doc.addEventListener('dragstart',event=>event.preventDefault());
    // Where the pointer is on the page. Positions inside the frame change when the frame itself moves, which isn't a drag.
    const point=(e:PointerEvent)=>{
      const box=frame.current!.getBoundingClientRect(),ratio=box.width/source.width;
      return {x:box.left+e.clientX*ratio,y:box.top+e.clientY*ratio,ratio};
    };
    /** Follow the pointer from a press until it is released: how far it went, in the poster's pixels. A click that slips a little isn't a drag. */
    const follow=(on:HTMLElement,event:PointerEvent,moved:(dx:number,dy:number)=>void,end?:()=>void)=>{
      const start=point(event);let moving=false;
      const move=(e:PointerEvent)=>{
        const now=point(e),dx=now.x-start.x,dy=now.y-start.y;
        if(!moving&&Math.hypot(dx,dy)<4)return;
        moving=true;moved(dx/now.ratio,dy/now.ratio);
      };
      const stop=()=>{end?.();on.removeEventListener('pointermove',move);on.removeEventListener('pointerup',stop);on.removeEventListener('pointercancel',stop);};
      on.setPointerCapture(event.pointerId);
      on.addEventListener('pointermove',move);on.addEventListener('pointerup',stop);on.addEventListener('pointercancel',stop);
    };
    const resize=(handle:HTMLElement,event:PointerEvent)=>{
      const part=live.current.selected,target=part&&partOf(doc,part);if(!part||!target)return;
      const from:Values|undefined=partDesign(live.current.draft?.design,part),size=from?.size??1,box=extent(target),side=handle.dataset.handle!,key='resize'+Date.now();
      const origin={x:from?.x??0,y:from?.y??0};
      if(part==='panel') {
        const whole=side==='n'?target.offsetHeight:target.offsetWidth;
        follow(handle,event,(dx,dy)=>live.current.setPart(part,{size:within(size*(1-(side==='n'?dy:dx)/whole),.3,4)},key));
        return;
      }
      // The opposite corner stays where it is.
      const across=side.includes('w')?'right':'left',down=side.includes('n')?'bottom':'top';
      const distance=(dx:number,dy:number)=>Math.hypot(event.clientX+dx-box[across],event.clientY+dy-box[down]),first=Math.max(1,distance(0,0));
      const isText=part==='headline'||part==='support',isNote=extraOf(part)?.list==='texts',width=from?.width??target.offsetWidth*100/source.width;
      follow(handle,event,(dx,dy)=>{
        const next=within(size*distance(dx,dy)/first,.3,4);
        const values:Values=side==='e'?{width:within(width+dx*100/source.width,isNote?5:15,100)}
          // Text keeps its line breaks when its box grows with it.
          :isText?{size:next,width:within(width*next/size+.2,15,100)}:isNote&&from?.width?{size:next,width:within(width*next/size+.2,5,100)}:{size:next};
        flushSync(()=>live.current.setPart(part,{...values,...origin},key));
        const now=extent(target);
        live.current.setPart(part,{x:within(origin.x+(box[across]-now[across])*100/source.width,-100,100),
          y:within(origin.y+(box[down]-now[down])*100/source.height,-100,100)},key);
      });
    };
    doc.addEventListener('pointerdown',event=>{
      const handle=(event.target as Element).closest<HTMLElement>('[data-handle]');
      if(handle){if(event.button===0)resize(handle,event);return;}
      let element=find(event);
      if((event.target as HTMLElement).isContentEditable)return;
      (doc.activeElement as HTMLElement|null)?.blur();
      // The picture and the banner can lie under the empty space of a text box.
      const under=element?null:doc.elementsFromPoint(event.clientX,event.clientY).map(found=>found.closest<HTMLElement>('[data-part]')).find(Boolean);
      const before=live.current.selected;
      setPicking('');setSelected(((element?.dataset.el??under?.dataset.part) as Selection|undefined)??null);
      // The picture moves only once it is selected, so a click beside the text can't shift it.
      if(under?.dataset.part==='art'&&before==='art')element=partOf(doc,'art');
      if(!element||event.button!==0||partDesign(live.current.draft?.design,(element.dataset.el??'art') as Selection)?.locked)return;
      const part=(element.dataset.el??'art') as Selection,from=partDesign(live.current.draft?.design,part),box=extent(element);
      const origin={x:from?.x??0,y:from?.y??0},key='drag'+Date.now();
      const lines=alignmentLines(doc,live.current.draft?.design??{},part,source.width,source.height),reach=6/point(event).ratio;
      // Keep the part on the poster (when it fits) and line it up with what is near.
      const place=(delta:number,low:number,high:number,size:number,to:number[])=>
        snap(high-low<=size?Math.max(-low,Math.min(size-high,delta)):delta,low,high,to,reach);
      const move=(dx:number,dy:number)=>{
        const x=place(dx,box.left,box.right,source.width,lines.x),y=place(dy,box.top,box.bottom,source.height,lines.y);
        guides(x.line,y.line);
        const percent=(value:number)=>Math.round(Math.max(-100,Math.min(100,value))*100)/100;
        live.current.setPart(part,{x:percent(origin.x+x.delta*100/source.width),y:percent(origin.y+y.delta*100/source.height)},key);
      };
      follow(element,event,move,()=>guides());
    });
    doc.addEventListener('dblclick',event=>{
      const element=find(event),part=element?.dataset.el as PosterPart|undefined;if(!element||!part)return;
      const target=element.matches('[data-text]')?element:element.querySelector<HTMLElement>('[data-text]');
      if(!target||target.isContentEditable)return;
      const key=target.dataset.text as TextKey|ExtraKey,limit=extraOf(key)?160:parts[part].limit;
      target.setAttribute('contenteditable','plaintext-only');target.focus();doc.getSelection()?.selectAllChildren(target);
      const input=()=>{
        const value=extraOf(key)?target.textContent??'':(target.textContent??'').replace(/\s*\n\s*/g,' ');
        live.current.setText(key,value.slice(0,limit));
      };
      const keys=(e:KeyboardEvent)=>{if(e.key==='Enter'||e.key==='Escape'){e.preventDefault();e.stopPropagation();target.blur();}};
      target.addEventListener('input',input);target.addEventListener('keydown',keys);
      target.addEventListener('blur',()=>{target.removeAttribute('contenteditable');target.removeEventListener('input',input);target.removeEventListener('keydown',keys);
        doc.getSelection()?.removeAllRanges();setLoaded(n=>n+1);},{once:true});
    });
    // The logo and artwork change the layout once they load.
    setLoaded(n=>n+1);
  }

  async function save() {
    if(!draft||!source)return;
    setBusy(true);setError('');
    try {
      await api(path+'/poster','PUT',{revision:source.revision,pages:draft.pages,cta:draft.cta,name:draft.name?.trim()?draft.name:null,contact:draft.contact,
        art_id:draft.art_id,logo_id:draft.logo_id,direction:draft.direction,
        design:withoutEmpty(draft.design)});
      await done();
    } catch(e){setError(errorMessage(e));setBusy(false);}
  }

  async function replace(kind:'art'|'logo'|'extra',files:FileList|null) {
    if(!files?.length)return;
    setBusy(true);setError('');
    try {
      const body=new FormData();body.set('file',files[0]);
      const {id}=await api<{id:number}>(businessPath(businessId)+'/media/'+({art:'creative',logo:'poster_logo',extra:'poster_image'}[kind]),'POST',body);
      if(kind==='extra')addImages([id]);else usePicture(kind,id);
    } catch(e){setError(errorMessage(e));}
    finally{setBusy(false);}
  }
  /** Swap the main picture or the logo. A removed one comes back with it. */
  function usePicture(kind:'art'|'logo',id:number|null) {
    change('picture'+Date.now(),d=>({...d,...(kind==='art'?{art_id:id??d.art_id}:{logo_id:id}),
      design:{...d.design,hidden:(d.design.hidden??[]).filter(key=>key!==(kind==='art'?'art':'mark')),
        // The old picture's crop doesn't suit another one.
        ...(kind==='art'&&d.design.elements?.art?{elements:{...d.design.elements,art:{...d.design.elements.art,zoom:null,focus_x:null,focus_y:null}}}:{})}}));
    setPicking('');
  }
  /** Put more images on the poster, each a little beside the last, and select the newest. */
  function addImages(ids:number[]) {
    const count=draft?.design.images?.length??0,added=ids.slice(0,MAX_EXTRAS-count);
    setPicking('');if(!added.length)return;
    change('add'+Date.now(),d=>({...d,design:{...d.design,images:[...d.design.images??[],...added.map((media_id,i)=>
      ({media_id,x:(count+i)*4,y:(count+i)*4,layer:topLayer(d.design)+i,...onThisPage}))]}}));
    setSelected(`image-${count+added.length-1}`);
  }
  function addNote(note:PosterText) {
    const count=draft?.design.texts?.length??0;if(count>=MAX_EXTRAS)return;
    // Above the middle, where the picture usually is.
    change('add'+Date.now(),d=>({...d,design:{...d.design,texts:[...d.design.texts??[],{...note,x:count*3,y:-15+count*3,layer:topLayer(d.design),...onThisPage}]}}));
    setPicking('');setSelected(`text-${count}`);
  }
  function duplicate(key:ExtraKey) {
    const {list}=extraOf(key)!,count=draft?.design[list]?.length??0;if(count>=MAX_EXTRAS)return;
    change('add'+Date.now(),d=>{
      const item=extraDesign(d.design,key)!,at=(value:number|undefined)=>Math.min(100,(value??0)+4);
      const design={...d.design,[list]:[...d.design[list]??[],{...item,x:at(item.x),y:at(item.y),layer:topLayer(d.design),locked:false}]};
      return {...d,design:d.design.order?moveLayer(design,`${list==='images'?'image':'text'}-${count}`,'above',key):design};
    });
    setSelected(`${list==='images'?'image':'text'}-${count}`);
  }
  /** Take the background off a picture. The first time, the server downloads the model it needs. */
  async function cutOut(key:'art'|'logo'|ExtraKey,id:number) {
    setBusy(true);setError('');setWorking('Removing the background… This can take half a minute.');
    try {
      const {id:made}=await api<{id:number}>(businessPath(businessId)+'/media/'+id+'/cutout?crop='+(key!=='art'),'POST');
      if(key==='art'||key==='logo')change('cut'+Date.now(),d=>({...d,...(key==='art'?{art_id:made}:{logo_id:made}),design:key==='logo'?d.design:{...d.design,
        elements:{...d.design.elements,art:{...d.design.elements?.art,fill:d.design.elements?.art?.fill??layout?.secondary??'#eaca6e'}}}}));
      else change('cut'+Date.now(),d=>({...d,design:{...d.design,images:d.design.images?.map((image,i)=>i===extraOf(key)!.index?{...image,media_id:made}:image)}}));
    } catch(e){setError(errorMessage(e));} finally{setBusy(false);setWorking('');}
  }
  /** Another layout: what was moved or coloured on the old one means nothing there, so only the font, removed parts, added things and the order of the layers stay. */
  function setLayout(next:string) {
    change('layout'+Date.now(),d=>({...d,direction:next,design:{font:d.design.font,order:d.design.order,images:d.design.images,texts:d.design.texts,hidden:d.design.hidden?.filter(key=>key!=='panel')}}));
    setSelected(null);
  }
  function applyTemplate(template:Template) {
    change('template'+Date.now(),d=>({...d,direction:template.direction,logo_id:template.logo_id,design:template.design}));setSelected(null);
  }

  /** Put right what the checks found. Everything is one undo step. */
  function fix(list:Problem[]) {
    const doc=frame.current?.contentDocument;if(!doc||!source)return;
    const {width,height}=source,step='fix'+Date.now();
    const design=()=>live.current.draft?.design??{},now=(key:Selection)=>partDesign(design(),key);
    const set=(key:Selection,values:Values)=>flushSync(()=>live.current.setPart(key,values,step));
    const locked=(key:Selection)=>!!now(key)?.locked;
    const move=(key:Selection,x:number,y:number)=>set(key,{x:within((now(key)?.x??0)+x*100/width,-100,100),y:within((now(key)?.y??0)+y*100/height,-100,100)});
    const shrink=(key:Selection)=>set(key,{size:within((now(key)?.size??1)*.93,.3,4)});
    const placed=new Set(partKeys.filter(key=>now(key)?.y) as Selection[]);
    const kinds=new Set(list.map(problem=>problem.kind));
    // What lies on words goes under them.
    if(kinds.has('covered'))for(let i=0;i<20;i++) {
      const found=findProblems(doc,design(),width,height).find(({kind,parts:[key]})=>kind==='covered'&&list.some(problem=>problem.kind==='covered'&&problem.parts[0]===key));
      if(!found)break;
      const [key,by]=found.parts.map(layerOf);
      flushSync(()=>change(step,d=>({...d,design:extraOf(by as Selection)&&!extraOf(key as Selection)?setBehind(d.design,by,true):moveLayer(d.design,by,'below',key)})));
    }
    // A part of the layout that was made too big for its place gets smaller, unless a small move is enough.
    if(kinds.has('overlap')||kinds.has('outside'))for(let i=0;i<40;i++) {
      const found=findProblems(doc,design(),width,height).filter(({kind,parts})=>(kind==='overlap'||kind==='outside')&&!parts.some(extraOf));
      // A big headline also pushes the text below it into other parts.
      const [big]=(found.length?[...found.flatMap(problem=>problem.parts),'headline','support'] as Selection[]:[]).filter(key=>!locked(key)&&(now(key)?.size??1)>1).sort((a,b)=>(now(b)?.size??1)-(now(a)?.size??1));
      if(!big)break;
      const boxes=new Map<Selection,Box>(wordKeys(doc,design()).map(key=>[key,wordBox(doc,key)])),[first]=found;
      const way=found.length===1&&first.kind==='overlap'&&wayClear(first.parts as [Selection,Selection],key=>locked(key)||key==='logo',placed,boxes,width,height,.04);
      if(way){move(way.key,way.x,way.y);continue;}
      const size=now(big)?.size??1,next=Math.max(1,size*.95),wide=now(big)?.width;
      set(big,{size:within(next,.3,4),...(wide?{width:within(wide*next/size,15,100)}:{})});
    }
    for(const {kind,parts:[key]} of list)if(kind==='outside'&&!locked(key))for(let i=0;i<20;i++) {
      const box=wordBox(doc,key),margin=width*.03;
      if(box.right-box.left>width-margin*2||box.bottom-box.top>height-margin*2){shrink(key);continue;}
      const x=Math.max(0,margin-box.left)||Math.min(0,width-margin-box.right),y=Math.max(0,margin-box.top)||Math.min(0,height-margin-box.bottom);
      if(Math.abs(x)>1||Math.abs(y)>1)move(key,x,y);
      break;
    }
    if(kinds.has('overlap'))for(let i=0;i<40;i++) {
      const keys=wordKeys(doc,design()),boxes=new Map<Selection,Box>(keys.map(key=>[key,wordBox(doc,key)]));
      const pairs=findProblems(doc,design(),width,height).filter(problem=>problem.kind==='overlap').map(problem=>problem.parts as [Selection,Selection]);
      if(!pairs.length)break;
      const way=pairs.map(pair=>wayClear(pair,key=>locked(key)||key==='logo',placed,boxes,width,height)).find(Boolean);
      if(way){move(way.key,way.x,way.y);continue;}
      // No room: make the larger of the two a little smaller and look again.
      const [large]=pairs[0].filter(key=>!locked(key)&&(now(key)?.size??1)>.35).sort((a,b)=>(now(b)?.size??1)-(now(a)?.size??1)||area(boxes.get(b)!)-area(boxes.get(a)!));
      if(!large)break;
      shrink(large);
    }
    // What was moved can now lie on something else.
    const known=problems.filter(problem=>problem.kind==='contrast').map(problem=>problem.parts[0]);
    const faint=[...list,...findProblems(doc,design(),width,height).filter(problem=>!known.includes(problem.parts[0]))].filter(problem=>problem.kind==='contrast');
    for(const key of new Set(faint.map(problem=>problem.parts[0])))set(key,readable(doc,key));
  }

  const design=draft?.design??{},part=selected?partDesign(design,selected):undefined,images=design.images??[],notes=design.texts??[],extra=extraDesign(design,selected);
  const image=extra&&'media_id' in extra?extra:undefined,note=extra&&'text' in extra?extra:undefined;
  const colour=(label:string,value:string|null|undefined,current:string|undefined,set:(v:string|null)=>void)=>
    <div className="poster-row"><label>{label}<input type="color" value={value??current??'#ffffff'} onChange={e=>set(e.target.value)}/></label>
      <button type="button" className="icon-button" aria-label={'Reset '+label.toLowerCase()} title="Back to the original" disabled={!value} onClick={()=>set(null)}><RotateCcw size={14}/></button></div>;
  const slider=(label:string,value:number,min:number,max:number,step:number,set:(v:number)=>void)=>
    <div className="poster-row"><label>{label}<input type="range" value={value} min={min} max={max} step={step} onChange={e=>set(+e.target.value)}/></label></div>;

  const fontSelect=(label:string,none:string,value:string|null|undefined,set:(v:string|null)=>void)=>
    <div className="poster-row"><label>{label}<select value={value??''} onChange={e=>set(e.target.value||null)}><option value="">{none}</option>
      {[true,false].map(bundled=><optgroup key={String(bundled)} label={bundled?'Modern & designer':'Classic'}>
        {Object.entries(fontChoices).filter(([,font])=>!!font.files===bundled).map(([key,font])=><option key={key} value={key}>{font.label}</option>)}</optgroup>)}</select></label></div>;
  const resetPart=(key:Selection)=><button type="button" className="text-button" disabled={!part} onClick={()=>change('clear'+key,d=>{
    const elements={...d.design.elements};delete elements[key as PosterPart];return {...d,design:{...d.design,elements}};})}>Reset this part</button>;

  const gone=(key:Removable)=>!!design.hidden?.includes(key),removed=(key:Selection)=>!extraOf(key)&&removes(key).every(gone);
  const wide=!!source&&source.width>=source.height*1.2;
  const names:Record<Exclude<Selection,ExtraKey>,string>={art:'Picture',panel:layout?panelName(layout.direction,wide):'',logo:parts.logo.label,headline:parts.headline.label,
    support:parts.support.label,cta:parts.cta.label,contact:parts.contact.label};
  const nameOf=(key:Selection)=>{
    const found=extraOf(key);if(!found)return names[key as PosterPart];
    if(found.list==='images')return 'Image '+(found.index+1);
    const words=(notes[found.index]?.text??'').replace(/\s+/g,' ').trim();
    return words?'“'+(words.length>16?words.slice(0,15)+'…':words)+'”':'Text '+(found.index+1);
  };
  const here=(item:{pages?:number[]|null})=>!item.pages||item.pages.includes(page);
  const told=({kind,parts:[one,other]}:Problem)=>kind==='overlap'?`${nameOf(one)} and ${nameOf(other)} overlap.`:kind==='covered'?`${nameOf(other)} covers ${nameOf(one)}.`
    :kind==='outside'?`${nameOf(one)} runs off the poster.`:`${nameOf(one)} is hard to read on what is behind it.`;
  const tick=(label:string,value:boolean|undefined,set:(v:boolean)=>void)=><div className="poster-row"><label>{label}<input type="checkbox" checked={!!value} onChange={e=>set(e.target.checked)}/></label></div>;
  const lock=(key:Selection)=>tick('Lock in place',partDesign(design,key)?.locked,v=>setPart(key,{locked:v}));
  // The layers that show on this image, from the top down.
  const present=(key:PosterPart)=>!removed(key)&&(key==='logo'||!!text(parts[key].text));
  const layerParts:Partial<Record<LayerKey,PosterPart[]>>={copy:['headline','support'],footer:['cta','contact'],logo:['logo']};
  const layers=layersOf(design).reverse().flatMap(key=>{
    const item=extraDesign(design,key as Selection),members=layerParts[key]?.filter(present);
    if(item?!here(item):members?!members.length:removed(key as Selection))return [];
    const main=(members?.[0]??key) as Selection;
    return [{key,select:main,name:key==='copy'&&members!.length>1?'Headline & text':key==='footer'&&members!.length>1?'Button & contact':nameOf(main),
      active:!!selected&&layerOf(selected)===key,locked:(members??[key as Selection]).some(part=>partDesign(design,part)?.locked)}];
  });
  const shiftLayer=(key:LayerKey,side:'above'|'below',other:LayerKey)=>change('stack'+Date.now(),d=>({...d,design:moveLayer(d.design,key,side,other)}));
  const layerButtons=(selection:Selection)=>{
    const key=layerOf(selection),at=layers.findIndex(layer=>layer.key===key),above=layers[at-1],below=layers[at+1];
    return <><button type="button" className="button small" disabled={at<0||!above} onClick={()=>shiftLayer(key,'above',above.key)}><MoveUp size={14}/> Forward</button>
      <button type="button" className="button small" disabled={at<0||!below} onClick={()=>shiftLayer(key,'below',below.key)}><MoveDown size={14}/> Back</button></>;
  };
  const extraTools=(key:ExtraKey,item:PosterImage|PosterText)=><>
    {slider('Turn',item.rotate??0,-180,180,1,v=>setPart(key,{rotate:v}))}
    {tick('Behind the text',isBehind(design,key),v=>change('stack'+Date.now(),d=>({...d,design:setBehind(d.design,key,v)})))}
    {lock(key)}
    {source!.pages.length>1&&<div className="poster-row"><span>Show on</span><span className="chips">{source!.pages.map((_,i)=>{
      const on=item.pages??source!.pages.map((_,n)=>n),next=on.includes(i)?on.filter(n=>n!==i):[...on,i].sort((a,b)=>a-b);
      return <button type="button" key={i} className={'chip'+(on.includes(i)?' selected':'')} aria-pressed={on.includes(i)} disabled={!next.length}
        onClick={()=>setPart(key,{pages:next.length===source!.pages.length?null:next})}>{i===0?'Cover':i+1}</button>;})}</span></div>}
    <div className="actions">{layerButtons(key)}
      <button type="button" className="button small" disabled={(design[extraOf(key)!.list]?.length??0)>=MAX_EXTRAS} onClick={()=>duplicate(key)}><Copy size={14}/> Duplicate</button>
      <button type="button" className="button small" disabled={busy} onClick={()=>remove(key)}><Trash2 size={14}/> Remove</button></div></>;
  const cutButton=(key:'art'|'logo'|ExtraKey,id:number)=><button type="button" className="button small" disabled={busy} onClick={()=>void cutOut(key,id)}><Scissors size={14}/> Remove background</button>;
  const removeButton=(keys:Removable[],label:string)=>
    <button type="button" className="button small" disabled={busy} onClick={()=>setHidden(keys,true)}><Trash2 size={14}/> {label}</button>;
  const uploadButton=(kind:'art'|'logo'|'extra',label:string,off=false)=><label className="upload-button"><ImagePlus size={14}/> {label}
    <input type="file" aria-label={label} accept="image/png,image/jpeg,image/webp" disabled={busy||off} onChange={e=>{const input=e.target;void replace(kind,input.files).finally(()=>{input.value='';});}}/></label>;
  // On these layouts the banner is the background behind the text.
  const bannerIsBackground=layout?.direction==='photographic'||layout?.direction==='collage';
  const backgroundColour=(label:string)=>colour(label,design.background,shown.background,v=>change('background',d=>({...d,design:{...d.design,background:v}})));
  const panelColour=(label:string)=>colour(label,design.panel,shown.panel,v=>change('panel',d=>({...d,design:{...d.design,panel:v}})));

  return <div ref={root}><div className="editor-heading"><div><h2>Edit poster</h2><p>Click anything on the poster to change or remove it. Drag to move it, pull its handles to resize it, double-click text to rewrite it.</p></div></div>
    {source&&draft&&layout?<div className="poster-editor">
      <div><div className="poster-stage" ref={stage} style={{aspectRatio:source.width+'/'+source.height}}>
        {html&&<iframe key={page} ref={frame} title="Poster" srcDoc={html} onLoad={ready} style={{width:source.width,height:source.height,transform:`scale(${scale})`}}/>}</div>
        <div className="poster-tools"><button type="button" className="button small" disabled={busy||!history.length} onClick={undo}><Undo2 size={14}/> Undo</button>
          <button type="button" className="button small" disabled={busy||!future.length} onClick={redo}><Redo2 size={14}/> Redo</button>
          <button type="button" className="button small" disabled={busy||!Object.values(design).some(value=>Array.isArray(value)?value.length:value)} onClick={()=>change('reset',d=>({...d,design:{}}))}><RotateCcw size={14}/> Reset design</button>
          {source.pages.length>1&&<label className="poster-page"><select aria-label="Image to edit" value={page} onChange={e=>{setSelected(null);setPage(+e.target.value);}}>
            {source.pages.map((_,i)=><option key={i} value={i}>{i===0?'Cover':'Slide '+(i+1)}</option>)}</select></label>}</div>
        {source.pages.length>1&&<small className="muted">Text is set per image. The picture, fonts, colours, sizes, positions and removed parts apply to the whole carousel. Added images and texts go on the image you are looking at; “Show on” puts them on others.</small>}</div>
      <div className="poster-side">
        <div className="chips" role="group" aria-label="Part to edit">{(['art','panel',...partKeys,...images.map((_,i)=>`image-${i}`),...notes.map((_,i)=>`text-${i}`)] as Selection[]).filter(key=>extraOf(key)?here(extraDesign(design,key)!):key!=='cta'||page===0||last).map(key=>
          <button type="button" key={key} className={'chip'+(selected===key?' selected':'')+(removed(key)?' removed':'')} aria-pressed={selected===key} title={removed(key)?'Removed from the poster':undefined}
            onClick={()=>{setPicking('');setSelected(key);}}>{nameOf(key)}</button>)}</div>
        <div className="actions poster-add">{uploadButton('extra','Add image',images.length>=MAX_EXTRAS)}
          <button type="button" className="button small" disabled={busy||images.length>=MAX_EXTRAS} aria-expanded={picking==='extra'} onClick={()=>setPicking(picking==='extra'?'':'extra')}><Images size={14}/> Add from library</button>
          <button type="button" className="button small" disabled={busy||notes.length>=MAX_EXTRAS} aria-expanded={picking==='note'} onClick={()=>setPicking(picking==='note'?'':'note')}><Type size={14}/> Add text or badge</button>
          {(images.length>=MAX_EXTRAS||notes.length>=MAX_EXTRAS)&&<small className="muted">A poster can have up to {MAX_EXTRAS} added images and {MAX_EXTRAS} added texts.</small>}</div>
        {picking==='note'&&<div className="chips" role="group" aria-label="Kind of text">{NOTES.map(({label,note})=><button type="button" key={label} className="chip" onClick={()=>addNote(note)}>{label}</button>)}</div>}
        {picking==='extra'&&<LibraryPicker businessId={businessId} limit={MAX_EXTRAS-images.length} choose={addImages}/>}
        {selected&&removed(selected)?<fieldset className="poster-group"><legend>{nameOf(selected)}</legend>
          <small className="muted">Removed from the poster.</small>
          <div className="actions"><button type="button" className="button small" disabled={busy} onClick={()=>setHidden(removes(selected),false)}><RotateCcw size={14}/> Put it back</button>
            {selected==='art'&&uploadButton('art','Upload another picture')}</div></fieldset>
        :selected&&image?<fieldset className="poster-group"><legend>{nameOf(selected)}</legend>
          {slider('Size',image.size??1,.3,4,.05,v=>setPart(selected,{size:v}))}
          {slider('Round corners',image.round??0,0,50,1,v=>setPart(selected,{round:v}))}
          <div className="actions">{cutButton(selected as ExtraKey,image.media_id)}</div>
          {extraTools(selected as ExtraKey,image)}</fieldset>
        :selected&&note?<fieldset className="poster-group"><legend>{nameOf(selected)}</legend>
          <label>Text<textarea rows={2} maxLength={160} value={note.text} onChange={e=>setText(selected as ExtraKey,e.target.value)}/></label>
          <div className="poster-row"><label>Badge shape<select value={note.shape??'plain'} onChange={e=>setPart(selected,{shape:e.target.value as PosterShape})}>
            {Object.entries(shapes).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label></div>
          {fontSelect('Font','Same as the poster',note.font,v=>setPart(selected,{font:v}))}
          {colour('Text colour',note.color,shown[selected+'.color'],v=>setPart(selected,{color:v}))}
          {(note.shape??'plain')!=='plain'&&colour('Badge colour',note.fill,shown[selected+'.fill'],v=>setPart(selected,{fill:v}))}
          {tick('Shadow',note.shadow,v=>setPart(selected,{shadow:v}))}
          {slider('Size',note.size??1,.3,4,.05,v=>setPart(selected,{size:v}))}
          {extraTools(selected as ExtraKey,note)}</fieldset>
        :selected==='art'?<fieldset className="poster-group"><legend>{names.art}</legend>
          <div className="actions">{uploadButton('art','Upload a picture')}
            <button type="button" className="button small" disabled={busy} aria-expanded={picking==='art'} onClick={()=>setPicking(picking==='art'?'':'art')}><Images size={14}/> From library</button>
            {cutButton('art',draft.art_id)}{removeButton(['art'],'Remove picture')}</div>
          {part?.fill!==undefined&&colour('Colour behind it',part.fill,shown.art,v=>setPart('art',{fill:v}))}
          {picking==='art'&&<LibraryPicker businessId={businessId} limit={1} choose={ids=>usePicture('art',ids[0])}/>}
          {slider('Size',part?.size??1,.3,4,.05,v=>setPart('art',{size:v}))}
          {slider('Zoom in',part?.zoom??1,1,4,.05,v=>setPart('art',{zoom:v}))}
          {slider('Show left / right',part?.focus_x??50,0,100,1,v=>setPart('art',{focus_x:v}))}
          {slider('Show top / bottom',part?.focus_y??50,0,100,1,v=>setPart('art',{focus_y:v}))}
          {lock('art')}
          <div className="actions">{layerButtons('art')}</div>
          {resetPart('art')}</fieldset>
        :selected==='panel'?<fieldset className="poster-group"><legend>{names.panel}</legend>
          {bannerIsBackground?backgroundColour('Colour'):secondColour.includes(layout.direction)&&panelColour('Colour')}
          {slider('Size',part?.size??1,.3,4,.05,v=>setPart('panel',{size:v}))}
          {resetPart('panel')}
          <div className="actions">{layerButtons('panel')}{removeButton(['panel'],'Remove '+names.panel.toLowerCase())}</div></fieldset>
        :movable(selected)?<fieldset className="poster-group"><legend>{parts[selected].label}</legend>
          {selected==='logo'&&<div className="actions">{uploadButton('logo',logoId?'Change logo':'Upload a logo')}{!!logoId&&!gone('mark')&&cutButton('logo',logoId)}
            {gone('mark')?<button type="button" className="button small" disabled={busy} onClick={()=>setHidden(['mark'],false)}><RotateCcw size={14}/> Put logo back</button>:removeButton(['mark'],'Remove logo')}
            {gone('name')?<button type="button" className="button small" disabled={busy} onClick={()=>setHidden(['name'],false)}><RotateCcw size={14}/> Put name back</button>:removeButton(['name'],'Remove name')}
            {draft.logo_id&&<button type="button" className="text-button" disabled={busy} onClick={()=>usePicture('logo',null)}>Use the brand logo</button>}
            <small className="muted">A logo uploaded here is for this post only. The brand logo is set in Business profile.</small></div>}
          <label>{selected==='logo'?'Business name':'Text'}{selected==='headline'||selected==='support'
            ?<textarea rows={selected==='headline'?2:3} maxLength={parts[selected].limit} value={text(parts[selected].text)} onChange={e=>setText(parts[selected].text,e.target.value.replace(/\n/g,' '))}/>
            :<input maxLength={parts[selected].limit} value={text(parts[selected].text)} onChange={e=>setText(parts[selected].text,e.target.value)}/>}</label>
          {fontSelect('Font','Same as the poster',part?.font,v=>setPart(selected,{font:v}))}
          {colour('Text colour',part?.color,shown[selected+'.color'],v=>setPart(selected,{color:v}))}
          {(selected==='cta'||selected==='logo')&&colour(selected==='cta'?'Button colour':'Box colour',part?.fill,shown[selected+'.fill'],v=>setPart(selected,{fill:v}))}
          {selected!=='cta'&&tick('Shadow',part?.shadow,v=>setPart(selected,{shadow:v}))}
          {slider('Size',part?.size??1,.3,4,.05,v=>setPart(selected,{size:v}))}
          {(selected==='headline'||selected==='support')&&slider('Text width',part?.width??85,15,100,1,v=>setPart(selected,{width:v}))}
          {lock(selected)}
          <div className="actions">{layerButtons(selected)}{selected!=='logo'&&removeButton([selected],'Remove '+nameOf(selected).toLowerCase())}</div>
          {resetPart(selected)}
        </fieldset>:<small className="muted">Select a part on the poster, or above, to change, resize or remove it. Arrow keys move it a little at a time; Delete removes it.</small>}
        <Layers layers={layers} select={key=>{setPicking('');setSelected(key);}} move={shiftLayer}/>
        <fieldset className="poster-group"><legend>Whole poster</legend>
          <div className="poster-row"><label>Layout<select value={layout.direction} onChange={e=>setLayout(e.target.value)}>
            {Object.entries(creativeDirections).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label></div>
          {fontSelect('Font','Layout’s own font',design.font,v=>change('font',d=>({...d,design:{...d.design,font:v}})))}
          {backgroundColour(layout.direction==='photographic'&&!wide?'Banner colour':'Background colour')}
          {secondColour.includes(layout.direction)&&panelColour('Second colour')}</fieldset>
        <Templates businessId={businessId} current={{direction:layout.direction,logo_id:draft.logo_id,design}} apply={applyTemplate}/>
      </div></div>:!error&&<p className="muted">Opening the poster…</p>}
    {working&&<p className="muted" role="status">{working}</p>}
    {!!problems.length&&!fit&&<div className="poster-problems" role="status"><div className="between"><strong><TriangleAlert size={15}/> Check before you save</strong>
      {problems.length>1&&<button type="button" className="button small" disabled={busy} onClick={()=>fix(problems)}>Fix all</button>}</div>
      <ul>{problems.map(problem=><li key={problem.kind+problem.parts.join()}><button type="button" className="text-button" onClick={()=>setSelected(problem.parts[problem.kind==='overlap'?1:0])}>{told(problem)}</button>
        <button type="button" className="button small" disabled={busy} onClick={()=>fix([problem])}>Fix</button></li>)}</ul></div>}
    {(error||fit)&&<div className="error section-gap" role="alert">{error||fit}</div>}
    <div className="actions section-gap"><button type="button" className="primary" disabled={busy||!draft||!!fit||!history.length||draft.pages.some(p=>!p.headline.trim())} onClick={()=>void save()}>{busy&&!working?'Saving poster…':'Save poster'}</button>
      <button type="button" className="button" disabled={busy} onClick={cancel}>Cancel</button></div></div>;
}
