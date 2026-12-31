import {useEffect,useRef,useState} from 'react'
import {PluginIcon} from './PluginIcon'
import {SegmentedControl} from '@/components/ui/segmented-control'
import {PassBanner,PassDialog,ThemeTargets,LockedButton,type Pass} from './PluginPass'
import {ScanText, MessagesSquare, BookOpen, ArrowUpRight, Sparkles, CheckCircle2, ChevronRight, Download, FileArchive, FolderOpen, Import, Info, Palette, Send, ShieldCheck, Trash2, X} from 'lucide-react'
import {Button} from '@/components/ui/button'
import {AnimatedCollapse} from '@/components/ui/animated-collapse'
import {Dialog, DialogContent, DialogTitle, DialogDescription, useDialogTriggerShape} from '@/components/ui/dialog'
import {Progress} from '@/components/ui/progress'
import {Switch} from '@/components/ui/switch'
import {Loader} from '@/components/ui/loader'
import {toast} from '@/components/ui/toast'
import {call} from './native'
import {formatBytes} from './formatBytes'
import './plugins.css'

// Keep the UI with its running build. A later rebuild replaces hashed files on disk.
import AssistantWorkspace from './AssistantWorkspace'
import MediaArchiveWorkspace from './MediaArchiveWorkspace'

const aiTypes=new Set(['assistant','knowledge','reply'])
const filters=[{value:'all',label:'全部'},{value:'ready',label:'已安装'},{value:'tools',label:'功能'},{value:'theme',label:'主题'}] as const
const phases = {downloading:'正在下载', verifying:'正在校验', installing:'正在安装', removing:'正在卸载', cancelling:'正在取消'}
type Transfer = {received:number; total:number; rate:number; stalled?:boolean; retry:boolean}
export type Plugin = {
  id:string; name:string; description:string; version:string; size:number; installedSize:number
  installed:boolean; enabled:boolean; supported?:boolean; incompatibility?:string; unlisted?:boolean
  paid?:boolean;preview?:boolean;locked?:boolean;type?:string; local?:boolean; author?:string; source?:string; manualUrl?:string; light?:string; dark?:string
  checking?:boolean; updateVersion?:string; updateIssue?:string; checkError?:string; checkedAt?:number
  phase?:keyof typeof phases | 'idle' | 'error'; progress?:number; error?:string
  permissions?:string[]; listingOnly?:boolean; needsUpgrade?:boolean; updateNeedsUpgrade?:boolean
  transfer?:Transfer; resumeBytes?:number
}
const inProgress = (p:Plugin):p is Plugin & {phase:keyof typeof phases} => !!p.phase && p.phase in phases
export const pluginUpdate = (p:Plugin) => p.installed && !p.local && !p.unlisted && !p.locked && p.updateVersion

export function voiceEnabled(plugins:Plugin[]) {
  return plugins.some(p=>(p.id==='sensevoice'||p.type==='voice') && p.enabled && p.supported!==false && !inProgress(p))
}

export function notifyPluginChanges(previous:Plugin[]=[], current:Plugin[]=[], failure?:{id:string;name:string;error:string}) {
  if (failure) toast.error(failure.name+'插件操作未完成',{id:'plugin-'+failure.id,description:failure.error})
  for (const old of previous) {
    if (old.installed&&!current.some(p=>p.id===old.id))
      toast.success(old.name+'插件已卸载',{id:'plugin-'+old.id,duration:2400})
  }
  for (const plugin of current) {
    const before=previous.find(p=>p.id===plugin.id)
    const id='plugin-'+plugin.id
    if (!before) {
      if (plugin.installed) toast.success(plugin.name+'插件已安装',{id,duration:2400})
      continue
    }
    if (before.installed!==plugin.installed)
      toast.success(plugin.name+(plugin.installed?'插件已安装':'插件已卸载'),{id,duration:2400})
    else if (plugin.installed&&before.version!==plugin.version)
      toast.success(plugin.name+'已更新至 v'+plugin.version,{id,duration:2400})
  }
}

