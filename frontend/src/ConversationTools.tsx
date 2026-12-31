import {useLayoutEffect,useRef,useState,type ReactNode} from 'react'
import {AnimatePresence,motion,useReducedMotion} from 'framer-motion'
import {ArrowLeft, ArrowRight, FolderPlus, History, Pencil, Trash2, X} from 'lucide-react'
import {Dialog, DialogContent, DialogTitle, DialogDescription, type DialogTriggerShape} from '@/components/ui/dialog'
import {Button} from '@/components/ui/button'
import {Input} from '@/components/ui/input'
import {Switch} from '@/components/ui/switch'
import {Loader} from '@/components/ui/loader'
import {call} from './native'
import {toast} from '@/components/ui/toast'

type Group = {id:string,name:string,sessions:string[],revision:number}
type ContactHistory = {enabled:boolean,baseline:number,rows:{stamp:number,event:string,previous:string,current:string}[]}
type Props = {open:boolean,scope:string,shape?:DialogTriggerShape,selected:string[],sessions:{username:string,display:string}[],close:()=>void,select:(ids:string[])=>void}
const stamp=(v:number)=>new Date(v*1000).toLocaleString('zh-CN',{hour12:false})

// Keep the glass frame mounted. Only the active page scrolls, and its natural
// height drives the frame even when contact data arrives after the transition.
function GroupPage({view,children}:{view:string,children:ReactNode}){
 const body=useRef<HTMLDivElement>(null)
 const reduced=useReducedMotion()
 const direction=view==='groups'?-1:1
 useLayoutEffect(()=>{
   const content=body.current!, frame=content.parentElement!
   const observer=new ResizeObserver(()=>{frame.style.height=content.offsetHeight+'px'})
   observer.observe(content)
   return ()=>observer.disconnect()
 },[])
 return <div>
  <div className="overflow-hidden motion-safe:transition-[height] motion-safe:duration-300 motion-safe:ease-[var(--dialog-spring)]">
   <div ref={body}>
    <AnimatePresence initial={false} mode="wait" custom={direction}>
     <motion.div key={view} className="flex max-h-[min(78vh,650px)] flex-col gap-4 p-6"
      initial={reduced?false:{opacity:0,x:direction*18}} animate={{opacity:1,x:0}}
      exit={reduced?undefined:'leave'} variants={{leave:(d:number)=>({opacity:0,x:-d*12,pointerEvents:'none',transition:{duration:.1}})}}
      transition={{duration:.23,ease:'easeOut'}}>
      {children}
     </motion.div>
    </AnimatePresence>
   </div>
  </div>
 </div>
}

