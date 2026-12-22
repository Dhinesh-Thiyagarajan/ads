import type {LayerKey,PosterDesign,PosterImage,PosterPart,PosterText} from '../posters/poster.mjs';

export type ExtraKey = `image-${number}`|`text-${number}`;
/** What can be selected: the parts that move, the main picture, the coloured banner, and added images and texts. */
export type Selection = PosterPart|'art'|'panel'|ExtraKey;
export type Problem = {kind:'overlap'|'covered'|'contrast'|'outside'; parts:Selection[]};
export type Box = {left:number;top:number;right:number;bottom:number};

/** Which list an added thing is in, and where. Undefined for the layout's own parts. */
export function extraOf(key:Selection|string|null|undefined) {
  const match=/^(image|text)-(\d+)$/.exec(key??'');
  return match?{list:(match[1]==='image'?'images':'texts') as 'images'|'texts',index:+match[2]}:undefined;
}
export function extraDesign(design:PosterDesign|undefined,key:Selection|string|null):PosterImage|PosterText|undefined {
  const extra=extraOf(key);return extra&&design?.[extra.list]?.[extra.index];
}
/** Added things from the lowest to the highest, for a poster whose order wasn't changed. */
const stacked = (design:PosterDesign) => ([...(design.images??[]).map((item,i)=>({key:`image-${i}` as ExtraKey,item})),
  ...(design.texts??[]).map((item,i)=>({key:`text-${i}` as ExtraKey,item}))] as {key:ExtraKey;item:PosterImage|PosterText}[])
  .sort((a,b)=>(a.item.layer??0)-(b.item.layer??0));
export const topLayer = (design:PosterDesign) => Math.max(-1,...stacked(design).map(({item})=>item.layer??0))+1;
/** The layer a part is in: the headline and supporting text share one, and so do the button and contact line. */
export const layerOf = (key:Selection):LayerKey => key==='headline'||key==='support'?'copy':key==='cta'||key==='contact'?'footer':key;
/** Every layer from the lowest to the highest. */
export function layersOf(design:PosterDesign):LayerKey[] {
  const added=stacked(design),keys=(behind:boolean)=>added.filter(({item})=>!!item.behind===behind).map(({key})=>key);
  const usual:LayerKey[]=['panel','art',...keys(true),'copy','logo','footer',...keys(false)];
  if(!design.order)return usual;
  const kept=design.order.filter(key=>usual.includes(key));
  return [...kept,...usual.filter(key=>!kept.includes(key))];
}
/** Put a layer right above or below another one. */
export function moveLayer(design:PosterDesign,key:LayerKey,side:'above'|'below',other:LayerKey):PosterDesign {
  if(key===other)return design;
  const order=layersOf(design).filter(layer=>layer!==key);order.splice(order.indexOf(other)+(side==='above'?1:0),0,key);
  return {...design,order};
}
/** Whether an added thing is under all of the layout's words. */
export function isBehind(design:PosterDesign,key:LayerKey) {
  const order=layersOf(design);return (['copy','logo','footer'] as LayerKey[]).every(words=>order.indexOf(key)<order.indexOf(words));
}
export function setBehind(design:PosterDesign,key:LayerKey,behind:boolean) {
  const others=layersOf(design).filter(layer=>layer!==key);
  return behind?moveLayer(design,key,'below',others.find(layer=>['copy','logo','footer'].includes(layer))!):moveLayer(design,key,'above',others[others.length-1]);
}
/** Take an added thing away. Those after it move up a number, in the order too. */
export function withoutExtra(design:PosterDesign,key:ExtraKey):PosterDesign {
  const {list,index}=extraOf(key)!,kind=list==='images'?'image':'text';
  return {...design,[list]:design[list]?.filter((_,i)=>i!==index),...(design.order?{order:design.order.filter(layer=>layer!==key).map(layer=>{
    const extra=extraOf(layer as Selection);return extra?.list===list&&extra.index>index?`${kind}-${extra.index-1}` as LayerKey:layer;})}:{})};
}
/** The design without texts that were left empty, which can't be saved. */
export function withoutEmpty(design:PosterDesign) {
  const empty=(design.texts??[]).map((note,i)=>note.text.trim()?-1:i).filter(i=>i>=0).reverse();
  return empty.reduce((rest,i)=>withoutExtra(rest,`text-${i}`),design);
}

