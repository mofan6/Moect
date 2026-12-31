import {useEffect, useState} from 'react'
import {Button} from '@/components/ui/button'
import {Dialog, DialogContent, DialogDescription, DialogTitle} from '@/components/ui/dialog'
import {toast} from '@/components/ui/toast'
import {call} from './native'

type Proposal = {id:string; title:string; description:string}

export function McpApproval({request, refresh}:{request?:Proposal; refresh:()=>Promise<void>}) {
  const [review, setReview] = useState<Proposal>()
  const [busy, setBusy] = useState(false)
  const id = request?.id
  useEffect(()=>{
    if(!request)return
    const notice = toast.info(request.title, {
      id:'mcp-action', duration:Infinity, description:'需要你在 Moect 中确认后才会执行。',
      action:{label:'查看请求', onClick:()=>setReview(request)}
    })
    return ()=>{toast.dismiss(notice)}
  },[id])
  const resolve = async(approve:boolean)=>{
    if(!review || review.id!==id || busy)return
    setBusy(true)
    try{
      await call('mcp_resolve',{id:review.id,approve})
      if(approve)toast.success('已确认 MCP 请求')
    }catch(error){
      toast.error((error as Error).message)
    }finally{
      setReview(undefined)
      setBusy(false)
      void refresh()
    }
  }
  return <Dialog open={!!review && review.id===id} onOpenChange={open=>{if(!open)void resolve(false)}}>
    <DialogContent frosted className="flex max-h-[calc(100vh_-_2rem)] w-[calc(100%_-_2rem)] max-w-md flex-col gap-4 p-6">
      <DialogTitle>{review?.title}</DialogTitle>
      <DialogDescription className="min-h-0 overflow-y-auto break-words text-sm leading-relaxed">{review?.description}</DialogDescription>
      <div className="flex justify-end gap-2">
        <Button variant="ghost" disabled={busy} onClick={()=>void resolve(false)}>拒绝</Button>
        <Button disabled={busy} onClick={()=>void resolve(true)}>确认执行</Button>
      </div>
    </DialogContent>
  </Dialog>
}
