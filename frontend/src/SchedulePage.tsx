import {useEffect,useMemo,useRef,useState} from 'react'
import {CalendarClock,ChevronDown,Clock3,FolderHeart,FolderOpen,Pencil,Play,Plus,Search,Trash2,Users,X} from 'lucide-react'
import {Button} from '@/components/ui/button'
import {Input} from '@/components/ui/input'
import {Avatar,AvatarImage,AvatarFallback} from '@/components/ui/avatar'
import {Switch} from '@/components/ui/switch'
import {AnimatedCollapse} from '@/components/ui/animated-collapse'
import {Dialog,DialogContent,DialogTitle,DialogDescription,useDialogTriggerShape} from '@/components/ui/dialog'
import {SegmentedControl} from '@/components/ui/segmented-control'
import {DateRangePicker} from '@/components/ui/date-range-picker'
import {PillDropdown} from '@/components/ui/pill-dropdown'
import {SelectionCheckbox} from '@/components/ui/batch-selection-checkbox'
import {SessionTypeFilter,type SessionListProps} from '@/components/ui/session-list'
import {useSessionFilter} from '@/hooks/use-session-filter'
import {toast} from '@/components/ui/toast'
import {ConversationTools} from './ConversationTools'
import {call} from './native'

type Plan={id?:string;name:string;minutes:number;at:string;refresh:number;format:string;start:string;end:string;
  sessions:string[];incremental:boolean;enabled:boolean;next?:number;running?:boolean;linked?:boolean;
  last?:number;message?:string;error?:boolean;refreshed?:number;refreshError?:string;queued?:boolean;
  blocked?:string;protection?:string;rebuild?:boolean}
type Model={live:boolean;canIncrement:boolean;incrementReason?:string;plans:Plan[];sourceKey?:string}
type Source=Pick<SessionListProps,'groups'|'friends'|'recentActivityMap'|'taskStatsMap'>&{
  state:any;sessions:{username:string;display:string}[]
}
const formats=['html','json','jsonl','txt','md','csv','xlsx','sqlite'].map(value=>({value,label:value==='sqlite'?'SQLite':value.toUpperCase()}))
const supportsIncrement=(format:string)=>['html','json','jsonl'].includes(format)
const muted='text-xs text-muted-foreground leading-relaxed'
const warning='mt-2 text-xs leading-relaxed text-amber-700 dark:text-amber-400'
const row='flex flex-wrap items-center justify-between gap-2 text-[13px] font-medium'
const gap=(n:number)=>n<60?n+' 分钟':n/60+' 小时'
const when=(t?:number)=>t?new Date(t*1000).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}):'等待执行'
const cadence=(p:Plan)=>p.minutes?'每 '+gap(p.minutes):'每天 '+p.at
const periods=[15,30,60,120,360,720,1440].map(n=>({value:String(n),label:'每 '+gap(n)}))
const refreshOptions=[{value:'-1',label:'每次导出前'},{value:'0',label:'使用现有快照'},...periods]
const units=(count:number,unit:string)=>Array.from({length:count},(_,i)=>{
  const value=String(i).padStart(2,'0')
  return {value,label:value+' '+unit}
})
const hours=units(24,'时'),minutes=units(60,'分')