const wave = [6,10,7,14,20,11,8,13,24,38,22,12,13,19,28,42,62,47,27,36,22,13,8,10,26,44,34,21,15,19,29,46,70,54,30,20,34,24,12,9,14,21,13,7,10,6]
function downloadEstimate({received,total,rate,retry,stalled}:Transfer) {
  if (received>=total) return '下载完成'
  if (stalled) return '等待网络响应…'
  if (retry) return '正在重试…'
  if (!rate) return received?'正在续传…':'正在连接…'
  const seconds=Math.ceil((total-received)/rate)
  const remaining=seconds<60?seconds+' 秒':seconds<3600?Math.ceil(seconds/60)+' 分钟':(seconds/3600).toFixed(1)+' 小时'
  return formatBytes(rate)+'/s · 约剩 '+remaining
}

function VoiceWave() {
  return <svg className="plugin-wave" viewBox="0 0 276 80" aria-hidden="true">
    {wave.map((height,i)=><rect key={i} x={i*6} y={40-height/2} width="3" height={height} rx="1.5"/>)}
  </svg>
}

const upcoming=[
  {icon:ScanText,name:'图片文字识别',text:'在本机提取截图文字'},
  {icon:MessagesSquare,name:'微信全自动化',text:'登录微信，自动缓存图片、回复消息'},
  {icon:BookOpen,name:'年报模板',text:'为年报自由切换版式'},
]
function PluginPreview(){
  return <section className="settings-card plugin-preview" aria-label="付费插件预告">
    <h3>付费插件预告</h3>
    <ul>{upcoming.map(({icon:Icon,name,text})=><li key={name}>
      <div><span>规划中</span><Icon size={20} strokeWidth={1.65} aria-hidden="true"/></div>
      <h4>{name}</h4>
      <p>{text}</p>
    </li>)}</ul>
    <p>更多功能，敬请期待</p>
  </section>
}

function PassChip({locked,preview,limited}:{locked?:boolean;preview?:boolean;limited:boolean}) {
  return <span className="pass-chip mr-2">{preview?'本地预览':locked?'付费插件':limited?'限免中':'已授权'}</span>
}

// Only the switch being saved is locked. Retain its colour until the host confirms the change.
function PluginSwitch({onCheckedChange,disabled,...props}:Omit<React.ComponentProps<typeof Switch>,'onCheckedChange'> & {
  onCheckedChange:(enabled:boolean)=>Promise<void>
}) {
  const [saving,setSaving]=useState(false)
  return <Switch {...props} disabled={disabled||saving} aria-busy={saving} className={saving?'disabled:opacity-100':undefined}
    onCheckedChange={async enabled=>{
      setSaving(true)
      try {await onCheckedChange(enabled)} finally {setSaving(false)}
    }}/>
}

