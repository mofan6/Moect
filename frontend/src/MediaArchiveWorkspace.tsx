import {useEffect,useRef,useState} from 'react'
import {Check,Clock3,FolderOpen,ImagePlus,RefreshCw,ScanSearch,Search,ShieldCheck,Square} from 'lucide-react'
import {Dialog,DialogContent,DialogTitle,WorkspaceTitlebar,type DialogTriggerShape} from '@/components/ui/dialog'
import {SelectionCheckbox} from '@/components/ui/batch-selection-checkbox'
import {Switch} from '@/components/ui/switch'
import {Button} from '@/components/ui/button'
import {PillDropdown} from '@/components/ui/pill-dropdown'
import {Loader} from '@/components/ui/loader'
import type {Plugin} from './PluginsPage'
import {call} from './native'
import './media-archive.css'

type Entry={key:string;name:string;folder:string;format:string;created:string;count:number;sessions:number}
type Model={reason?:string;source:string;entries:Entry[];targets:string[];intervals:number[];defaultInterval:number;minutes:number
  refresh:boolean;next:number;last?:number;message:string;error:boolean;running:boolean;progress:string}
type Args={item:Plugin;scope:string;shape?:DialogTriggerShape;close:()=>void;open:boolean}
const time=(value:number)=>new Date(value*1000).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false})
const interval=(value:number)=>value%60===0?('每 '+value/60+' 小时'):('每 '+value+' 分钟')