function SessionPicker({source,selected,change}:{source:Source;selected:Set<string>;change:(ids:string[])=>void}){
  const {state,sessions,groups,friends,recentActivityMap,taskStatsMap}=source
  const filter=useSessionFilter(groups,friends,{sortPreference:state.session_sort,recentActivityMap,taskStatsMap})
  const {search,setSearch,filteredItems,type}=filter
  const [open,setOpen]=useState(false),[shape,capture]=useDialogTriggerShape()
  const [limit,setLimit]=useState(40)
  const list=useRef<HTMLDivElement>(null)
  useEffect(()=>{setLimit(40);list.current?.scrollTo(0,0)},[search,type])
  const count=filteredItems.reduce((n,item)=>n+Number(selected.has(item.id)),0)
  function toggle(ids:string[],add:boolean){
    const next=new Set(selected)
    for(const id of ids)add?next.add(id):next.delete(id)
    change([...next])
  }
  return <section className="settings-card flex min-h-0 flex-col">
    <header className={row+' mb-4'}>
      <h3 className="flex items-center gap-2 text-sm"><Users size={17} className="text-muted-foreground"/>选择会话</h3>
      <Button variant="outline" size="sm" className="rounded-full gap-1.5" onClick={e=>{capture(e);setOpen(true)}}><FolderHeart/>会话分组</Button>
    </header>
    <div className="flex items-center gap-2">
      <div className="relative min-w-0 flex-1">
        <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground"/>
        <Input type="search" aria-label="搜索会话" className="h-8 rounded-full pl-9 md:text-[13px]" value={search} placeholder="搜索会话" onChange={e=>setSearch(e.target.value)}/>
      </div>
      <SessionTypeFilter filter={filter}/>
    </div>
    <div className="my-2 flex items-center justify-between gap-2 px-2.5 text-xs text-muted-foreground">
      <SelectionCheckbox label={type==='all'&&!search?'全选':'全选结果'} showLabel disabled={!filteredItems.length}
        checked={!count?false:count===filteredItems.length?true:'mixed'}
        onCheckedChange={v=>toggle(filteredItems.map(i=>i.id),v)}/>
      <span className="ml-auto tabular-nums">已选 {selected.size}</span>
      {!!selected.size&&<button className="text-primary hover:underline" onClick={()=>change([])}>清空</button>}
    </div>
    <div className="relative min-h-[clamp(256px,36vh,340px)] flex-1">
      <div ref={list} className="absolute inset-0 space-y-0.5 overflow-y-auto overscroll-contain text-[13px]">
        {!filteredItems.length&&<p className={muted+' py-10 text-center'}>没有符合条件的会话</p>}
        {filteredItems.slice(0,limit).map(s=><SelectionCheckbox key={s.id} label={s.name} checked={selected.has(s.id)} onCheckedChange={v=>toggle([s.id],v)}>
          <Avatar className="size-8 shrink-0 rounded-full">
            <AvatarImage src={s.avatarUrl} alt=""/>
            <AvatarFallback className="rounded-full text-xs">{s.name.charAt(0)}</AvatarFallback>
          </Avatar>
          <span className="truncate" title={s.name}>{s.name}</span>
          {s.type==='group'&&<Users className="ml-auto shrink-0 text-muted-foreground" size={14}/>}
        </SelectionCheckbox>)}
        {filteredItems.length>limit&&<button className="w-full p-3 text-xs text-primary" onClick={()=>setLimit(n=>n+80)}>显示更多</button>}
      </div>
    </div>
    <ConversationTools scope={state.session_scope} open={open} shape={shape} selected={[...selected]} sessions={sessions}
      close={()=>setOpen(false)} select={ids=>{toggle(ids,true);filter.resetFilters();setOpen(false)}}/>
  </section>
}