export function ConversationTools({open,scope,shape,selected,sessions,close,select}:Props){
 const [groups,setGroups]=useState<Group[]>([]), [history,setHistory]=useState<ContactHistory>()
 const [contacts,setContacts]=useState(false), [busy,setBusy]=useState(false)
 const [current,setCurrent]=useState(''), [name,setName]=useState(''),[confirm,setConfirm]=useState(false)
 const [limit,setLimit]=useState(60)
 const group=groups.find(g=>g.id===current)
 const members=new Set(group?.sessions)
 const fail=(e:unknown)=>toast.error((e as Error).message)
 useLayoutEffect(()=>{
   if(!open)return
   let live=true
   setGroups([]);setHistory(undefined);setBusy(true);setConfirm(false)
   setContacts(false);setCurrent('');setName('');setLimit(60)
   call('collections',{scope}).then(data=>{if(live)setGroups(data)}).catch(fail).finally(()=>{if(live)setBusy(false)})
   return ()=>{live=false}
 },[scope,open])
 function edit(g?:Group){setCurrent(g?.id||'');setName(g?.name||'');setConfirm(false);setLimit(60)}
 async function apply(op:string,target=group,ids=selected){
   if(busy)return
   setBusy(true)
   try{
     const next:Group[]=await call('collections',{op,scope,name,id:target?.id,revision:target?.revision,sessions:ids})
     setGroups(next)
     if(op==='create'||op==='delete'||op==='rename'){edit();toast.success(op==='delete'?'已删除分组，原会话已保留':'已保存分组')}
     else if(op==='add')toast.success('已加入分组')
   }catch(e){fail(e)}finally{setBusy(false)}
 }
 async function showChanges(enabled?:boolean){
   setBusy(true);setConfirm(false);setLimit(60);setContacts(true)
   try{setHistory(await call('contact_changes',{scope,enabled}))}
   catch(e){if(enabled===undefined)setContacts(false);fail(e)}
   finally{setBusy(false)}
 }
 const more=<Button size="sm" variant="ghost" onClick={()=>setLimit(v=>v+100)}>加载更多</Button>
 const rows=group?sessions.filter(s=>members.has(s.username)):[]
 return <Dialog open={open} onOpenChange={v=>{if(!v&&!busy)close()}}>
  <DialogContent frosted triggerShape={shape} className="w-[calc(100%_-_2rem)]">
   <GroupPage view={contacts?'contacts':group?'edit':'groups'}>
   <div className="flex shrink-0 items-center justify-between gap-3">
    <DialogTitle className="text-lg font-semibold">{contacts?'联系人变化':group?'编辑分组':'会话分组'}</DialogTitle>
    <div className="flex items-center gap-1">
     <Button size="sm" variant="ghost" disabled={busy} onClick={()=>contacts||group?(setContacts(false),edit()):showChanges()}>
      {contacts||group?<><ArrowLeft/>返回分组</>:<><History/>联系人变化</>}
     </Button>
     <Button aria-label="关闭" size="icon" variant="ghost" disabled={busy} onClick={close}><X/></Button>
    </div>
   </div>
   {contacts?<><DialogDescription className="shrink-0 leading-relaxed">对比本机两次完整快照中的通讯录。未出现可能是同步不完整，无法判断对方是否删除了好友。</DialogDescription>
    <label className="flex shrink-0 items-center justify-between rounded-xl bg-muted/60 p-3 text-sm">仅在此账号记录变化
     {!history&&busy?<Loader size={18}/>:<Switch aria-label="记录联系人变化" checked={!!history?.enabled} disabled={busy} onCheckedChange={v=>v?showChanges(true):setConfirm(true)}/>}
    </label>
    {confirm&&<div className="flex items-center gap-2 text-sm"><span className="mr-auto">停用将清空本地记录。</span>
     <Button size="sm" variant="ghost" onClick={()=>setConfirm(false)}>取消</Button>
     <Button size="sm" disabled={busy} onClick={()=>showChanges(false)}>停用并清空</Button></div>}
    {history?.enabled&&<div className="min-h-0 overflow-y-auto overscroll-contain text-sm">
      {!history.rows.length&&<p className="py-6 text-center text-muted-foreground">{history.baseline?'已记录当前通讯录，等待下次快照':'当前没有可对比的完整通讯录'}</p>}
      {history.rows.slice(0,limit).map((item,i)=><div key={i} className="border-b border-border/60 py-3">
       <div className="flex items-center gap-2 text-xs text-muted-foreground"><span className="font-medium text-primary">{item.event}</span>{stamp(item.stamp)}</div>
       <div className="mt-1 break-all">{[item.previous,item.current].filter(Boolean).join(' → ')}</div>
      </div>)}
      {history.rows.length>limit&&more}
    </div>}
   </>:<>
    <DialogDescription className="shrink-0 leading-relaxed">{group?'移出分组不会删除聊天记录。':selected.length?'已选 '+selected.length+' 个会话。可以新建分组，也能加入已有分组。':'在会话列表里多选好友或群聊，点击「分组」即可保存。点击已有分组可一次选中。'}</DialogDescription>
    {(!!selected.length||group)&&<form className="flex shrink-0 gap-2" onSubmit={e=>{e.preventDefault();void apply(group?'rename':'create')}}>
     <Input value={name} placeholder="分组名称" maxLength={40} className="rounded-full" onChange={e=>setName(e.target.value)}/>
     <Button className="rounded-full" disabled={busy||!name.trim()}>{group?'保存名称':'新建分组'}</Button>
    </form>}
    <div className="min-h-0 space-y-1 overflow-y-auto overscroll-contain text-sm">
     {group?<>
      {rows.slice(0,limit).map(s=><div key={s.username} className="flex items-center justify-between gap-3 border-b border-border/50 py-2">
       <span className="truncate">{s.display}</span><Button variant="ghost" size="sm" disabled={busy} onClick={()=>apply('remove',group,[s.username])}>移出</Button>
      </div>)}
      {rows.length>limit&&more}
     </>:groups.length?groups.map(g=><div key={g.id} className="flex items-center gap-1 rounded-xl bg-muted/50 px-3 py-2">
      <button disabled={!g.sessions.length||busy} onClick={()=>select(g.sessions)} className="flex min-w-0 flex-1 items-center gap-2 text-left hover:text-primary disabled:opacity-50">
       <span className="truncate font-medium">{g.name}</span><span className="text-xs tabular-nums text-muted-foreground">{g.sessions.length}</span><ArrowRight className="size-4 shrink-0"/>
      </button>
      {!!selected.length&&<Button variant="ghost" size="sm" disabled={busy} onClick={()=>apply('add',g)}><FolderPlus/>加入</Button>}
      <Button variant="ghost" size="icon" aria-label={'编辑'+g.name} disabled={busy} onClick={()=>edit(g)}><Pencil/></Button>
     </div>):<p className="py-6 text-center text-muted-foreground">{busy?'正在读取分组…':'还没有分组'}</p>}
    </div>
    {group&&<footer className="flex shrink-0 items-center gap-2">
     <Button variant="ghost" size="sm" className="text-red-500" disabled={busy} onClick={()=>confirm?apply('delete'):setConfirm(true)}><Trash2/>{confirm?'确认删除分组':'删除分组'}</Button>
     {confirm&&<Button size="sm" variant="ghost" onClick={()=>setConfirm(false)}>取消</Button>}
     <Button className="ml-auto rounded-full" size="sm" disabled={!group.sessions.length||busy} onClick={()=>select(group.sessions)}>选中此组</Button>
    </footer>}
   </>}
   </GroupPage>
  </DialogContent>
 </Dialog>
}