function BuiltinCard({enabled,pending,onChange,activate,limited,locked,schedule}:{schedule?:boolean;activate?:(event:React.MouseEvent<HTMLElement>)=>void;limited:boolean;locked:boolean;enabled:boolean;pending:boolean;onChange:(checked:boolean)=>Promise<void>}) {
  const group=!!activate
  const title=schedule?'定时导出':group?'群聊年报':'个人与双人年报'
  return <section className="settings-card plugin-card" aria-label={title}>
    <header className="relative flex items-center gap-4">
      <PluginIcon id={schedule?'schedule':group?'groups':'annual'}/>
      <div className="min-w-0">
        <h3 className="text-base font-semibold">{title}</h3>
        <p className="mt-1 flex items-center text-xs text-muted-foreground">{group&&<PassChip locked={locked} limited={limited}/>}内置 · 随软件更新</p>
      </div>
      <svg className="plugin-wave plugin-yearline" viewBox="0 0 246 84" aria-hidden="true">
        <g fill="none" stroke="currentColor" strokeLinecap="round">
          <path d="M23 69H223" strokeDasharray="1 9" strokeWidth="3" opacity=".55"/>
          <path pathLength="1" d="M0 52C36 54 43 27 68 27S102 58 128 58S165 34 191 34S220 52 246 50" strokeWidth="3" opacity=".54"/>
          <path pathLength="1" d="M0 67C31 66 40 46 65 46S96 53 115 39S137 14 158 14S188 57 246 27" strokeWidth="4"/>
        </g>
        <circle cx="68" cy="27" r="5" opacity=".72"/>
        <circle cx="128" cy="58" r="4" opacity=".72"/>
        <circle cx="158" cy="14" r="12" opacity=".2"/>
        <circle cx="158" cy="14" r="6"/>
      </svg>
    </header>
    <p className="mt-5 text-[13px] leading-relaxed text-muted-foreground">{schedule?'按时间或间隔自动导出指定会话，支持刷新快照和增量更新。关闭主窗口后，可在后台继续执行。':group?'选一个群，回看最热闹的一天、群友趣味称号和入群、改名等大事。可保存为离线 HTML。':'回顾一年的聊天日历、活跃时段和常聊好友，也可以和一位好友生成双人年报。所有统计均在本机完成。'}</p>
    <footer className="mt-auto flex min-h-9 items-center pt-5">
      {locked?<div className="ml-auto"><LockedButton open={activate}/></div>:
      <label className="flex items-center gap-2.5 text-[13px] has-[:enabled]:cursor-pointer">
        <PluginSwitch aria-label={'启用'+title} checked={enabled} disabled={pending} onCheckedChange={onChange}/>
        {enabled?'已启用':'已停用'}
      </label>}
    </footer>
  </section>
}