function PlanFields({model,p,change,state,relink}:{model:Model;p:Plan;change:(v:Partial<Plan>)=>void;state:Source['state'];relink:boolean}){
  const [expanded,setExpanded]=useState(!!(p.start||p.end||p.blocked||model.live&&p.refresh!==-1))
  const interval=useRef(p.minutes||60), preferIncrement=useRef(p.incremental)
  const preferredRefresh=useRef(p.refresh)
  const [hour,minute]=p.at.split(':')
  const inc=model.canIncrement&&supportsIncrement(p.format)
  const range=p.start||(!p.incremental&&p.end)
  const packed=state.archive_options
  const compression=packed?.encrypt?'加密 ZIP':packed?.zip?'ZIP':'不压缩'
  const reason=!supportsIncrement(p.format)?'此格式只能另存。自动增量支持 HTML、JSON 和 JSONL。':
    !model.canIncrement?model.incrementReason||'当前设置无法使用自动增量。':''
  const refreshLabel=!model.live?'':p.refresh===-1?'导出前刷新':p.refresh?'每 '+gap(p.refresh)+' 刷新':'现有快照'
  const times=refreshOptions.filter(o=>+o.value<(p.minutes||1440)||+o.value===p.refresh)
  function setPeriod(minutes:number){
    if(minutes===p.minutes)return
    if(minutes)interval.current=minutes
    // Never offer a slower refresh than the export cadence. Restore the choice when it fits again.
    const refresh=preferredRefresh.current>=(minutes||1440)?-1:preferredRefresh.current
    change({minutes,refresh})
  }
  return <section className="settings-card flex flex-1 flex-col text-[13px]">
    <header className={row+' mb-4 h-8'}><h3 className="flex items-center gap-2 text-sm"><CalendarClock size={17} className="text-muted-foreground"/>计划设置</h3></header>
    <label className={row}>计划名称<Input className="max-w-[68%] rounded-full md:text-[13px]" maxLength={48} placeholder="给计划起个名字" value={p.name} onChange={e=>change({name:e.target.value})}/></label>
    <div className="mt-5 flex flex-1 flex-col justify-evenly gap-5">
      <div className={row+' plan-timing'}>
        <SegmentedControl label="执行频率" options={[{value:'day',label:'每天'},{value:'repeat',label:'固定间隔'}]}
          value={p.minutes?'repeat':'day'} onChange={mode=>setPeriod(mode==='day'?0:interval.current)}/>
        {p.minutes?<PillDropdown frosted ariaLabel="导出间隔" value={String(p.minutes)} options={periods} onChange={v=>setPeriod(+v)}/>:
          <div className="flex items-center gap-1.5 tabular-nums">
            <PillDropdown frosted ariaLabel="执行小时" value={hour} options={hours} menuClassName="min-w-24 max-h-60" onChange={v=>change({at:v+':'+minute})}/>
            <PillDropdown frosted ariaLabel="执行分钟" value={minute} options={minutes} menuClassName="min-w-24 max-h-60" onChange={v=>change({at:hour+':'+v})}/>
          </div>}
      </div>
      {p.refresh!==preferredRefresh.current&&<p className={muted+' -mt-3'}>导出间隔已缩短，快照改为每次导出前刷新。</p>}
      <div className={row}>导出格式
        <PillDropdown frosted ariaLabel="导出格式" value={p.format} options={formats}
          onChange={format=>change({format,incremental:preferIncrement.current&&supportsIncrement(format)&&model.canIncrement})}/>
      </div>
      <div>
        <div className={row}>归档方式
          {inc?<SegmentedControl label="归档方式" options={[{value:'add',label:'自动增量'},{value:'copy',label:'每次另存'}]}
            value={p.incremental?'add':'copy'} onChange={v=>{preferIncrement.current=v==='add';change({incremental:v==='add'})}}/>:
            p.incremental?<Button variant="outline" size="sm" className="rounded-full" onClick={()=>{preferIncrement.current=false;change({incremental:false})}}>改为每次另存</Button>:
            <span className="text-muted-foreground">每次另存</span>}
        </div>
        <p className={muted+' mt-2'}>{reason||(p.incremental?'首次建档，之后在原归档里补充新消息和缺失附件。':'每次生成一份独立归档，历史文件保留。')}</p>
        {p.incremental&&p.end&&<p className={warning}>增量会持续到最新。切回每次另存可保留原结束时间。</p>}
        {(relink||p.rebuild)&&<p className={warning}>下次会重新建档，原文件保留。</p>}
      </div>
    </div>
    <div className="mt-5 border-t border-border/60 pt-3">
      <button className={row+' w-full py-1.5'} aria-expanded={expanded} onClick={()=>setExpanded(v=>!v)}>
        更多设置<span className="flex items-center gap-1 text-xs text-muted-foreground">
          {!expanded&&[refreshLabel,range?'自定义时间':'全部时间'].filter(Boolean).join(' · ')}
          <ChevronDown size={15} className={'motion-safe:transition-transform '+(expanded?'rotate-180':'')}/>
        </span>
      </button>
      <AnimatedCollapse open={expanded}>
        <div className="space-y-4 py-3">
          {model.live&&<div>
            <div className={row}>快照刷新<PillDropdown frosted ariaLabel="快照刷新" value={String(p.refresh)} options={times} onChange={v=>{preferredRefresh.current=+v;change({refresh:+v})}}/></div>
            {p.refresh>=(p.minutes||1440)&&<p className={warning}>刷新间隔不短于导出间隔，建议改为每次导出前刷新。</p>}
            {p.refresh!==-1&&<p className={muted+' mt-1'}>{p.refresh?'按此间隔单独刷新，定时导出使用最近一次快照。':'只读取现有快照，不会自动获取新消息。'}</p>}
          </div>}
          <div className={row}>
            <span>{p.incremental?'消息起点':'消息时间范围'}</span>
            <DateRangePicker className="max-w-full" startTime={p.start} endTime={p.end} startOnly={p.incremental} emptyLabel="全部时间"
              triggerLabel={!p.incremental&&p.start&&!p.end?p.start.replace('T',' ')+' 至最新':undefined}
              onChange={(start,end)=>change(p.incremental?{start}:{start,end})}/>
          </div>
          {!p.incremental&&p.end&&<p className={muted}>已固定结束时间，之后的消息不会导出。</p>}
          {p.linked&&!relink&&<SelectionCheckbox label="下次重新建档" showLabel checked={!!p.rebuild} onCheckedChange={rebuild=>change({rebuild})}/>}
          <div className={muted+' flex items-start gap-2 break-all'}><FolderOpen size={15} className="mt-0.5 shrink-0"/>
            <span>跟随会话导出设置 · {compression}<br/>{state.export_dir}</span>
          </div>
          {p.blocked&&p.protection&&!packed?.[p.protection]&&<p className={warning}>保存后将改用当前的压缩设置。</p>}
        </div>
      </AnimatedCollapse>
    </div>
  </section>
}