export default function MediaArchiveWorkspace({item,scope,shape,close,open}:Args){
  const [model,setModel]=useState<Model>()
  const [pending,setPending]=useState(false)
  const [notice,setNotice]=useState('')
  const [error,setError]=useState('')
  const [query,setQuery]=useState('')
  const latest=useRef(0)
  const automatic=useRef(false),edited=useRef(false)
  const {id}=item
  async function request(action='list',source?:string,update?:Model){
    const seq=++latest.current
    setError('')
    setNotice('')
    setPending(action!=='list')
    try{
      const data:Model=await call('plus_media_'+action,{id,scope,source,...(update?{
        targets:update.targets,minutes:update.minutes,refresh:update.refresh
      }:{})})
      if(latest.current!==seq)return
      automatic.current=!!(data.minutes||data.refresh)
      if(!source||action==='run'||action==='save')edited.current=false
      if(edited.current&&data.entries){
        // A background pass may start with this window open. Never discard a draft.
        const available=new Set(data.entries.map(row=>row.key))
        setModel(m=>!m?data:{...data,targets:m.targets.filter(key=>available.has(key)),
          minutes:m.minutes,refresh:m.refresh,next:m.minutes===data.minutes?data.next:0})
      }else setModel(data)
      if(action==='save')setNotice('已保存设置')
      if(action==='stop'&&!data.running)setNotice('本次检查已停止')
    }catch(e){
      if(latest.current===seq)setError((e as Error).message)
    }finally{
      if(latest.current===seq)setPending(false)
    }
  }
  useEffect(()=>{
    if(!open)return
    setModel(undefined);setQuery('')
    void request()
    return ()=>{latest.current++}
  },[open,id,scope])
  useEffect(()=>{
    if(!open||!model?.source||pending||error||(!model.running&&!automatic.current))return
    const timer=window.setTimeout(()=>void request('list',model.source),model.running?1000:5000)
    return ()=>window.clearTimeout(timer)
  },[model,open,pending,error])
  const disabled=pending||!!model?.running
  const selected=new Set(model?.targets)
  const entries=(model?.entries||[]).filter(row=>(row.name+' '+row.folder+' '+row.format).toLowerCase().includes(query.trim().toLowerCase()))
  const visible=entries.filter(r=>selected.has(r.key)).length
  function change(fields:Partial<Model>){
    edited.current=true
    setNotice('')
    setError('')
    setModel(m=>m&&{...m,...fields})
  }
  function select(keys:string[],checked:boolean){
    for(const key of keys)checked?selected.add(key):selected.delete(key)
    change({targets:[...selected]})
  }
  return <Dialog open={open} onOpenChange={value=>{if(!value)close()}}>
    <DialogContent workspace frosted triggerShape={shape} className="moect-chat-preview" aria-describedby={undefined}>
      <WorkspaceTitlebar backLabel={'关闭'+item.name}>
        <DialogTitle className="flex items-center gap-2 text-base"><ImagePlus className="size-4 text-primary"/>{item.name}</DialogTitle>
        <span className="text-xs text-muted-foreground" role="status">{notice}</span>
      </WorkspaceTitlebar>
      <div className="media-archive">
        {error&&<div className="assistant-error" role="alert">{error}
          <Button variant="ghost" size="sm" onClick={()=>request()}>重新加载</Button>
        </div>}
        {!model&&!error&&<div className="m-auto"><Loader/></div>}
        {model?.reason?<div className="media-empty"><FolderOpen/>{model.reason}</div>:model&&<>
          <main>
            <section className="assistant-panel media-select" aria-label="可补图的归档">
              <header>
                <h3>选择已有归档</h3>
                <span className="text-xs text-muted-foreground">已选 {selected.size} / {model.entries.length}</span>
              </header>
              <div className="relative mt-3">
                <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"/>
                <input type="search" className="plus-input !pl-9" placeholder="搜索归档名称、文件夹或格式" aria-label="搜索归档" value={query} onChange={e=>setQuery(e.target.value)}/>
              </div>
              {entries.length>0?<div className="media-list">
                {entries.map(r=><SelectionCheckbox key={r.key} label={'选择归档 '+r.name+' '+r.format.toUpperCase()+' '+r.created}
                  title={r.folder} checked={selected.has(r.key)} disabled={disabled} onCheckedChange={on=>select([r.key],on)}>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{r.name}</span>
                    <span className="mt-1 block truncate text-xs text-muted-foreground">{r.created} · {r.count.toLocaleString()} 条{r.sessions>1?' · '+r.sessions+' 个会话':''}</span>
                  </span>
                  <small>{r.format.toUpperCase()}</small>
                </SelectionCheckbox>)}
              </div>:<div className="media-empty">
                <FolderOpen/>
                {model.entries.length?'没有匹配的归档':'暂无可补图的归档'}
                {!model.entries.length&&<p>请先在会话页导出 HTML、JSON 或 JSONL，关闭压缩、脱敏和快速导出，保留任务记录。</p>}
              </div>}
              <footer>
                <SelectionCheckbox label={query?'全选匹配':'全选'} showLabel disabled={disabled||!entries.length}
                  checked={!visible?false:visible===entries.length?true:'mixed'} onCheckedChange={on=>select(entries.map(r=>r.key),on)}/>
                <Button variant="ghost" disabled={disabled||(!selected.size&&!model.minutes&&!model.refresh)} size="sm" onClick={()=>change({targets:[],minutes:0,refresh:false})}>清空选择</Button>
              </footer>
            </section>
            <section className="assistant-panel media-policy">
              <h3>自动补图</h3>
              <p>在微信中打开原图后，Moect 会在下次检查时尝试补齐缺图和缩略图。</p>
              <div className="media-setting">
                <RefreshCw/><span>刷新快照后检查</span>
                <Switch aria-label="刷新快照后检查" checked={model.refresh} disabled={disabled} onCheckedChange={refresh=>change({refresh})}/>
              </div>
              <div className="media-setting">
                <Clock3/><span>定期检查</span>
                <Switch aria-label="定期检查" checked={!!model.minutes} disabled={disabled} onCheckedChange={on=>change({minutes:on?model.defaultInterval:0})}/>
              </div>
              {!!model.minutes&&<div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                <PillDropdown frosted align="start" ariaLabel="检查间隔" disabled={disabled} value={String(model.minutes)}
                  options={model.intervals.map(v=>({value:String(v),label:interval(v)}))}
                  onChange={n=>change({minutes:Number(n),next:0})}/>
                {model.next>0&&<span className="text-xs text-muted-foreground">下次 {time(model.next)}</span>}
              </div>}
              <div className="media-note">
                <span><ShieldCheck/>仅访问本地文件</span>
                <p>不联网下载，不追加消息。只在软件运行时检查，退出或停用插件后暂停。</p>
              </div>
              <div aria-live="polite" className="media-status">
                {model.running?<span className="flex items-center gap-2"><Loader/>{model.progress}</span>:
                  model.last?<><span>上次检查 · {time(model.last)}</span><p className={model.error?'text-red-500':''}>{model.message}</p></>:
                  <span>尚未检查</span>}
              </div>
            </section>
          </main>
          <footer>
            <span className="min-w-0 flex-1 text-xs text-muted-foreground">{model.running?'关闭此窗口后将继续检查。':!selected.size?'请选择需要补图的归档。':model.minutes||model.refresh?'保存后将按设置自动检查。':'关闭自动检查后仍可手动补图。'}</span>
            {model.running?<Button variant="outline" disabled={pending} onClick={()=>request('stop',model.source)}><Square/>停止检查</Button>:<>
              <Button variant="outline" disabled={disabled||(!selected.size&&(!!model.minutes||model.refresh))} onClick={()=>request('save',model.source,model)}><Check/>保存设置</Button>
              <Button disabled={disabled||!selected.size} onClick={()=>request('run',model.source,model)}><ScanSearch/>保存并检查</Button>
            </>}
          </footer>
        </>}
      </div>
    </DialogContent>
  </Dialog>
}
