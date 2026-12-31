import {useEffect,useRef,useState} from 'react'
import {ChevronLeft,ChevronRight,CornerUpRight,FileCheck2,LoaderCircle,X} from 'lucide-react'
import {Button} from '@/components/ui/button'
import {Dialog,DialogContent,DialogTitle,DialogDescription} from '@/components/ui/dialog'
import {PagePicker} from '@/components/ui/page-picker'
import {Loader} from '@/components/ui/loader'
import {call} from './native'

const pageSize=50
const types:Record<string,string>={image:'图片',video:'视频',file:'文件',voice:'语音',emoji:'表情',moment:'朋友圈',link:'链接',chatrecord:'合并转发'}
const reasons:Record<string,string>={missing:'缺失',thumbnail:'仅有缩略图',unsupported:'格式不支持',encrypted:'未能读取',corrupt:'校验失败'}
type Entry={title:string,stamp:number,media:string,reason:string,label:string,account_chat:string,sender:string,anchor:string}
type Inspection={count:number,errors:number,changes:{file:string,state:string}[]}
type InspectorProps={task:any,close:()=>void,locate:(session:string,stamp:number,id:string)=>void}
export function TaskInspector({task,close,locate}:InspectorProps){
 const last=useRef(task)
 useEffect(()=>{if(task)last.current=task},[task])
 const shown=task||last.current
 return <Dialog open={!!task} onOpenChange={v=>{if(!v)close()}}>
  <DialogContent frosted triggerShape={{width:32,height:32}}
    className="flex w-[calc(100%_-_2rem)] max-h-[80vh] flex-col gap-3 p-6">
   {shown&&<InspectionBody key={shown.id} task={shown} close={close} locate={locate}/>}
  </DialogContent>
 </Dialog>
}

function InspectionBody({task,close,locate}:InspectorProps){
 const [busy,setBusy]=useState(false)
 const [check,setCheck]=useState<Inspection>(), [error,setError]=useState('')
 async function verify(){
  setBusy(true);setCheck(undefined);setError('')
  try{setCheck(await call('task_verify',{id:task.id}))}catch(e){setError((e as Error).message)}finally{setBusy(false)}
 }
 return <>
   <header className="flex shrink-0 items-center gap-3">
    <DialogTitle className="shrink-0 text-lg">归档检查</DialogTitle>
    <DialogDescription className="mt-0 min-w-0 flex-1 truncate" title={task.title}>{task.title}</DialogDescription>
    <Button variant="ghost" size="icon" aria-label="关闭" onClick={close}><X/></Button>
   </header>
   {task.receipt&&<div className="flex shrink-0 items-center gap-4 rounded-xl bg-muted/60 p-3 text-[13px]">
    <p role="status" className="flex-1 text-muted-foreground">{busy?'正在逐个比对导出文件…':check?check.errors?'发现 '+check.errors+' 处变化，已列出前 '+check.changes.length+' 项。':'已核对 '+check.count+' 个文件，内容与导出时一致。':'检查导出后文件是否有增删或改动。压缩包按整包核对。'}</p>
    <Button size="sm" variant="outline" className="rounded-full" disabled={busy} onClick={verify}>{busy?<LoaderCircle className="animate-spin"/>:<FileCheck2/>}校验归档</Button>
   </div>}
   {error&&<p role="alert" className="max-h-16 overflow-auto break-all text-sm text-red-500">{error}</p>}
   {!!check?.errors&&<div className={'min-h-12 overflow-y-auto overscroll-contain text-xs '+(task.issue_count?'max-h-[min(16vh,9rem)]':'max-h-48')}>
    {check.changes.map(c=><p className="break-all py-1" key={c.file}><span className="mr-2 text-amber-600">{c.state}</span>{c.file}</p>)}
   </div>}
   {!!task.issue_count&&<AttachmentList task={task} locate={locate}/>}
 </>
}

function AttachmentList({task,locate}:Pick<InspectorProps,'task'|'locate'>){
 const [issues,setIssues]=useState<{page:number,total:number,unique:number,items:Entry[]}>()
 const [loading,setLoading]=useState(true)
 const [failed,setFailed]=useState<{page:number,reason:string}>()
 const page=issues?.page??1, total=issues?.total??task.issue_count
 const pages=Math.ceil(total/pageSize)
 async function load(next:number){
  setLoading(true);setFailed(undefined)
  try{
   const result=await call('task_issues',{id:task.id,offset:(next-1)*pageSize})
   // The page number, its rows and a fresh scroll viewport change together.
   setIssues({...result,page:next})
  }catch(e){setFailed({page:next,reason:(e as Error).message})}finally{setLoading(false)}
 }
 useEffect(()=>{void load(1)},[task.id])
 return <>
    <div className="flex shrink-0 items-center justify-between gap-2 text-sm">
     <strong className="shrink-0">附件明细 · {total} 项</strong>
     {loading?<Loader size={16}/>:failed?<button title={failed.reason} className="truncate text-xs text-red-500" onClick={()=>load(failed.page)}>重试 · {failed.reason}</button>:
      issues&&<span className="text-xs text-muted-foreground">按文件标识去重后约 {issues.unique} 项</span>}
    </div>
    <div key={page} aria-label="附件明细" role="region" aria-busy={loading} className="min-h-[61px] overflow-y-auto overscroll-contain"
      style={{height:Math.min(8,total)*61}}>
      {!total&&<p className="text-center text-sm text-muted-foreground">暂无可见的附件记录</p>}
      {issues?.items.map((it,i)=><div key={i} className="flex items-center gap-3 border-b border-border/60 py-2.5 text-sm">
        <div className="min-w-0 flex-1">
         <p className="truncate" title={it.label}>{types[it.media]||it.media} {it.label}</p>
         <p className="mt-1 truncate text-xs text-muted-foreground">{[it.title,it.sender,it.stamp?new Date(it.stamp*1000).toLocaleString('zh-CN',{hour12:false}):''].filter(Boolean).join(' · ')}</p>
        </div>
        <span className="shrink-0 text-xs text-amber-600 dark:text-amber-400">{reasons[it.reason]||it.reason}</span>
        {it.account_chat&&it.anchor&&<Button size="icon" variant="ghost" aria-label="定位原消息" title="定位原消息" disabled={loading} onClick={()=>locate(it.account_chat,it.stamp,it.anchor)}><CornerUpRight/></Button>}
      </div>)}
    </div>
    {pages>1&&<nav aria-label="附件分页" className="flex shrink-0 items-center justify-end gap-1 text-xs">
     <Button variant="ghost" size="icon" className="size-8" aria-label="上一页" disabled={loading||page<=1} onClick={()=>load(page-1)}><ChevronLeft/></Button>
     <PagePicker page={page} total={pages} disabled={loading} onChange={load}/>
     <Button variant="ghost" size="icon" className="size-8" aria-label="下一页" disabled={loading||page>=pages} onClick={()=>load(page+1)}><ChevronRight/></Button>
    </nav>}
 </>
}
