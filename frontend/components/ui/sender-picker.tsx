import {useEffect, useMemo, useRef, useState} from 'react'
import {Search, Users} from 'lucide-react'
import {call} from '@/src/native'
import {Dialog, DialogContent, DialogDescription, DialogTitle, useDialogTriggerShape} from './dialog'
import {Button} from './button'
import {PagePicker} from './page-picker'
import {SelectionCheckbox} from './batch-selection-checkbox'
import {SegmentedControl} from './segmented-control'
import {Loader} from './loader'

export type SenderFilter = {senderIds?:string[]; excludeSenders?:boolean}
type Member = {id:string; name:string}

export function SenderPicker({session, scope, value, onChange, disabled}:{
  session:string; scope?:string; value:SenderFilter; onChange:(filter:SenderFilter)=>void; disabled?:boolean
}) {
  const [open,setOpen] = useState(false)
  const [shape,record] = useDialogTriggerShape()
  const count = value.senderIds?.length || 0
  return <>
    <Button type="button" variant="outline" size="sm" disabled={disabled} aria-haspopup="dialog"
      className={'h-8 shrink-0 rounded-full text-xs '+(count?'text-primary bg-primary/5':'')}
      onClick={event=>{record(event);setOpen(true)}}>
      <Users className="size-3.5"/>{count?(value.excludeSenders?'排除 ':'只看 ')+count+' 人':'群成员'}
    </Button>
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent nested frosted triggerShape={shape}
        className="flex flex-col gap-3 p-6 max-w-md w-[calc(100%_-_2rem)] max-h-[calc(100vh_-_2rem)]">
        <DialogTitle>按群成员筛选</DialogTitle>
        <DialogDescription className="text-xs text-muted-foreground">
          按消息发送者筛选。引用和合并转发的内容会随原消息保留。
        </DialogDescription>
        <MemberList session={session} scope={scope} value={value} close={()=>setOpen(false)}
          apply={filter=>{onChange(filter);setOpen(false)}}/>
      </DialogContent>
    </Dialog>
  </>
}

function MemberList({session,scope,value,close,apply}:{
  session:string; scope?:string; value:SenderFilter; close:()=>void; apply:(filter:SenderFilter)=>void
}) {
  const [members,setMembers] = useState<Member[]>()
  const [chosen,setChosen] = useState(()=>new Set(value.senderIds))
  const [exclude,setExclude] = useState(!!value.excludeSenders)
  const [error,setError] = useState('')
  const [query,setQuery] = useState('')
  const [page,setPage] = useState(1)
  const list = useRef<HTMLDivElement>(null)
  useEffect(()=>{
    let current = true
    call('discovery_members',{session,scope}).then(rows=>{if(current)setMembers(rows)})
      .catch(err=>{if(current)setError(err.message)})
    return ()=>{current=false}
  },[session,scope])
  useEffect(()=>{list.current?.scrollTo(0,0)},[query,page])
  const matches = useMemo(()=>{
    const text = query.trim().toLowerCase()
    return (members||[]).filter(row=>!text || row.name.toLowerCase().includes(text) || row.id.toLowerCase().includes(text))
  },[members,query])
  const count = matches.reduce((n,row)=>n+Number(chosen.has(row.id)),0)
  const pages = Math.ceil(matches.length/40)
  function toggle(rows:Member[], checked:boolean) {
    const next = new Set(chosen)
    for (const row of rows) checked ? next.add(row.id) : next.delete(row.id)
    setChosen(next)
  }
  return <>
    <SegmentedControl<'only'|'except'> label="筛选方式" value={exclude?'except':'only'}
      onChange={mode=>setExclude(mode==='except')} options={[{value:'only',label:'只看所选'},{value:'except',label:'排除所选'}]}/>
    <label className="flex shrink-0 items-center gap-2 rounded-full bg-muted/60 px-3 h-9 focus-within:ring-2 focus-within:ring-primary/40">
      <Search className="size-4 text-muted-foreground"/>
      <input type="search" autoComplete="off" aria-label="查找群成员" placeholder="搜索昵称、备注或 ID"
        className="min-w-0 flex-1 bg-transparent text-sm outline-none" value={query}
        onChange={event=>{setQuery(event.target.value);setPage(1)}}/>
    </label>
    <div className="flex items-center gap-3 px-2.5 text-[13px]">
      <SelectionCheckbox label="全选" showLabel title="选择全部搜索结果，包含其他页"
        disabled={!matches.length} checked={count===0?false:count===matches.length || 'mixed'}
        onCheckedChange={checked=>toggle(matches,checked)}/>
      <span className="flex-1 text-muted-foreground tabular-nums">已选 {chosen.size} 人</span>
      {pages>1 && <PagePicker page={page} total={pages} onChange={setPage}/>}
    </div>
    <div ref={list} className="min-h-0 overflow-y-auto overscroll-contain space-y-1" style={{height:'min(34vh, 288px)'}}>
      {error?<p role="alert" className="text-sm text-red-500">{error}</p>
        :!members?<Loader className="mx-auto mt-6" size={20}/>
        :!matches.length?<p className="text-center text-sm text-muted-foreground py-6">未找到匹配的发言人</p>
        :matches.slice((page-1)*40,page*40).map(row=>
          <SelectionCheckbox key={row.id} label={row.name+' '+row.id} title={row.name+' · '+row.id}
            checked={chosen.has(row.id)} onCheckedChange={checked=>toggle([row],checked)}>
            <span className="min-w-0">
              <span className="block truncate text-sm font-medium">{row.name}</span>
              <span className="block truncate text-xs text-muted-foreground">{row.id}</span>
            </span>
          </SelectionCheckbox>)}
    </div>
    <div className="flex gap-2 justify-end">
      <Button variant="ghost" className="mr-auto" onClick={()=>apply({senderIds:undefined,excludeSenders:false})}>恢复全部</Button>
      <Button variant="ghost" onClick={close}>取消</Button>
      <Button disabled={!chosen.size || !members} onClick={()=>apply({senderIds:[...chosen],excludeSenders:exclude})}>应用</Button>
    </div>
  </>
}
