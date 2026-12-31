import {useMemo} from 'react'
import {ArrowUpRight, BookMarked, Clipboard, History, MessageCircle, MessagesSquare} from 'lucide-react'
import {Button} from '@/components/ui/button'
import {SegmentedControl} from '@/components/ui/segmented-control'

export type ReplySource={time:string;speaker:string;chat:string;text:string;role?:'我'|'对方'|'参考'|'未知'}
type Props={
  rows:ReplySource[];included:Set<number>;linked:boolean;reading:boolean;busy:boolean
  tones:string[];tone:string;setTone:(tone:string)=>void
  draft:string;edit:(text:string)=>void;previous?:string;swap:()=>void
  jump:(index:number)=>void;notify:(message:string)=>void
}

// Summarize only the currently checked, already masked samples. No persistent profile.
function profile(rows:ReplySource[],selected:Set<number>){
  let own=0,chars=0,last=-1,refs=0,used=0
  const phrases=new Map<string,number>()
  const emoji=new Map<string,number>()
  for(const [i,row] of rows.entries()){
    if(row.role==='参考')refs++
    if(!selected.has(i))continue
    if(row.role==='参考')used++
    if(row.role==='对方')last=i
    if(row.role!=='我')continue
    const text=row.text.trim()
    own++
    chars+=Array.from(text).length
    for(const icon of text.match(/\p{Extended_Pictographic}(?:\uFE0F|\p{Emoji_Modifier}|\u200D\p{Extended_Pictographic})*|\[(?:微笑|偷笑|呲牙|捂脸|旺柴|爱心|鼓掌|破涕为笑|笑脸|强|抱拳|玫瑰|流泪|嘿哈|耶|机智|捂脸哭|OK)\]/gu)||[])
      emoji.set(icon,(emoji.get(icon)||0)+1)
    for(const phrase of new Set(text.split(/[\s，。？！、,.!?~～]+/u))){
      if(/^[\p{Script=Han}a-zA-Z]{1,8}$/u.test(phrase))
        phrases.set(phrase,(phrases.get(phrase)||0)+1)
    }
  }
  const top=(items:Map<string,number>,threshold:number)=>[...items].filter(([,n])=>n>=threshold)
    .sort((a,b)=>b[1]-a[1]).slice(0,3).map(([s])=>s).join('  ')
  return {own,average:own?Math.round(chars/own):0,last,refs,used,phrases:top(phrases,2),icons:top(emoji,1)}
}

export function ReplyDraft({rows,included,linked,reading,busy,tones,tone,setTone,draft,edit,previous,swap,jump,notify}:Props){
  const {own,average,last,refs,used,phrases,icons}=useMemo(()=>profile(rows,included),[rows,included])
  async function copy(){
    try{await navigator.clipboard.writeText(draft);notify('已复制草稿')}
    catch{notify('请选中草稿文字复制')}
  }
  return <section className="assistant-panel reply-panel min-h-0 overflow-y-auto">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="flex items-center gap-2"><MessageCircle size={17} className="text-primary"/>{reading?'回复草稿':'最近的来信'}</h3>
      {reading?<div className="flex flex-wrap gap-1">
        {previous!==undefined&&<Button size="sm" variant="ghost" disabled={busy} onClick={swap}><History/>切换上一稿</Button>}
        <Button size="sm" variant="outline" disabled={!draft.trim()} onClick={copy}><Clipboard/>复制草稿</Button>
      </div>:last>=0&&<Button size="sm" variant="ghost" onClick={()=>jump(last+1)}>定位原文<ArrowUpRight/></Button>}
    </div>
    {reading?<textarea className="plus-input reply-editor" aria-label="回复草稿" spellCheck={false} readOnly={busy} value={draft} onChange={e=>edit(e.target.value)}/>:
      <div className="reply-context">{last>=0?rows[last].text:'当前没有勾选对方的消息，请核对对话范围。'}</div>}
    <h4>回复语气</h4>
    <SegmentedControl className="max-w-full" label="回复语气" disabled={busy} value={tone} onChange={setTone}
      options={tones.map((label,i)=>({label,value:String(i)}))}/>
    {reading&&<p>选择语气后点「重新生成」。只发送已确认的资料，不会上传你编辑的草稿。</p>}
    {!reading&&<>
      <h4><MessagesSquare size={15}/>我的表达习惯</h4>
      {own?<div className="reply-patterns">
        <span>本人 {own} 条</span><span>平均 {average} 字</span>
        {phrases&&<span>常说「{phrases}」</span>}{icons&&<span>表情 {icons}</span>}
      </div>:<p>未选到可识别的本人发言，将用自然语气起草。</p>}
      {!!own&&<p>只参考已勾选的本人发言。取消勾选后，样本会同步变化。</p>}
      {linked&&<><h4><BookMarked size={15}/>知识库参考</h4>
        <p>{refs?'已选 '+used+' / '+refs+' 条。知识库摘录默认不发送，可在资料预览中勾选。':'未找到其他相关原文，将仅参考当前对话。'}</p></>}
    </>}
  </section>
}