export function SchedulePage({onTasks,...source}:Source&{onTasks:()=>void}){
  const {state,sessions}=source
  const [model,setModel]=useState<Model>()
  const [draft,setDraft]=useState<Plan>(),[removing,setRemoving]=useState<Plan>()
  const [pending,setPending]=useState(false),[error,setError]=useState('')
  const scope=state.session_scope
  const names=useMemo(()=>new Map(sessions.map(s=>[s.username,s.display])),[sessions])
  const selected=useMemo(()=>new Set(draft?.sessions),[draft?.sessions])
  const missing=draft?.sessions.filter(id=>!names.has(id))||[]
  const invalidRange=!!(draft&&!draft.incremental&&draft.end&&draft.start>(draft.end.length===10?draft.end+'T23:59':draft.end))
  const needsPassword=state.archive_options?.encrypt&&!state.archive_options?.has_password
  function change(values:Partial<Plan>){setDraft(p=>p&&{...p,...values})}
  async function send(action:string,data:Partial<Plan>){
    if(pending)return
    setPending(true)
    try{
      const result=await call('schedule_'+action,{...data,scope,sourceKey:model?.sourceKey||state.schedule_source})
      setModel(result);setRemoving(undefined);setDraft(undefined);setError('')
      if(action==='save')toast.success(data.enabled?'已保存导出计划':'已保存，计划仍处于暂停状态')
    }catch(e){toast.error(String(e))}
    finally{setPending(false)}
  }
  useEffect(()=>{
    if(!scope||pending||draft||removing)return
    let timer=0,active=true
    const loop=async()=>{
      try{
        const result:Model=await call('schedule_list',{scope,sourceKey:state.schedule_source})
        if(active){setModel(result);setError('')}
      }catch(e){if(active)setError(String(e))}
      if(active)timer=window.setTimeout(loop,3000)
    }
    void loop()
    return ()=>{active=false;window.clearTimeout(timer)}
  },[scope,pending,draft,removing,state.schedule_source,state.library?.data_revision,state.archive_options?.zip])
  const original=draft?.id?model?.plans.find(p=>p.id===draft.id):undefined
  const relink=original?.linked&&draft&&(original.format!==draft.format||original.start!==draft.start||
    !draft.incremental||original.sessions.length!==selected.size||original.sessions.some(id=>!selected.has(id)))
  const create=model&&<Button disabled={pending} className="rounded-full gap-1.5" onClick={()=>setDraft({
    name:'日常归档',minutes:0,at:'22:00',refresh:model.live?-1:0,format:'html',start:'',end:'',
    sessions:[],incremental:model.canIncrement,enabled:true})}><Plus size={16}/>新建计划</Button>
  return <div className="page-shell settings-page" data-schedule-page>
    <header className="page-heading sticky top-0 z-10 bg-card">
      <h2>{draft?draft.id?'编辑计划':'新建计划':'定时导出'}</h2>
      <div className="flex gap-2">
        {draft?<><Button variant="ghost" className="rounded-full" disabled={pending} onClick={()=>setDraft(undefined)}>取消</Button>
          <Button className="rounded-full" disabled={pending||!!missing.length||!selected.size||!draft.name.trim()||invalidRange||needsPassword||draft.incremental&&!model?.canIncrement}
            onClick={()=>send('save',{...draft,end:draft.incremental?'':draft.end})}>保存计划</Button></>:
          <><Button variant="outline" className="rounded-full" onClick={onTasks}>查看任务</Button>
            {!!model?.plans.length&&create}</>}
      </div>
    </header>
    {!scope||error?<p className={muted}>{error||'请先打开数据来源，再创建导出计划。'}</p>:model&&<>
      {draft?<div className="grid gap-4 min-[980px]:grid-cols-2">
        <div className="flex min-w-0 flex-col">
          <PlanFields model={model} p={draft} change={change} state={state} relink={!!relink}/>
          {invalidRange&&<p className={warning}>开始晚于结束，请重新选择消息时间范围。</p>}
          {needsPassword&&<p className={warning}>请先在会话导出中设置压缩包密码。</p>}
          {missing.length>0&&<button className="mt-3 text-xs text-red-500" onClick={()=>change({sessions:draft.sessions.filter(id=>names.has(id))})}>移除 {missing.length} 个已隐藏或不可用的会话 <X className="inline" size={13}/></button>}
        </div>
        <SessionPicker source={source} selected={selected} change={sessions=>change({sessions})}/>
      </div>:<div className="space-y-4">
        {!model.plans.length?<div className="flex min-h-[54vh] flex-col items-center justify-center text-center">
          <span className="mb-5 grid size-16 place-items-center rounded-[22px] bg-primary/10 text-primary"><CalendarClock size={32} strokeWidth={1.7}/></span>
          <h3 className="text-base font-semibold">还没有导出计划</h3>
          <p className="mb-5 mt-2 text-[13px] text-muted-foreground">选好会话和时间，Moect 就会按计划归档。</p>
          {create}
        </div>:<p className={muted}>{state.library?.name} · 已启用 {model.plans.filter(p=>p.enabled).length} 个计划</p>}
        {model.plans.map(p=><section key={p.id} className="settings-card space-y-3">
          <div className="flex items-center gap-3">
            <span className="grid size-10 shrink-0 place-items-center rounded-2xl bg-primary/10 text-primary"><Clock3 size={20}/></span>
            <div className="min-w-0 flex-1">
              <h3 className="truncate font-semibold">{p.name}</h3>
              <p className={muted+' mt-1 truncate'}>{p.sessions.map(id=>names.get(id)||'不可用会话').join('、')}</p>
            </div>
            <span className="text-xs text-primary">{p.running?'执行中':!p.enabled?'已暂停':p.blocked?'需调整':p.queued?'已排队':'已启用'}</span>
            <Switch aria-label={'启用计划 '+p.name} checked={p.enabled} disabled={pending||p.running} onCheckedChange={()=>send('toggle',{id:p.id})}/>
          </div>
          <div className="text-[13px] leading-relaxed">{cadence(p)} · {p.format==='sqlite'?'SQLite':p.format.toUpperCase()} · {p.incremental?'自动增量':'每次另存'} · {p.refresh===-1?'导出前刷新':p.refresh?'每 '+gap(p.refresh)+' 刷新':'使用现有快照'}</div>
          {(p.start||p.end)&&<p className={muted}>{p.start?.replace('T',' ')||'最早'} 至 {p.end?.replace('T',' ')||'最新'}</p>}
          {!!p.refreshed&&<p className={muted}>快照更新于 {when(p.refreshed)}</p>}
          {p.message&&p.message!==p.blocked&&<p className={muted+(p.error?' text-red-500':'')}>上次导出 · {when(p.last)} · {p.message}</p>}
          {p.refreshError&&p.refreshError!==p.message&&p.refreshError!==p.blocked&&<p className={warning}>刷新失败 · {p.refreshError}</p>}
          {p.blocked&&<p className={warning}>{p.blocked}</p>}
          <div className="flex items-center flex-wrap gap-2">
            <span className={muted+' mr-auto'}>{p.enabled&&!p.running&&!p.queued&&!p.blocked&&'下次导出 · '+when(p.next)}</span>
            <Button size="sm" className="rounded-full gap-1.5" variant="outline" disabled={!p.enabled||p.running||p.queued||!!p.blocked||pending} onClick={()=>send('run',{id:p.id})}><Play size={14}/>立即执行</Button>
            <Button size="sm" className="rounded-full gap-1.5" variant="ghost" disabled={p.running||p.queued||pending} onClick={()=>setDraft({...p,refresh:model.live?p.refresh:0})}><Pencil size={14}/>编辑</Button>
            <Button size="icon" variant="ghost" className="rounded-full" disabled={p.running||pending} aria-label={'删除计划 '+p.name} onClick={()=>setRemoving(p)}><Trash2 size={16}/></Button>
          </div>
        </section>)}
      </div>}
      <p className={muted+' mt-5 text-center'}>{model.live?'自动刷新需要微信保持登录。':'仅导出当前备份中的记录。'}请保持 Moect 在前台或后台运行，切换数据来源会暂停计划。</p>
    </>}
    <Dialog open={!!removing} onOpenChange={v=>{if(!v)setRemoving(undefined)}}>
      <DialogContent frosted className="max-w-sm p-6">
        <DialogTitle>删除定时计划？</DialogTitle>
        <DialogDescription>「{removing?.name}」将停止执行，已导出的文件和任务记录都会保留。</DialogDescription>
        <div className="mt-5 flex justify-end gap-2"><Button variant="ghost" className="rounded-full" onClick={()=>setRemoving(undefined)}>取消</Button>
          <Button className="rounded-full" disabled={pending} onClick={()=>send('delete',{id:removing?.id})}>删除计划</Button></div>
      </DialogContent>
    </Dialog>
  </div>
}