export const partOf = (doc:Document,key:Selection) => doc.querySelector<HTMLElement>(`[data-el="${key}"],[data-part="${key}"]`);
const shown = (element:HTMLElement|null|undefined):element is HTMLElement => !!element&&element.getClientRects().length>0;

const colours = new Map<string,number[]>();
/** Any CSS colour as red, green, blue and alpha, 0 to 255. */
function rgba(color:string) {
  let found=colours.get(color);
  if(!found) {
    const canvas=document.createElement('canvas');canvas.width=canvas.height=1;
    const context=canvas.getContext('2d');if(!context)return [0,0,0,0];
    context.fillStyle=color;context.fillRect(0,0,1,1);
    found=[...context.getImageData(0,0,1,1).data];colours.set(color,found);
  }
  return found;
}
/** Any CSS colour as #rrggbb, for a colour input. Undefined when it is see-through. */
export function hex(color:string) {
  const [r,g,b,a]=rgba(color);
  return a<128?undefined:'#'+[r,g,b].map(v=>v.toString(16).padStart(2,'0')).join('');
}

/** The visible extent of a part: its text and pictures, not the empty space of its layout box. */
export function extent(element:HTMLElement) {
  if(element.matches('img')||element.dataset.part||element.dataset.el==='cta'||hex(getComputedStyle(element).backgroundColor))return element.getBoundingClientRect();
  const range=element.ownerDocument.createRange();range.selectNodeContents(element);
  return range.getBoundingClientRect();
}

/** The parts with words that show on this image. */
export const wordKeys = (doc:Document,design:PosterDesign) => (['logo','headline','support','cta','contact',...(design.texts??[]).map((_,i)=>`text-${i}`)] as Selection[])
  .filter(key=>{const element=partOf(doc,key);return shown(element)&&(key==='logo'||!!element.textContent?.trim());});

/** Where a part's words are. The corners of a round badge are empty. */
export function wordBox(doc:Document,key:Selection):Box {
  const element=partOf(doc,key)!,{left,top,right,bottom}=extent(element);
  const round=['circle','burst'].includes(element.dataset.shape??'')?.13:0,x=(right-left)*round,y=(bottom-top)*round;
  return {left:left+x,top:top+y,right:right-x,bottom:bottom-y};
}
/** How far two boxes reach into each other. A few pixels don't count: letters rarely fill their line. */
export function crossing(a:Box,b:Box,slack=9) {
  const x=Math.min(a.right,b.right)-Math.max(a.left,b.left),y=Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top);
  return x>slack&&y>slack?{x,y}:undefined;
}

const pictures = new WeakMap<HTMLImageElement,{data:ImageData}>();
/** The colour of a picture at a point of the poster, where object-fit and zoom put it. */
function pictureAt(image:HTMLImageElement,x:number,y:number) {
  if(!image.naturalWidth)return undefined;
  let small=pictures.get(image);
  if(!small) {
    const canvas=document.createElement('canvas'),ratio=Math.min(1,240/Math.max(image.naturalWidth,image.naturalHeight));
    canvas.width=Math.max(1,Math.round(image.naturalWidth*ratio));canvas.height=Math.max(1,Math.round(image.naturalHeight*ratio));
    const context=canvas.getContext('2d');if(!context)return undefined;
    context.drawImage(image,0,0,canvas.width,canvas.height);
    small={data:context.getImageData(0,0,canvas.width,canvas.height)};pictures.set(image,small);
  }
  const {data}=small,box=image.getBoundingClientRect(),scale=Math.max(box.width/data.width,box.height/data.height);
  const [px,py]=getComputedStyle(image).objectPosition.split(' ').map(value=>(parseFloat(value)||0)/100);
  const at=(point:number,start:number,size:number,natural:number,position:number)=>
    Math.max(0,Math.min(natural-1,Math.floor((point-start-(size-natural*scale)*position)/scale)));
  const i=(at(y,box.top,box.height,data.height,py)*data.width+at(x,box.left,box.width,data.width,px))*4;
  return [...data.data.slice(i,i+4)];
}