type Props={checkUpdate:React.MouseEventHandler<HTMLButtonElement>;scheduleEnabled:boolean;pass?:Pass;accent?:string;scope?:string;onAppearance?:()=>Promise<void>;plugins:Plugin[]; annualEnabled:boolean; groupEnabled:boolean; onAnnualSaved:(enabled:boolean,group:boolean)=>void; onChanged:()=>Promise<void>; onAction:(action:string,payload:Record<string,string>)=>void}
export function PluginsPage({checkUpdate,plugins,scheduleEnabled,pass,accent='',scope='',onAppearance,annualEnabled,groupEnabled,onAnnualSaved,onChanged,onAction}:Props) {
  const [filter,setFilter]=useState<(typeof filters)[number]['value']>('all')
  const [passOpen,setPassOpen]=useState(false)
  const [swatches,setSwatches]=useState<Record<string,string>>({})
  useEffect(()=>{
    if(pass?.revision==null||pass.revision<0)return
    let live=true
    call('plus_swatches',{}).then(v=>{if(live)setSwatches(v)}).catch(()=>{})
    return ()=>{live=false}
  },[pass?.revision])
  const [passShape,recordPass]=useDialogTriggerShape()
  const [detailShape,recordDetail]=useDialogTriggerShape()
  const [details,setDetails]=useState({id:'',visit:0})
  const [showDetail,setShowDetail]=useState(false)
  const detail=plugins.find(p=>p.id===details.id&&p.enabled)
  const library=plugins.find(p=>p.type==='knowledge'&&p.enabled)
  const activate=(event:React.MouseEvent<HTMLElement>)=>{recordPass(event);setPassOpen(true)}
  function openDetails(event:React.MouseEvent<HTMLElement>,row:Plugin){
    recordDetail(event);setDetails(prev=>({id:row.id,visit:prev.visit+1}));setShowDetail(true)
  }
  useEffect(()=>{if(!detail)setShowDetail(false)},[detail])
  const [pending,setPending]=useState(false)
  const [request,setRequest]=useState<{key:string;at:number}>()
  const [importOpen,setImportOpen]=useState(false)
  const [importShape,recordImport]=useDialogTriggerShape()
  const [removeShape,recordRemove]=useDialogTriggerShape()
  const [removing,setRemoving]=useState<Plugin>()
  const [removeOpen,setRemoveOpen]=useState(false)
  const busy=pending||plugins.some(inProgress)
  const manualCheck=request?.key
  const refreshing=manualCheck==='@all'
  const target=refreshing?pass:plugins.find(p=>p.id===manualCheck)
  // The first state response after a click can still belong to the previous check.
  const checking=!!(request&&target&&(target.checking||(target.checkedAt??0)<=request.at))
  useEffect(()=>{
    if (!manualCheck||pending||checking) return
    const timer=window.setTimeout(()=>setRequest(undefined),3000)
    return ()=>window.clearTimeout(timer)
  },[manualCheck,pending,checking])

  // Keep native writes in click order without dimming unrelated cards.
  const operations=useRef(Promise.resolve())
  async function act(action:string,payload:Record<string,unknown>) {
    if (pending) return
    const toggle=action==='settings'||action==='plugin_toggle'
    if(!toggle){
      setRequest(undefined)
      setPending(true)
    }
    operations.current=operations.current.then(async()=>{
      const result=await call(action,payload)
      if (result?.cancelled) return
      if(action==='plugin_refresh'||action==='plugin_check')
        setRequest({key:action==='plugin_refresh'?'@all':String(payload.id),at:result.checkedAt})
      if (action==='settings') {
        if(Object.keys(payload).some(k=>result?.[k]!==payload[k]))throw new Error('插件设置未保存，请重试。')
        if('schedule_enabled' in payload){await onChanged();return}
        onAnnualSaved(result.annual_enabled,result.group_annual_enabled)
        return
      }
      if(action==='plugin_import')setImportOpen(false)
      if(action==='plugin_uninstall')setRemoveOpen(false)
      await onChanged()
    }).catch(error=>{
      if(!toggle)setRequest(undefined)
      toast.error('插件操作未完成',{description:(error as Error).message})
    }).finally(()=>{
      if(!toggle)setPending(false)
    })
    return operations.current
  }

  const offers=new Set(pass?.freePluginIds)
  const cards=[
    ...plugins.map(plugin=>({id:plugin.id,paid:!!plugin.paid,theme:plugin.type==='theme',installed:plugin.installed,plugin})),
    {id:'builtin:annual',paid:false,theme:false,installed:true,enabled:annualEnabled,setting:'annual_enabled'},
    {id:'builtin:schedule',paid:false,theme:false,installed:true,enabled:scheduleEnabled,setting:'schedule_enabled'},
    {id:'builtin:groups',paid:true,theme:false,installed:true,enabled:groupEnabled,setting:'group_annual_enabled'},
  ]
  // Promotion and ownership are independent. Activating a pass must not reshuffle the grid.
  const rank=(item:typeof cards[number])=>!item.paid?0:offers.has(item.id)?1:2
  cards.sort((a,b)=>rank(a)-rank(b)||Number(a.theme)-Number(b.theme))
  return <div className="page-shell">
    <header className="page-heading">
      <h2>插件</h2>
      <div className="flex flex-wrap items-center gap-2.5">
        <Button variant="outline" onClick={()=>onAction('source',{name:'plugin_submit'})}>
          <Send/>投稿插件
        </Button>
        <Button variant="outline" onClick={event=>{recordImport(event);setImportOpen(true)}} disabled={busy}>
          <Import/>本地导入
        </Button>
      </div>
    </header>

    {pass&&<>
      <PassBanner pass={pass} open={activate} manual={refreshing} pending={pending||refreshing&&checking} refresh={()=>act('plugin_refresh',{})}/>
      <div className="plugin-filter">
        <SegmentedControl<typeof filter> label="插件分类" value={filter} onChange={setFilter} options={filters}/>
        {pass.voice&&<span className="text-xs text-muted-foreground">导出转写 · {pass.voice==='sensevoice'?'SenseVoice':'Zipformer'}</span>}
      </div>
      <PassDialog open={passOpen} shape={passShape} pass={pass} close={()=>setPassOpen(false)} changed={onChanged}/>
      {detail&&detail.type==='theme'&&<ThemeTargets key={detail.id} open={showDetail} item={detail} shape={detailShape} pass={pass} accent={accent} close={()=>setShowDetail(false)} changed={onAppearance||onChanged}/>}
      {detail&&detail.type==='media'&&<MediaArchiveWorkspace key={detail.id+scope+details.visit} item={detail} scope={scope} shape={detailShape} open={showDetail} close={()=>setShowDetail(false)}/>}
      {detail&&aiTypes.has(detail.type||'')&&<AssistantWorkspace key={detail.id+scope+details.visit} item={detail} scope={scope} shape={detailShape} open={showDetail} close={()=>setShowDetail(false)}/>}
    </>}
    <div className="plugin-list">
      {cards.map(item=>{
        if(filter==='theme'&&!item.theme||filter==='ready'&&!item.installed||filter==='tools'&&item.theme)return null
        const limited=rank(item)===1&&!pass?.active
        if(!('plugin' in item))return <BuiltinCard key={item.id} enabled={item.enabled} pending={pending}
          schedule={item.id==='builtin:schedule'} activate={item.paid?activate:undefined}
          locked={item.paid&&!pass?.active&&!limited} limited={limited}
          onChange={enabled=>act('settings',{[item.setting]:enabled})}/>
        const p=item.plugin
        if (p.unlisted&&!p.installed) return null
        const voice=p.id==='sensevoice', theme=p.type==='theme', source=p.author&&p.source
        const asr=voice||p.type==='voice'
        const ai=aiTypes.has(p.type||'')
        const media=p.type==='media'
        const working=inProgress(p)
        const next=pluginUpdate(p)
        const release=next||p.version
        const manualDownload=p.supported!==false&&p.manualUrl&&
          <Button variant="outline" title={`从 GitHub 下载${p.name} v${release}`}
            onClick={()=>onAction('online_open_link',{url:p.manualUrl!})}>手动下载</Button>
        const waiting=p.checking||(manualCheck===p.id&&checking)
        const updateLabel=waiting?'正在检查插件更新':next?(p.resumeBytes?'继续更新至 v':'更新至 v')+next:p.checkError?'重新检查插件更新':'检查插件更新'
        const feedback=manualCheck!==p.id?'':pending||waiting?'正在检查…':p.checkError?'检查失败，请重试':
          p.unlisted?'插件已下架':p.updateIssue||(next?`发现新版 v${next}`:'已是最新版本')
        const progress=Math.max(0,Math.min(100,p.progress||0))
        const upgrade=(p.updateNeedsUpgrade||p.needsUpgrade&&!next)&&<Button variant="outline" onClick={checkUpdate}><Download/>检查主程序更新</Button>
        return <section key={p.id} className="settings-card plugin-card" aria-label={p.name}>
          <header className="relative flex items-center gap-4">
            <PluginIcon id={p.id} type={p.type} light={p.light} dark={p.dark}/>
            <div className="min-w-0">
              <h3 className="truncate text-base font-semibold" title={p.name}>{p.name}</h3>
              <p className="mt-1 flex items-center text-xs text-muted-foreground">
                {source&&<button type="button" className="inline-flex min-w-0 items-center gap-0.5 rounded hover:text-primary"
                  title={'查看 @'+p.author+' 的源码'} onClick={()=>onAction('online_open_link',{url:source})}>
                  <span className="truncate">@{p.author}</span><ArrowUpRight size={13} className="shrink-0"/>
                </button>}
                {p.paid&&<PassChip preview={p.preview} locked={p.locked} limited={limited}/>}
                <span className="shrink-0">{voice?'SenseVoice Small · ':p.local?'本地主题 · ':source?'\u00a0· ':''}v{p.version}</span>
              </p>
            </div>
            {asr&&<VoiceWave/>}
            {theme&&p.paid&&(swatches[p.id]?
              <img alt="" className="theme-swatch" loading="lazy" decoding="async" src={swatches[p.id]}/>:
              <div aria-hidden="true" className="theme-dabs" style={{'--swatch':p.light,'--night':p.dark} as React.CSSProperties}><i/><i/><i/></div>)}
            {media&&<svg aria-hidden="true" className="plugin-wave plugin-yearline" viewBox="0 0 206 72">
              <path d="M0 57H206M0 46L32 21 58 48 121 8 177 50 206 31" stroke="currentColor" fill="none" strokeWidth="3" strokeLinejoin="round" pathLength="1"/>
              <circle cx="67" cy="14" r="10" fill="currentColor"/></svg>}
            {(ai||p.type==='bge')&&<svg aria-hidden="true" className="plugin-wave plugin-yearline" viewBox="0 0 206 72">
              <path d="M0 46Q30 4 70 36T142 36T206 36M0 28Q30 70 70 36T142 36T206 36" pathLength="1" stroke="currentColor" fill="none" strokeWidth="2.2"/>
              <circle cx="70" cy="36" r="5"/><circle cx="142" cy="36" r="7"/></svg>}
          </header>
          <p className="mt-5 [overflow-wrap:anywhere] text-[13px] leading-relaxed text-muted-foreground">{voice&&p.installed
            ? '导出会话或收藏时，可选「语音和文字」或「仅文字」。转写会延长导出时间。'
            : p.description}</p>
          {theme&&!p.incompatibility&&<div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1"><ShieldCheck size={14}/>无需数据权限</span>
            <span>{p.paid?'软件 · HTML · 年报':'启用后在「设置 → 外观」中选择'}</span>
          </div>}
          {!theme&&!!p.permissions?.length&&<div className="mt-2 flex items-start gap-1.5 text-xs leading-5 text-muted-foreground"><ShieldCheck className="mt-0.5 size-3.5 shrink-0"/><span>{p.permissions.join(' · ')}</span></div>}
          {p.enabled&&!working&&<div className="mt-3 flex flex-wrap items-center gap-2">
            {ai&&<Button disabled={busy} onClick={e=>openDetails(e,p)}><Sparkles/>{p.type==='knowledge'?'打开知识库':p.type==='reply'?'起草回复':'打开助手'}</Button>}
            {media&&<Button disabled={busy} onClick={e=>openDetails(e,p)}><FolderOpen/>管理归档</Button>}
            {p.paid&&theme&&<Button variant="outline" disabled={busy} onClick={e=>openDetails(e,p)}><Palette/>应用主题</Button>}
            {asr&&plugins.some(k=>k!==p&&k.installed&&(k.type==='voice'||k.id==='sensevoice'))&&(
              pass?.voice===p.id?<span className="inline-flex items-center gap-1.5 text-xs text-primary"><CheckCircle2 size={15}/>当前导出模型</span>:
              <Button variant="outline" disabled={busy} onClick={()=>act('plus_voice',{id:p.id})}>用于导出</Button>)}
            {p.type==='bge'&&(library?.enabled?<Button variant="outline" disabled={busy} onClick={e=>openDetails(e,library)}>打开知识库</Button>:
              <span className="text-xs text-muted-foreground">请安装并启用 AI 知识库后使用。</span>)}
          </div>}
          <AnimatedCollapse open={working&&p.phase!=='removing'}>
            <div className="pt-5">
              {p.phase==='downloading'&&<div className="mb-2 flex flex-wrap justify-between gap-x-2 gap-y-1 text-xs tabular-nums text-muted-foreground">
                {p.transfer?<><span>{formatBytes(p.transfer.received)} / {formatBytes(p.transfer.total)}</span>
                  <span>{downloadEstimate(p.transfer)}</span></>:<span>正在确认下载版本…</span>}
              </div>}
              <Progress aria-label={p.name+'插件进度'} value={progress} shimmer={working} aria-valuetext={'总进度 '+Math.floor(progress)+'%'}
                className="h-1.5 bg-primary/10 dark:bg-primary/15 [&_[data-slot=progress-indicator]]:bg-primary"/>
            </div>
          </AnimatedCollapse>
          {p.installed&&p.updateIssue&&!p.incompatibility&&<p className="pt-2 text-xs leading-5 text-muted-foreground">{p.updateIssue}</p>}
          {p.incompatibility&&<p role="alert" className="pt-3 text-[13px] leading-relaxed text-red-600 dark:text-red-400">{p.incompatibility}</p>}
          {p.phase==='error'&&p.error&&p.error!==p.incompatibility&&<p role="alert" className="pt-3 break-words text-xs leading-relaxed text-red-600 dark:text-red-400">{p.error}</p>}
          {p.installed&&!working&&upgrade&&<div className="mt-3">{upgrade}</div>}
          <footer className="mt-auto flex min-h-9 flex-wrap items-center justify-between gap-3 pt-5">
            {working ? <>
              <span role="status" className="inline-flex items-center gap-2 text-[13px] text-primary tabular-nums">
                <Loader size={14}/>{phases[p.phase]}{p.phase!=='removing'&&p.phase!=='cancelling'&&
                  (p.phase==='downloading'?' · 总进度 ':' · ')+Math.floor(progress)+'%'}
              </span>
              {p.phase!=='removing'&&<Button key="cancel" variant="outline" disabled={pending||p.phase==='cancelling'} onClick={()=>act('plugin_cancel',{id:p.id})}>取消</Button>}
            </> : !p.installed&&p.supported===false ? <>
              <span className="text-xs text-muted-foreground">{p.needsUpgrade?'需要新版 Moect':'当前环境暂不支持'}</span>
              {upgrade}
            </> : p.locked ? <>
              <span className="text-xs text-muted-foreground">{p.installed?'已安装 · 未授权':formatBytes(p.size)}</span>
              <div className="ml-auto flex items-center gap-1">
                {p.installed&&<Button variant="ghost" onClick={e=>{recordRemove(e);setRemoving(p);setRemoveOpen(true)}} disabled={busy}><Trash2/>卸载</Button>}
                <LockedButton open={activate}/>
              </div>
            </> : p.installed ? <>
              <div className="flex flex-wrap items-center gap-2.5">
                <label className="flex items-center gap-2.5 text-[13px] has-[:enabled]:cursor-pointer">
                  <PluginSwitch aria-label={'启用'+p.name} checked={p.enabled&&p.supported!==false} disabled={busy||p.supported===false}
                    onCheckedChange={enabled=>act('plugin_toggle',{id:p.id,enabled})}/>
                  {p.incompatibility?'暂不兼容':p.supported===false?'当前系统不支持':p.enabled?'已启用':'已停用'}
                </label>
                <span aria-live="polite" className="text-xs text-muted-foreground" title={feedback&&p.checkError||undefined}>
                  {feedback||(p.installedSize>0&&'占用 '+formatBytes(p.installedSize))}
                </span>
              </div>
              <div className="ml-auto flex items-center gap-2">
                {manualDownload}
                {!p.local&&!p.unlisted&&<button type="button" className={'online-update-shortcut'+(next?' available':'')}
                  title={updateLabel} aria-label={updateLabel} aria-busy={!!waiting}
                  disabled={busy||waiting}
                  onClick={()=>next?act('plugin_update',{id:p.id,version:next}):act('plugin_check',{id:p.id})}>
                  {waiting?<Loader/>:<Download size={16}/>}
                  {next&&<i className="online-update-dot" aria-hidden="true"/>}
                </button>}
                <Button key="remove" variant="ghost" className="text-muted-foreground hover:text-red-600 dark:hover:text-red-400"
                  onClick={event=>{recordRemove(event);setRemoving(p);setRemoveOpen(true)}} disabled={busy}>
                  <Trash2/>卸载
                </Button>
              </div>
            </> : <>
              <span className="text-xs text-muted-foreground tabular-nums">
                {p.incompatibility?'暂不兼容':p.supported===false?'当前系统不支持':p.resumeBytes?<>已下载 {formatBytes(p.resumeBytes)} / {formatBytes(p.size)}</>:<>下载 {formatBytes(p.size)}{p.installedSize>0&&' · 安装后 '+formatBytes(p.installedSize)}</>}
              </span>
              <div className="ml-auto flex items-center gap-2.5">
                {manualDownload}
                <Button disabled={busy||p.supported===false} onClick={()=>act('plugin_install',{id:p.id})}>
                  <Download/>{p.resumeBytes?'继续下载':p.phase==='error'?'重新下载':'在线安装'}
                </Button>
              </div>
            </>}
          </footer>
        </section>
      })}
    </div>

    {filter==='theme'&&!plugins.some(p=>p.type==='theme'&&(!p.unlisted||p.installed))&&<p className="py-10 text-center text-sm text-muted-foreground">暂无可用主题，可稍后刷新或导入本地配色。</p>}
    {filter!=='ready'&&plugins.some(p=>p.supported!==false&&!p.paid&&!p.local&&!p.unlisted&&(!p.installed||pluginUpdate(p)))&&<div className="mt-5 flex items-start gap-2 text-xs leading-5 text-muted-foreground">
      <Info className="mt-0.5 size-4 shrink-0"/>
      <p>免费插件在线安装使用 Cloudflare。网络不稳导致下载失败或卡住时，可从 GitHub 手动下载后导入。</p>
    </div>}

    {filter==='all'&&<PluginPreview/>}

    <Dialog open={importOpen} onOpenChange={open=>{if(!pending)setImportOpen(open)}}>
      <DialogContent frosted triggerShape={importShape} className="w-[calc(100%_-_2rem)] max-w-md p-6">
        <div className="flex items-center justify-between gap-3">
          <DialogTitle>本地导入插件</DialogTitle>
          <Button variant="ghost" size="icon" className="size-7 -mr-1" aria-label="关闭" disabled={pending} onClick={()=>setImportOpen(false)}><X/></Button>
        </div>
        <DialogDescription>限免中的插件可直接导入，其他付费插件需先激活本机。自制配色主题只需 plugin.json 和 LICENSE。</DialogDescription>
        <div className="mt-5 grid gap-2.5">
          {([{kind:'zip',title:'选择 ZIP 压缩包',icon:FileArchive},{kind:'folder',title:'选择已解压的文件夹',icon:FolderOpen}] as const).map(({kind,title,icon:Icon})=>
            <Button key={kind} variant="outline" className="h-14 rounded-2xl justify-start gap-3 has-[>svg]:px-4"
              disabled={busy} onClick={()=>act('plugin_import',{kind})}>
              <Icon className="size-5 text-primary"/>{title}<ChevronRight className="ml-auto text-muted-foreground"/>
            </Button>)}
        </div>
      </DialogContent>
    </Dialog>
    <Dialog open={removeOpen} onOpenChange={open=>{if(!pending)setRemoveOpen(open)}}>
      <DialogContent frosted triggerShape={removeShape} className="w-[calc(100%_-_2rem)] max-w-md p-6">
        <DialogTitle className="[overflow-wrap:anywhere]">卸载「{removing?.name}」？</DialogTitle>
        <DialogDescription className="mt-3 leading-relaxed">
          将移除本机上的插件文件，已导出的内容会保留。{removing?.type==='media'&&'将关闭自动检查，保留已选归档。'}{(removing?.id==='sensevoice'||removing?.type==='voice')&&'转写缓存可在「设置」的「缓存与存储」中清理。'}
        </DialogDescription>
        <div className="mt-6 flex justify-end gap-2">
          <Button variant="ghost" disabled={pending} onClick={()=>setRemoveOpen(false)}>取消</Button>
          <Button className="bg-red-600 text-white hover:bg-red-700" disabled={busy} onClick={()=>act('plugin_uninstall',{id:removing?.id})}>确认卸载</Button>
        </div>
      </DialogContent>
    </Dialog>
  </div>
}
