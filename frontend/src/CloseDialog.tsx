import {useEffect,useRef,useState} from 'react'
import {CircleAlert,Power,PanelBottomClose,X} from 'lucide-react'
import {Dialog,DialogContent,DialogTitle,DialogDescription} from '@/components/ui/dialog'
import {SegmentedControl} from '@/components/ui/segmented-control'
import {Button} from '@/components/ui/button'
import {SelectionCheckbox} from '@/components/ui/batch-selection-checkbox'
import {toast} from '@/components/ui/toast'
import {call} from './native'

type Action='ask'|'exit'|'background'
type Status={action:Action;planned:boolean;busy:boolean;media?:boolean;scheduled?:boolean}
const options=[{label:'每次询问',value:'ask'},{label:'后台运行',value:'background'},{label:'退出软件',value:'exit'}] as const

export function CloseSettings({value,refresh}:{value:Action;refresh:()=>Promise<any>}){
  const [pending,setPending]=useState(false)
  async function save(action:Action){
    setPending(true)
    try{await call('settings',{close_action:action});await refresh()}
    catch(e){toast.error(String(e))}
    finally{setPending(false)}
  }
  return <section className="settings-card">
    <header className="settings-card-heading"><h3><PanelBottomClose/>关闭主窗口时</h3>
      <Button variant="ghost" size="sm" className="rounded-full" onClick={()=>window.dispatchEvent(new Event('moect-exit'))}>退出软件</Button>
    </header>
    <SegmentedControl label="关闭主窗口时" options={options} value={value||'ask'} onChange={save} disabled={pending}/>
    <p className="mt-3 text-xs leading-relaxed text-muted-foreground">后台运行时任务会继续执行。如有定时计划、自动补图或进行中的任务，退出前会再次确认。</p>
  </section>
}

export function CloseDialog(){
  const [status,setStatus]=useState<Status>()
  const [warn,setWarn]=useState(false),[remember,setRemember]=useState(false)
  const [busy,setBusy]=useState(false),locked=useRef(false)
  async function act(action:Action|'request'|'force',save=false,confirmed=false){
    if(locked.current)return
    locked.current=true
    setBusy(true)
    try{
      const state:Status=await call('close_status')
      if(action==='request'||action==='force'){
        setRemember(false)
        action=action==='force'?'exit':state.action
      }
      const warning=action==='exit'&&!confirmed&&(state.planned||state.busy)
      if(action==='ask'||warning){
        setStatus(state);setWarn(warning);return
      }
      if(save)await call('settings',{close_action:action})
      const done=await call(action==='background'?'window_background':'window_close',{confirmed})
      if(done===false){setStatus(await call('close_status'));setWarn(true);return}
      setStatus(undefined)
    }catch(e){toast.error(String(e))}
    finally{locked.current=false;setBusy(false)}
  }
  useEffect(()=>{
    const request=()=>void act('request'),exit=()=>void act('force')
    window.addEventListener('moect-close',request)
    window.addEventListener('moect-exit',exit)
    return ()=>{window.removeEventListener('moect-close',request);window.removeEventListener('moect-exit',exit)}
  },[])
  const Icon=warn?CircleAlert:Power
  const plans=status?.media?(status.scheduled?'定时导出、快照刷新和自动补图':'自动补图'):'定时导出和快照刷新'
  return <Dialog open={!!status} onOpenChange={value=>{if(!value&&!busy)setStatus(undefined)}}>
    <DialogContent frosted className="w-[calc(100%_-_2rem)] max-w-md p-6">
      <div className="flex items-center gap-3">
        <span className="grid size-10 place-items-center rounded-2xl bg-primary/10 text-primary"><Icon size={20}/></span>
        <DialogTitle>{warn?'确认退出 Moect？':'关闭主窗口'}</DialogTitle>
        <Button variant="ghost" size="icon" className="ml-auto size-8 rounded-full" aria-label="取消关闭" disabled={busy} onClick={()=>setStatus(undefined)}><X size={16}/></Button>
      </div>
      <DialogDescription className="mt-4 text-sm leading-relaxed">
        {warn?<>{status?.planned&&('退出后，'+plans+'将暂停，下次启动后按设置恢复。')}{status?.busy&&'当前还有任务正在处理，退出将中断这些任务。'}</>:'后台运行时任务会继续执行。你可以在「设置 → 关闭主窗口时」更改选择或恢复提示。'}
      </DialogDescription>
      <div className="mt-5 flex flex-wrap items-center justify-end gap-2">
        {!warn&&<div className="mr-auto flex text-[13px]">
          <SelectionCheckbox label="不再提示" showLabel checked={remember} disabled={busy} onCheckedChange={setRemember}/>
        </div>}
        <Button disabled={busy} variant="outline" className="rounded-full" onClick={()=>void act('exit',remember,warn)}>{warn?'仍要退出':'退出软件'}</Button>
        <Button disabled={busy} className="rounded-full" onClick={()=>void act('background',!warn&&remember)}>后台运行</Button>
      </div>
    </DialogContent>
  </Dialog>
}
