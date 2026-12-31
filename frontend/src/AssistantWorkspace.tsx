import {useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react'
import {ArrowLeft, ArrowRight, BookMarked, Check, CheckCheck, ChevronDown, Clipboard, Cpu, FileText, KeyRound, LockKeyhole, Plus, ScanText, Search, Send, ShieldCheck, Trash2, X} from 'lucide-react'
import {Dialog, DialogContent, DialogTitle, WorkspaceTitlebar, useDialogTriggerShape, type DialogTriggerShape} from '@/components/ui/dialog'
import {Button} from '@/components/ui/button'
import {DateRangePicker} from '@/components/ui/date-range-picker'
import {Loader} from '@/components/ui/loader'
import {PillDropdown} from '@/components/ui/pill-dropdown'
import {SelectionCheckbox} from '@/components/ui/batch-selection-checkbox'
import {Switch} from '@/components/ui/switch'
import {call} from './native'
import {AssistantAnswer,answerText} from './AssistantAnswer'
import {ReplyDraft,type ReplySource as Source} from './ReplyDraft'
import {SegmentedControl} from '@/components/ui/segmented-control'
import './assistant-workspace.css'
import type {Plugin} from './PluginsPage'

type Provider={id:string;name:string;host:string;model:string;stored:boolean;remembered:boolean}
type Library={id:string;name:string;sessions:string[];start:string;end:string}
type Options={provider:string;providers:Provider[];tasks:string[];sets:Library[];bge:boolean;secure:boolean;canLink?:boolean}
type Preview={rows:Source[];token:string;query:string;provider:string;model:string;scanned:number;task:string;partial:boolean;limited:boolean;shortened:number;sizes:number[];budget:number;fanIn:number}
type Session={username:string;display:string;is_group?:boolean;category?:string}
type Args={item:Plugin;scope:string;shape?:DialogTriggerShape;close:()=>void;open:boolean}
type Mode='select'|'preview'|'result'

function ProviderPanel({data,apply,back,id,notify,saving,setSaving}:{
  data:Options;apply:(removed?:string)=>Promise<void>;back:()=>void;id:string;notify:(text:string)=>void
  saving:boolean;setSaving:(saving:boolean)=>void
}){
  const [provider,setProvider]=useState(data.provider)
  const chosen=data.providers.find(p=>p.id===provider)!
  const [model,setModel]=useState(chosen.model)
  const [key,setKey]=useState('')
  const [remember,setRemember]=useState(chosen.remembered)
  const [error,setError]=useState('')
  const local=provider==='ollama'
  const [options,setOptions]=useState<string[]>([])
  const [fetching,setFetching]=useState(false)
  const blocked=saving||fetching
  const needsKey=!local&&!key.trim()&&!chosen.stored
  async function fetchModels(){
    if(blocked||needsKey)return
    setFetching(true);setError('')
    try{
      const names:string[]=await call('plus_models',{id,provider,key})
      setOptions(names)
      if(names.length===1)setModel(names[0])
    }catch(e){setError((e as Error).message)}
    finally{setFetching(false)}
  }
  async function save(remove=false){
    setSaving(true);setError('')
    try{
      await call('plus_configure',{provider,model,id,key,remember,remove})
      setKey('');setOptions([])
      await apply(remove?provider:undefined)
      if(!remove)back()
      notify(remove?'已清除该服务的密钥':'模型设置已保存')
    }catch(e){setError((e as Error).message)}
    finally{setSaving(false)}
  }
  return <>
    <div className="flex items-center gap-2">
      <KeyRound size={18} className="text-primary"/>
      <DialogTitle className="flex-1">模型设置</DialogTitle>
      <Button data-nested-close="" variant="ghost" size="icon" className="size-8" aria-label="关闭模型设置" disabled={saving} onClick={back}><X/></Button>
    </div>
    <div className="assistant-field">
      <label>服务商</label>
      <PillDropdown frosted disabled={blocked} ariaLabel="模型服务商" align="start" value={provider} options={data.providers.map(p=>({value:p.id,label:p.name}))} onChange={value=>{
        const p=data.providers.find(p=>p.id===value)!
        setProvider(value);setKey('');setOptions([]);setRemember(p.remembered);setModel(p.model);setError('')
      }}/>
    </div>
    {!local&&<>
      <label className="assistant-field">API Key<input type="password" autoComplete="off" spellCheck={false} className="plus-input font-mono" value={key} maxLength={512}
        disabled={blocked} onChange={e=>{setKey(e.target.value);setOptions([])}} placeholder={chosen.stored?'已配置 · 留空保持原密钥':'粘贴你的 API Key'}/></label>
      {data.secure&&<label className="flex items-center gap-2 text-[13px]"><Switch aria-label="使用系统加密保存密钥" checked={remember} disabled={!key} onCheckedChange={setRemember}/>使用系统加密保存新密钥</label>}
    </>}
    <div className="assistant-field">
      <label htmlFor="plus-model">模型名称</label>
      <div className="flex items-center gap-2">
        <input id="plus-model" className="plus-input flex-1" value={model} disabled={blocked} maxLength={128} onChange={e=>setModel(e.target.value)} placeholder={chosen.model}/>
        {options.length?<PillDropdown frosted ariaLabel="选择模型" disabled={blocked} value={model} onChange={setModel}
          menuClassName="max-w-[min(450px,80vw)] [&_span]:break-all [&_span]:whitespace-normal"
          options={options.map(value=>({value,label:value}))} leadingAction={{label:'刷新列表',onSelect:fetchModels}}
          trigger={<Button variant="outline" disabled={blocked}>选择模型{fetching?<Loader/>:<ChevronDown/>}</Button>}/>:
          <Button variant="outline" disabled={blocked||needsKey} onClick={fetchModels}>{fetching?<Loader/>:<Cpu/>}获取模型</Button>}
      </div>
      <p className="text-xs font-normal leading-5 text-muted-foreground">{options.length?'已获取 '+options.length+' 个模型，请选择支持对话的型号。':'可直接填写。获取列表仅连接所选服务，不发送聊天内容。'}</p>
    </div>
    <div className="pass-note my-5">
      <div className="flex items-center gap-2 font-medium"><ShieldCheck size={16}/>{chosen.host}{local?':11434':''}</div>
      {local?'先在本机运行 Ollama 并下载对应模型。处理过程只连接本机。':'本机直接请求所选服务。密钥和聊天内容不经过 Moect 授权服务器。未开启记忆时，新密钥仅在本次运行有效。模型费用由服务商收取。'}
    </div>
    {error&&<p className="mb-3 text-sm text-red-500" role="alert">{error}</p>}
    <div className="flex flex-wrap items-center gap-2">
      {chosen.stored&&!local&&<Button variant="ghost" className="text-red-500" disabled={blocked} onClick={()=>save(true)}><Trash2/>清除密钥</Button>}
      <Button variant="outline" disabled={saving} className="ml-auto" onClick={()=>back()}>取消</Button>
      <Button disabled={blocked||!model.trim()||needsKey} onClick={()=>save()}>{saving?<Loader/>:<Check/>}保存设置</Button>
    </div>
  </>
}

const PAGE=60
const DEFAULT_ROWS=[20,60,120,300,600,1200,3000,5000]

// Sizes come from the service's exact JSON serialization, including source IDs.
// Compute the number of requests before consent. The host verifies it again.
function plan(preview:Preview, selected:Set<number>){
  let batches=0, used=0
  preview.sizes.forEach((size,index)=>{
    if(!selected.has(index))return
    if(!used||used+size>preview.budget){batches++;used=0}
    used+=size
  })
  let calls=batches
  for(let n=batches;n>1;){
    const single=n%preview.fanIn===1
    n=Math.ceil(n/preview.fanIn)
    calls+=n-Number(single)
  }
  return {batches,calls}
}

function SourceList({preview,reading,included,choose,busy,jump}:{preview:Preview;reading:boolean;included:Set<number>;choose:(i:number)=>void;busy:boolean;jump?:{n:number}}){
  const [page,setPage]=useState(0)
  const container=useRef<HTMLDivElement>(null)
  const ids=useMemo(()=>preview.rows.map((_,i)=>i).filter(i=>!reading||included.has(i)),[reading,included,preview])
  const pages=Math.ceil(ids.length/PAGE)
  const show=(num:number)=>{
    setPage(num)
    if(container.current)container.current.scrollTop=0
  }
  useLayoutEffect(()=>{
    if(!jump)return
    const next=Math.floor(ids.indexOf(jump.n-1)/PAGE)
    if(next<0)return
    setPage(next)
    const frame=requestAnimationFrame(()=>{
      const row=container.current?.querySelector<HTMLElement>('[data-evidence="'+jump.n+'"]')
      row?.focus({preventScroll:true})
      row?.scrollIntoView({block:'center',behavior:window.matchMedia('(prefers-reduced-motion:reduce)').matches?'auto':'smooth'})
    })
    return ()=>cancelAnimationFrame(frame)
  },[jump,ids,reading])
  return <div className="assistant-panel assistant-sources">
    <div className="assistant-source-head">
      <h3>{reading?(preview.rows[0]?.role?'已选资料':'引用原文'):'资料预览'}</h3>
      {pages>1?<div className="flex items-center gap-1">
        <Button size="icon" variant="ghost" className="size-7" aria-label="上一页资料" disabled={!page} onClick={()=>show(page-1)}><ArrowLeft/></Button>
        <PillDropdown frosted value={String(page)} onChange={n=>show(Number(n))} ariaLabel="资料页码" menuClassName="!max-h-60"
          options={Array.from({length:pages},(_,n)=>({value:String(n),label:'第 '+(n+1)+' 页'}))}
          trigger={<Button size="sm" variant="outline" aria-label="资料页码">{page+1} / {pages}<ChevronDown/></Button>}/>
        <Button size="icon" variant="ghost" className="size-7" aria-label="下一页资料" disabled={page+1===pages} onClick={()=>show(page+1)}><ArrowRight/></Button>
      </div>:<span className="text-xs text-muted-foreground">{ids.length} 条</span>}
    </div>
    <div ref={container} className="assistant-scroll min-h-0 flex-1 overflow-y-auto">
      {page===0&&preview.query&&<div className="assistant-question-preview"><FileText className="size-4 shrink-0"/>{preview.query}</div>}
      {ids.slice(page*PAGE,(page+1)*PAGE).map(i=>{
        const row=preview.rows[i]
        return <div className={'assistant-source '+(included.has(i)?'':'excluded')} key={i} data-evidence={i+1} tabIndex={-1}>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            {!reading&&<SelectionCheckbox label={'发送第 '+(i+1)+' 条'} checked={included.has(i)} disabled={busy} onCheckedChange={()=>choose(i)}/>}
            <strong className="text-primary">[{i+1}]</strong>{row.role==='参考'&&<span className="text-primary">知识库</span>}<span>{row.chat} · {row.speaker}</span>
            <time className="ml-auto">{row.time}</time>
          </div>
          <p className="mt-1.5 select-text whitespace-pre-wrap break-words text-[13px] leading-6">{row.text}</p>
        </div>
      })}
    </div>
  </div>
}

let requestId=0
export default function AssistantWorkspace({item,scope,shape,open,close}:Args) {
  return <Dialog open={open} onOpenChange={v=>{if(!v)close()}}>
    <DialogContent workspace frosted triggerShape={shape} className="moect-chat-preview" aria-describedby={undefined}>
      <AssistantSession key={JSON.stringify([item.id,scope])} item={item} scope={scope} open={open}/>
    </DialogContent>
  </Dialog>
}

// The dialog unmounts its content after the close animation. Keep chat rows,
// drafts, questions and the session list within that lifetime.
function AssistantSession({item,scope,open}:Pick<Args,'item'|'scope'|'open'>) {
  const id=item.id, library=item.type==='knowledge',reply=item.type==='reply'
  const [data,setData]=useState<Options>()
  const [page,setPage]=useState<Mode>('select')
  const [settingsOpen,setSettingsOpen]=useState(false)
  const [settingsShape,recordSettings]=useDialogTriggerShape()
  const settingsTrigger=useRef<HTMLButtonElement|null>(null)
  const [savingModel,setSavingModel]=useState(false)
  const [sessions,setSessions]=useState<Session[]>([])
  const [selected,setSelected]=useState<string[]>([])
  const [search,setSearch]=useState('')
  const [limit,setLimit]=useState(80)
  const [start,setStart]=useState('')
  const [end,setEnd]=useState('')
  const [setId,setSetId]=useState('')
  const [name,setName]=useState('')
  const [remove,setRemove]=useState(false)
  const [query,setQuery]=useState('')
  const [aliases,setAliases]=useState(true)
  const [redact,setRedact]=useState(true)
  const [jump,setJump]=useState<{n:number}>()
  const [manage,setManage]=useState(false)
  const [privacy,setPrivacy]=useState(false)
  const [custom,setCustom]=useState('1000')
  const [notice,notify]=useState('')
  const [completed,setCompleted]=useState(0)
  const [bge,setBge]=useState(false)
  const [task,setTask]=useState('0')
  const [count,setCount]=useState(library?'12':'120')
  const needsQuestion=library||data?.tasks[Number(task)]==='自由提问'
  const rowsLimit=Number(count==='custom'?custom:count)
  const validCount=Number.isInteger(rowsLimit)&&rowsLimit>0&&rowsLimit<=(library?100:5000)
  const [preview,setPreview]=useState<Preview>()
  const [included,setIncluded]=useState<number[]>([])
  const [answer,setAnswer]=useState('')
  const [previous,setPrevious]=useState<string>()
  const [error,setError]=useState('')
  const [busy,setBusy]=useState('')
  const [scanned,setScanned]=useState(0)
  const latest=useRef({request:'',token:'',cancelled:false})
  const [attempt,setAttempt]=useState(0)
  const load=async(removed?:string)=>{
    const next:Options=await call('plus_options',{id,scope})
    setData(next)
    if(page==='preview'&&preview&&(removed===preview.provider||preview.provider!==next.provider||preview.model!==next.providers.find(p=>p.id===next.provider)?.model)){
      // A preview is bound to its model. A completed answer is still readable.
      back()
    }
  }
  const clear=()=>{
    const prev=latest.current
    prev.cancelled=true
    if(prev.request||prev.token)void call('plus_cancel',{id,request:prev.request,token:prev.token}).catch(()=>{})
    latest.current={request:'',token:'',cancelled:false}
  }
  useEffect(()=>{
    if(!notice)return
    const timer=window.setTimeout(()=>notify(''),2400)
    return ()=>window.clearTimeout(timer)
  },[notice])
  useLayoutEffect(()=>()=>clear(),[open])
  useEffect(()=>{
    if(!open)return
    setError('')
    let live=true
    Promise.all([call('plus_options',{id,scope}),scope?call('sessions'):Promise.resolve([])]).then(([options,rows])=>{
      if(live){setData(options);setSessions(reply?rows.filter((s:Session)=>!s.is_group&&(!s.category||s.category==='friend')&&s.username!=='demo_file'):rows)}
    }).catch(e=>{if(live)setError(e.message)})
    return ()=>{live=false}
  },[id,scope,open,reply,attempt])
  useEffect(()=>{
    if(busy!=='read'&&busy!=='send')return
    const current=latest.current
    let running=false
    const timer=setInterval(async()=>{
      if(running||current.cancelled)return
      running=true
      try{
        const info=await call('plus_progress',{id,request:current.request,token:current.token})
        if(!current.cancelled){
          if(busy==='read')setScanned(info.scanned||0)
          else if(info.calls)setCompleted(info.completed)
        }
      }catch{/* transient progress errors do not invalidate the request */}
      finally{running=false}
    },650)
    return ()=>clearInterval(timer)
  },[busy])
  const visible=useMemo(()=>{
    const term=search.toLocaleLowerCase().trim()
    return sessions.filter(s=>s.display.toLocaleLowerCase().includes(term)||s.username.toLocaleLowerCase().includes(term))
  },[search,sessions])
  const active=data?.providers.find(p=>p.id===data.provider)
  const resultProvider=data?.providers.find(p=>p.id===preview?.provider)
  const ready=active&&(active.id==='ollama'||active.stored)
  const local=active?.id==='ollama'
  const total=preview?.rows.length||0
  const checked=useMemo(()=>new Set(included),[included])
  // Selecting all chat messages must never opt in to unrelated saved excerpts.
  const chatRows=useMemo(()=>preview?.rows.flatMap((row,i)=>row.role==='参考'?[]:[i])??[],[preview])
  const selectedChat=chatRows.reduce((n,i)=>n+Number(checked.has(i)),0)
  const hasConversation=selectedChat>0
  const selectChat=(all:boolean)=>{
    setJump(undefined)
    setIncluded([...included.filter(i=>preview?.rows[i].role==='参考'),...(all?chatRows:[])])
  }
  const {calls,batches}=useMemo(()=>preview?plan(preview,checked):{calls:0,batches:0},[preview,checked])
  function chooseSet(key:string){
    const row=data?.sets.find(s=>s.id===key)
    notify('');setSetId(key);setName(row?.name||'');setSelected(row?.sessions.filter(uid=>sessions.some(s=>s.username===uid))||[])
    setStart(row?.start||'');setEnd(row?.end||'');setManage(false);setRemove(false);setSearch('');setError('')
  }
  async function saveSet(deleting=false){
    if(deleting&&!remove){setRemove(true);return}
    setBusy('set');setError('')
    try{
      const result=await call(deleting?'plus_set_remove':'plus_set_save',{id,scope,setId,name,sessions:selected,start,end})
      setData({...data!,sets:result.sets})
      setManage(false)
      if(deleting)chooseSet('')
      else setSetId(result.id)
      notify(deleting?'已移除知识库范围':'已保存知识库范围')
    }catch(e){setError((e as Error).message)}
    finally{setBusy('')}
  }
  async function read(){
    setBusy('read');setScanned(0);setJump(undefined);setError('');setAnswer('');setRemove(false);setPrevious(undefined)
    clear()
    const current=latest.current
    current.request='assistant-'+Date.now()+'-'+ ++requestId
    try {
      const result:Preview=await call('plus_preview',{id,scope,request:current.request,sessions:selected,start,end,query,
        task:Number(task),limit:rowsLimit,aliases,redact,bge,knowledgeSet:reply?setId:undefined})
      if(current.cancelled){void call('plus_cancel',{id,token:result.token}).catch(()=>{});return}
      current.token=result.token;setPreview(result);setIncluded(result.rows.flatMap((row,i)=>row.role==='参考'?[]:[i]));setPage('preview')
    } catch(e){if(!current.cancelled)setError((e as Error).message)}
    finally{setBusy('')}
  }
  async function send(){
    if(busy||!preview||!included.length||!hasConversation)return
    setBusy('send');setCompleted(0);setError('')
    const current=latest.current
    try{
      const result=await call('plus_send',{id,scope,token:preview.token,approved:true,approvedCalls:calls,selected:included,task:Number(task)})
      if(current.cancelled){
        if(result.token)void call('plus_cancel',{id,token:result.token}).catch(()=>{})
        return
      }
      if(reply){
        current.token=result.token
        setPreview({...preview,token:result.token})
        if(page==='result')setPrevious(answer)
      }
      setJump(undefined);setAnswer(result.answer);setPage('result')
    }catch(e){if(!current.cancelled)setError((e as Error).message)}
    finally{if(!current.cancelled)setBusy('')}
  }
  const back=()=>{clear();setPreview(undefined);setAnswer('');setPrevious(undefined);setError('');setPage('select')}
  const stop=()=>{
    if(reply&&page==='result'){
      clear()
      setError('已停止生成，当前草稿仍可编辑和复制。如需重试，请重新选择资料。')
    }else back()
    setBusy('')
  }
  const settings=(event:React.MouseEvent<HTMLButtonElement>)=>{
    settingsTrigger.current=event.currentTarget
    recordSettings(event)
    setSettingsOpen(true)
  }
  const header=<div className="flex min-w-0 flex-wrap items-center gap-2">
    <DialogTitle className="text-base">{item.name}</DialogTitle>
    {!(reply&&page==='result')&&data&&<Button size="sm" variant="outline" disabled={!!busy} aria-haspopup="dialog" onClick={settings}><KeyRound/>{ready?active.name:'模型设置'}</Button>}
    <span className="min-w-0 truncate text-xs font-normal text-muted-foreground" role="status">{notice}</span>
  </div>
  return <>
      <WorkspaceTitlebar backLabel={'关闭'+item.name}>{header}</WorkspaceTitlebar>
      {data&&<Dialog open={open&&settingsOpen} onOpenChange={v=>{if(!savingModel)setSettingsOpen(v)}}>
        <DialogContent nested frosted triggerShape={settingsShape} aria-describedby={undefined}
          className="w-[calc(100%_-_2rem)] max-w-xl max-h-[calc(100vh_-_2rem)]"
          scrollAreaClassName="overflow-x-hidden overscroll-contain px-6 py-5"
          onCloseAutoFocus={e=>{
            e.preventDefault()
            if(open&&settingsTrigger.current?.isConnected)settingsTrigger.current.focus({preventScroll:true})
          }}>
          <ProviderPanel id={id} data={data} notify={notify} apply={load} back={()=>setSettingsOpen(false)}
            saving={savingModel} setSaving={setSavingModel}/>
        </DialogContent>
      </Dialog>}
      <div className="assistant-workspace">
        {error&&<div className="assistant-error" role="alert">{error}{data?
          <button aria-label="关闭错误" onClick={()=>setError('')}><X size={15}/></button>:
          <Button size="sm" variant="outline" onClick={()=>setAttempt(n=>n+1)}>重试</Button>}</div>}
        {!data&&!error&&<div className="grid flex-1 place-items-center"><Loader/></div>}
        {data&&page==='select'&&<div className="assistant-split">
          <section className="assistant-panel flex min-h-0 flex-col">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3>{reply?'回复对象':'会话范围'}</h3>
              <span className="text-xs text-muted-foreground">{reply?'选择一个私聊':'已选 '+selected.length+' / 48'}</span>
            </div>
            {library&&!!data.sets.length&&<div className="assistant-presets mb-3 flex items-center gap-2">
              <PillDropdown frosted disabled={!!busy} ariaLabel="常用范围" align="start" value={setId} menuClassName="max-w-[min(320px,78vw)] [&_span]:break-all"
                options={[{value:'',label:'临时选择'},...data.sets.map(s=>({value:s.id,label:s.name}))]} onChange={chooseSet}/>
              {setId&&<Button disabled={!!busy} variant="ghost" size="icon" aria-label="新建知识库" onClick={()=>chooseSet('')}><Plus/></Button>}
            </div>}
            <div className="relative"><Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground"/>
              <input placeholder="搜索会话" aria-label="搜索会话" value={search} onChange={e=>{setSearch(e.target.value);setLimit(80)}} className="plus-input !pl-9"/>
            </div>
            <div className="mt-2 min-h-0 flex-1 overflow-y-auto overscroll-contain pr-1">
              {visible.slice(0,limit).map(row=><div key={row.username} className="assistant-session">
                <SelectionCheckbox label={row.display} showLabel checked={selected.includes(row.username)}
                  disabled={!!busy||(!selected.includes(row.username)&&selected.length>=48)}
                  onCheckedChange={v=>setSelected(v?(reply?[row.username]:[...selected,row.username]):selected.filter(k=>k!==row.username))}/>
              </div>)}
              {visible.length>limit&&<Button variant="ghost" className="w-full" onClick={()=>setLimit(n=>n+100)}>显示更多</Button>}
              {!visible.length&&<p className="py-5 text-center text-[13px] text-muted-foreground">{scope?'暂无匹配会话':'请先连接微信或打开备份。'}</p>}
            </div>
            {(!!sessions.length||!!setId)&&!reply&&<div className="assistant-selection-actions">
              {!!visible.length&&visible.length<=48&&<button disabled={!!busy||new Set([...selected,...visible.map(row=>row.username)]).size>48} onClick={()=>setSelected([...new Set([...selected,...visible.map(row=>row.username)])])}>{search?'全选匹配':'全选'}</button>}
              {!!selected.length&&<button disabled={!!busy} onClick={()=>setSelected([])}>清空选择</button>}
              {library&&<button className="ml-auto" disabled={!!busy||(!setId&&!selected.length)} aria-expanded={manage} onClick={()=>{setManage(!manage);setRemove(false)}}><BookMarked size={14}/>{setId?'管理范围':'保存范围'}</button>}
            </div>}
          </section>
          <section className="assistant-panel assistant-compose">
            <div className="assistant-scroll min-h-0 flex-1 overflow-y-auto" inert={busy==='read'||busy==='set'}>
              {library&&manage&&<div className="assistant-save-scope">
                <label htmlFor="knowledge-name" className="text-[13px] font-medium">保存会话和日期，下次可直接选用</label>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <input id="knowledge-name" autoFocus className="plus-input min-w-32 flex-1" maxLength={36} placeholder="例如 项目讨论" value={name} onChange={e=>setName(e.target.value)}/>
                  <Button variant="outline" disabled={!!busy||!name.trim()||!selected.length} onClick={()=>saveSet()}><BookMarked/>保存</Button>
                  {setId&&<Button variant="ghost" aria-label="删除知识库范围" className="text-red-500" disabled={!!busy} onClick={()=>saveSet(true)}><Trash2/>{remove?'确认移除':''}</Button>}
                </div>
              </div>}
              <h3>{reply?'想用什么语气回复？':library?'想从聊天里找什么？':'想怎样整理聊天？'}</h3>
              <div className="mt-3">
                <SegmentedControl label={reply?'回复语气':'分析方式'} className="max-w-full" value={task} onChange={setTask} options={data.tasks.map((label,i)=>({value:String(i),label}))}/>
              </div>
              <label className="assistant-field assistant-input-field">
                <span>{reply?'想表达的意思 · 可选':needsQuestion?'你的问题':'补充要求 · 可选'}</span>
                <textarea className="plus-input" rows={3} value={query} maxLength={600} onChange={e=>setQuery(e.target.value)}
                  placeholder={reply?'例如「周末有空，想约在下午见面，别太正式」':library?'输入关键词或问题，例如「上次商量的出行时间和地点」':'例如「按日期整理后续需要我跟进的事」'}/>
              </label>
              {library&&!query&&<div className="assistant-examples">
                {['聚餐时间和地点','项目截止日期','报销需要哪些材料？'].map(text=><button key={text} onClick={()=>setQuery(text)}>{text}</button>)}
              </div>}
              <div className="assistant-range">
                <div><label>日期范围</label><DateRangePicker startTime={start} endTime={end} emptyLabel="全部时间" onChange={(a,b)=>{setStart(a);setEnd(b)}}/></div>
                <div><label>{library?'相关原文':'提取范围'}</label>
                  <div className="flex flex-wrap items-center gap-2">
                    <PillDropdown frosted align="start" ariaLabel="资料条数" value={count}
                      options={library?[6,12,20,30,60,100].map(n=>({value:String(n),label:'最相关 '+n+' 条'})):
                        [...DEFAULT_ROWS.map(n=>({value:String(n),label:'最近 '+n+' 条'})),{value:'custom',label:'自定义'}]}
                      onChange={setCount}/>
                    {count==='custom'&&<input aria-label="自定义条数" className="plus-input !w-28" type="number" min="1" max="5000" step="1" value={custom} onChange={e=>setCustom(e.target.value)} placeholder="1–5000"/>}
                  </div>
                </div>
                {reply&&data.sets.length>0&&<div className="assistant-presets">
                  <label>关联知识库</label>
                  <PillDropdown frosted align="start" ariaLabel="关联知识库" value={setId} onChange={setSetId}
                    menuClassName="max-w-[min(320px,78vw)] [&_span]:break-all" options={[{label:'不关联',value:''},...data.sets.map(s=>({label:s.name,value:s.id}))]}/>
                </div>}
              </div>
              {library?<div className="assistant-method">
                <span>{bge?'语义检索':'关键词检索'}</span>
                {data.bge&&<Switch aria-label="使用语义检索" checked={bge} onCheckedChange={setBge}/>}
                <span className="min-w-0 text-xs text-muted-foreground">{data.bge?(bge?'本机 BGE-M3 模型，首次检索耗时较长。':'切换为语义检索可查找意思相近的原文。'):'本机即可查找。启用 BGE-M3 后还可按语义检索。'}</span>
              </div>:<p className="assistant-hint">{!validCount?'自定义条数请输入 1 至 5000 的整数。':reply?'根据所选时段的对话，参考你的用词和表情起草回复。':'按日期从新到旧选取文字，多个会话合计最多 '+rowsLimit.toLocaleString()+' 条。'}</p>}
              {reply&&(!data.sets.length||setId)&&<p className="assistant-hint">{setId?'从已保存的范围查找最多 5 条相关摘录，在预览中勾选后才会发给模型。':data.canLink?'在 AI 知识库保存常用范围后，可在这里关联。':'启用 AI 知识库并保存常用范围后，可在这里关联。'}</p>}
              <div className="assistant-privacy">
                <button className="assistant-privacy-title" aria-expanded={privacy} onClick={()=>setPrivacy(!privacy)}>
                  <ShieldCheck size={16}/><strong>隐私保护</strong><span>{aliases&&redact?'已开启编号替换与常见信息遮盖':aliases?'仅替换会话和发言人':redact?'仅遮盖常见敏感信息':'未开启'}</span><ChevronDown size={15}/>
                </button>
                {privacy&&<div className="grid gap-2 pt-3">
                  <SelectionCheckbox showLabel label="用编号替代会话名和发言人" checked={aliases} onCheckedChange={setAliases}/>
                  <SelectionCheckbox showLabel label="遮盖常见号码、邮箱、链接和密钥" checked={redact} onCheckedChange={setRedact}/>
                  <p className="text-xs leading-5 text-muted-foreground">仅处理问题和资料，可能遗漏。发送前请核对原文。</p>
                </div>}
              </div>
            </div>
            <footer className="assistant-actionbar">
              <p className="flex min-w-0 flex-1 items-center gap-1.5">
                <LockKeyhole size={14} className="shrink-0"/>
                {busy==='read'?'本机已扫描 '+scanned.toLocaleString()+' 条消息':!scope?'请先连接微信或打开备份。':!selected.length?'先在左侧选择会话。':!validCount?'请修改提取条数。':needsQuestion&&!query.trim()?(library?'输入问题或关键词即可查找。':'请输入你的问题。'):reply?'只起草，不会自动发送到微信。':'先在本机预览，确认后才发送。'}
              </p>
              {busy==='read'&&<Button variant="outline" onClick={clear}>取消</Button>}
              <Button disabled={!!busy||!scope||!selected.length||!validCount||(needsQuestion&&!query.trim())} onClick={read}>
                {busy==='read'?<Loader/>:library?<Search/>:<ScanText/>}{busy==='read'?'准备中…':library?'查找原文':'预览资料'}<ArrowRight/>
              </Button>
            </footer>
          </section>
        </div>}
        {data&&preview&&(page==='preview'||page==='result')&&<>
          <div className="assistant-result-toolbar">
            <Button variant="outline" disabled={!!busy} onClick={back}><ArrowLeft/>{library?'修改问题':'重新选择'}</Button>
            {page==='preview'&&<SelectionCheckbox label={(reply?'当前对话 ':'已选 ')+selectedChat+' / '+chatRows.length+' 条'} showLabel disabled={!!busy}
              checked={!selectedChat?false:selectedChat===chatRows.length?true:'mixed'} onCheckedChange={selectChat}/>}
            <span className="text-xs text-muted-foreground">{reply?(page==='result'?'已选 '+included.length+' 条资料':preview.shortened?preview.shortened+' 条为长文摘录':''):library?'扫描 '+preview.scanned.toLocaleString()+' 条，按相关度显示 '+total+' 条摘录':
              (preview.limited?'仅取最近 ':'共 ')+total.toLocaleString()+' 条文字'+(preview.shortened?'，其中 '+preview.shortened+' 条为长文摘录':'')}</span>
            {preview.partial&&<span className="text-xs text-amber-700 dark:text-amber-300">当前为部分快照，资料可能不完整</span>}
          </div>
          <div className={'assistant-results '+(page==='result'||reply?'has-answer':'')}>
            {reply&&<ReplyDraft rows={preview.rows} included={checked} linked={!!setId} reading={page==='result'} busy={!!busy}
              tones={data.tasks} tone={task} setTone={setTask} draft={answer} edit={setAnswer} previous={previous}
              swap={()=>{if(previous!==undefined){setAnswer(previous);setPrevious(answer)}}}
              jump={n=>setJump({n})} notify={notify}/>}
            {!reply&&page==='result'&&<div className="assistant-panel min-h-0 overflow-y-auto">
              <div className="flex flex-wrap items-center justify-between gap-2"><h3>{preview.task} · {resultProvider?.name}</h3>
                <Button variant="outline" size="sm" onClick={async()=>{
                  try{await navigator.clipboard.writeText(answerText(answer));notify('已复制回答')}catch{notify('请直接选中文字复制')}
                }}><Clipboard/>复制回答</Button></div>
              <AssistantAnswer answer={answer} included={included} onCite={n=>setJump({n})}/>
            </div>}
            <SourceList key={page} preview={preview} included={checked} busy={!!busy} jump={jump} reading={page==='result'}
              choose={i=>{setJump(undefined);setIncluded(prev=>prev.includes(i)?prev.filter(n=>n!==i):[...prev,i])}}/>
          </div>
          {page==='preview'||reply?<footer className="assistant-footer">
            <p className="min-w-0 flex-1 text-xs leading-5 text-muted-foreground">
              {busy==='send'?<>正在{completed>=batches&&batches>1?'汇总':'整理'} · 已完成 {completed} / {calls} 次调用。停止后不会继续发送，已发送的资料无法撤回。</>:ready?<><strong>{active.name} · {active.host}</strong> · {preview.model}<br/>
                {reply?(!hasConversation?'请勾选当前对话中的消息。':'仅向模型发送要求和已选 '+included.length+' 条资料，共 '+calls+' 次调用。'):
                  batches>1?'分 '+batches+' 段整理并汇总，共调用 '+calls+' 次。':'仅发送问题和勾选的资料。'}{!local&&'可能产生 API 费用，请确认有权分享。'}</>:reply?'配置模型后可生成草稿，不会自动发送到微信。':'可离线阅读原文，配置模型后可生成回答。'}
            </p>
            {busy==='send'?<Button variant="outline" onClick={stop}><Loader/>停止等待</Button>:
              ready?<Button disabled={!!busy||!included.length||!hasConversation||!latest.current.token} onClick={send}>
                {reply?<><FileText/>{page==='result'?'重新生成':'确认生成草稿'}</>:<><Send/>{local?'交给本机模型':'确认发送 '+included.length+' 条'}</>}
              </Button>:
              <Button aria-haspopup="dialog" onClick={settings}><KeyRound/>配置模型</Button>}
          </footer>:<footer className="assistant-footer"><CheckCheck className="size-4 shrink-0 text-primary"/>点击引用编号可定位原文，请核对重要信息。
            {library&&<Button size="sm" variant="outline" className="ml-auto" onClick={()=>{setQuery('');back()}}>再问一个问题</Button>}
          </footer>}
        </>}
      </div>
  </>
}
