export type PosterPart = 'logo'|'headline'|'support'|'cta'|'contact';
export type PartDesign = {x?:number; y?:number; size?:number; width?:number|null; color?:string|null; fill?:string|null; font?:string|null; shadow?:boolean; locked?:boolean;
  zoom?:number|null; focus_x?:number|null; focus_y?:number|null};
/** Parts that can be taken off a poster: mark is the logo picture, art the main picture, panel the coloured banner. */
export type Removable = 'mark'|'name'|'headline'|'support'|'cta'|'contact'|'art'|'panel';
/** Something added to the poster, moved from its middle. pages are the carousel images it is on; without them, all. */
export type PosterExtra = {x?:number; y?:number; size?:number; rotate?:number; behind?:boolean; layer?:number; locked?:boolean; pages?:number[]|null};
export type PosterImage = PosterExtra&{media_id:number; round?:number};
export type PosterShape = 'plain'|'pill'|'box'|'circle'|'burst';
export type PosterText = PosterExtra&{text:string; shape?:PosterShape; width?:number|null; color?:string|null; fill?:string|null; font?:string|null; shadow?:boolean};
/** Things that lie over one another: copy is the headline and supporting text, footer the button and contact line. */
export type LayerKey = 'panel'|'art'|'copy'|'logo'|'footer'|`image-${number}`|`text-${number}`;
/** order is from the bottom up. */
export type PosterDesign = {order?:LayerKey[]|null; images?:PosterImage[]; texts?:PosterText[]; hidden?:Removable[]; background?:string|null; panel?:string|null; font?:string|null;
  elements?:Partial<Record<PosterPart|'art'|'panel',PartDesign>>};
export type FontChoice = {label:string; stack:string; spacing?:string; line?:string; files?:Record<string,string>; scripts?:boolean};
export const fontChoices:Record<string,FontChoice>;
export function fontFaces(keys:string[], url:(file:string)=>string, text?:string):string;
export function hasIndian(text:string):boolean;
export function designFonts(design:PosterDesign|null|undefined):Record<string,FontChoice&{key:string}>;
export function applyFonts(fonts:Record<string,FontChoice>, doc?:Document):void;
export function markup(poster:{editing?:boolean; page?:number; name:string; direction:string; primary:string; secondary:string; font:string; counter:string;
  headline:string; support:string; cta:string; contact:string; art:string; logo:string|null; images?:string[]; design?:PosterDesign|null}, css:string):string;
export function posterClass(direction:string, design?:PosterDesign|null):string;
export function fitText(doc?:Document):void;
export function applyDesign(design:PosterDesign|null|undefined, doc?:Document):void;