/** What a part's words are drawn on, at points spread over them, how many points are covered, and by what. */
function behind(doc:Document,key:Selection) {
  const element=partOf(doc,key)!,words=element.matches('[data-text]')?element:element.querySelector<HTMLElement>('[data-text]')??element;
  if(!shown(words))return undefined;
  const range=doc.createRange();range.selectNodeContents(words);
  const lines=[...range.getClientRects()].filter(line=>line.width>4),colours:number[][]=[];
  const covers:Selection[]=[];let points=0;
  for(const line of lines.slice(0,6)) for(const across of [.04,.2,.36,.5,.64,.8,.96]) for(const down of [.3,.7]) {
    const x=line.left+line.width*across,y=line.top+line.height*down,stack=doc.elementsFromPoint(x,y);
    if(!stack.length)continue;
    points++;
    const own=stack.findIndex(found=>element.contains(found));
    if(own<0)continue;
    const opaque=(found:Element)=>{
      const color=found.matches('img')?pictureAt(found as HTMLImageElement,x,y):rgba(getComputedStyle(found).backgroundColor);
      return color&&color[3]>127?color:undefined;
    };
    // Words on words are an overlap instead.
    const cover=stack.slice(0,own).find(found=>!found.closest('header,.cta,.contact,.note,h1,.support,.counter')&&opaque(found));
    if(cover){const over=cover.closest<HTMLElement>('[data-el],[data-part]');covers.push((over?.dataset.el??over?.dataset.part??(cover.closest('footer')?'cta':'headline')) as Selection);}
    for(const found of stack.slice(own)){const color=opaque(found);if(color){colours.push(color);break;}}
  }
  return {words,colours,covered:points?covers.length/points:0,by:covers[0]};
}

const light = (rgb:number[]) => rgb.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0);
/** The share of points where a colour is hard to read (under 3:1, the rule for large text). A shadow evens out what is behind. */
function unreadable(color:number[],colours:number[][],shadow:boolean) {
  const own=light(color),dark=color[0]*.3+color[1]*.59+color[2]*.11>128?0:255;
  return colours.filter(under=>{
    const back=light(shadow?under.map((v,i)=>i<3?v*.4+dark*.6:v):under);
    return (Math.max(own,back)+.05)/(Math.min(own,back)+.05)<2.95;
  }).length/Math.max(1,colours.length);
}

/** Things worth fixing before the poster goes out. */
export function findProblems(doc:Document,design:PosterDesign,width:number,height:number):Problem[] {
  const keys=wordKeys(doc,design),boxes=keys.map(key=>wordBox(doc,key)),problems:Problem[]=[];
  keys.forEach((key,i)=>{
    const box=boxes[i],edge=width*.008;
    if(box.left<-edge||box.top<-edge||box.right>width+edge||box.bottom>height+edge)problems.push({kind:'outside',parts:[key]});
    keys.slice(i+1).forEach((other,j)=>{if(crossing(box,boxes[i+1+j]))problems.push({kind:'overlap',parts:[key,other]});});
    const under=behind(doc,key);if(!under)return;
    if(under.covered>.04)problems.push({kind:'covered',parts:[key,under.by]});
    const shadow=getComputedStyle(under.words).textShadow!=='none';
    if(unreadable(rgba(getComputedStyle(under.words).color),under.colours,shadow)>.12)problems.push({kind:'contrast',parts:[key]});
  });
  return problems;
}

/** The colour that reads best on what is behind a part, and whether it needs a shadow. */
export function readable(doc:Document,key:Selection):{color:string;shadow:boolean} {
  const colours=behind(doc,key)?.colours??[],choices=['#ffffff','#172033'];
  const score=(color:string,shadow:boolean)=>unreadable(rgba(color),colours,shadow);
  const plain=[...choices].sort((a,b)=>score(a,false)-score(b,false))[0];
  if(score(plain,false)<=.1)return {color:plain,shadow:false};
  return {color:[...choices].sort((a,b)=>score(a,true)-score(b,true)||score(a,false)-score(b,false))[0],shadow:true};
}

/** The shortest way to move one of two overlapping parts clear, in pixels, without hitting anything else.
    Undefined when there is no room. */
export function wayClear(pair:[Selection,Selection],fixed:(key:Selection)=>boolean,placed:Set<Selection>,boxes:Map<Selection,Box>,width:number,height:number,far=.1) {
  const middle=(box:Box)=>box.top+box.bottom;
  // The headline, supporting text and button stay in that order, or the one the person put them in.
  const rank:Partial<Record<Selection,number>>={logo:0,headline:1,support:2,cta:3,contact:3};
  const inOrder=(key:Selection,moved:Box)=>!!extraOf(key)||[...boxes].every(([name,area])=>name===key||extraOf(name)||rank[name]===rank[key]
    ||(middle(moved)>middle(area))===(placed.has(key)||placed.has(name)?middle(boxes.get(key)!)>middle(area):rank[key]!>rank[name]!));
  const gap=height*.012,margin=width*.02,ways:{key:Selection;x:number;y:number}[]=[];
  for(const [key,other] of [pair,[pair[1],pair[0]]] as [Selection,Selection][]) {
    if(fixed(key))continue;
    const box=boxes.get(key)!,from=boxes.get(other)!;
    const steps=[[0,from.bottom+gap-box.top],[0,from.top-gap-box.bottom]];
    if(extraOf(key))steps.push([from.right+gap-box.left,0],[from.left-gap-box.right,0]);
    for(const [x,y] of steps) {
      const moved={left:box.left+x,right:box.right+x,top:box.top+y,bottom:box.bottom+y};
      // The layout's own parts only move a little: further away they no longer belong together.
      if((x||y)&&Math.hypot(x,y)<height*(extraOf(key)?.6:far)&&moved.left>=Math.min(margin,box.left)&&moved.right<=Math.max(width-margin,box.right)&&moved.top>=margin&&moved.bottom<=height-margin
        &&inOrder(key,moved)&&[...boxes].every(([name,area])=>name===key||!crossing(moved,area)))ways.push({key,x,y});
    }
  }
  return ways.sort((a,b)=>Math.hypot(a.x,a.y)-Math.hypot(b.x,b.y))[0];
}

/** Lines a dragged part can line up with: the poster's middle and margins, and the edges and middles of the other parts. */
export function alignmentLines(doc:Document,design:PosterDesign,part:Selection,width:number,height:number) {
  const margin=Math.min(width,height)*.062,x=[width/2,margin,width-margin],y=[height/2,margin,height-margin];
  for(const key of [...wordKeys(doc,design),'art',...(design.images??[]).map((_,i)=>`image-${i}`)] as Selection[]) {
    const element=key!==part&&partOf(doc,key);if(!element||!shown(element))continue;
    const box=extent(element);if(!box.width)continue;
    x.push(box.left,(box.left+box.right)/2,box.right);y.push(box.top,(box.top+box.bottom)/2,box.bottom);
  }
  return {x,y};
}
/** Move by delta, or a little further to line an edge or the middle up with one of the lines. */
export function snap(delta:number,low:number,high:number,lines:number[],reach:number) {
  let best:{delta:number;line:number}|undefined;
  for(const line of lines) for(const edge of [(low+high)/2,low,high]) {
    const off=Math.abs(line-edge-delta);
    if(off<reach&&(!best||off<Math.abs(best.delta-delta)-.5))best={delta:line-edge,line};
  }
  return best??{delta,line:undefined};
}
