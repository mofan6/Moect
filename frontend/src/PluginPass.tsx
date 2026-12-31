import {useEffect, useLayoutEffect, useMemo, useState, type CSSProperties} from 'react'
import {ArrowUpRight, Check, CheckCircle2, KeyRound, Laptop, LockKeyhole, RefreshCw, ShieldCheck, Sparkles, X} from 'lucide-react'
import {Button} from '@/components/ui/button'
import {AnimatedCollapse} from '@/components/ui/animated-collapse'
import {Dialog,DialogContent,DialogTitle,DialogDescription,type DialogTriggerShape} from '@/components/ui/dialog'
import {Loader} from '@/components/ui/loader'
import {Switch} from '@/components/ui/switch'
import {call} from './native'
import {toast} from '@/components/ui/toast'
import type {Plugin} from './PluginsPage'

type Art={skin?:Record<string,string>;picture:string;darkPicture?:string;motion:string;ink:string;radius:number;illustrated:boolean;quips:string[]}
export type Pass={
  active:boolean;bound:boolean;tail:string;until:number;online:boolean;notice:string;store:string;
  offerFrom?:number;offerUntil?:number;freePluginIds?:string[];offerNames?:string[];revision?:number;checking:boolean;checkedAt?:number;refreshOK?:boolean;refreshPartial?:boolean;voice:string;styles:Record<string,string>;decoration?:string;annualArt?:string;annualColors?:Record<string,string>
}
// Keep both SVG variants for this selection. A mode change needs no bridge round-trip.
export function useArtwork(id:string|undefined,dark:boolean,desktop=false) {
  const [scene,setScene]=useState<{key:string;art:Art}>()
  const key=id||''
  useEffect(()=>{
    if(!key){setScene(undefined);return}
    let current=true
    call('plus_art',{id:key,both:true}).then(art=>{if(current)setScene({key,art})}).catch(()=>{if(current)setScene(undefined)})
    return ()=>{current=false}
  },[key])
  const skin=useMemo(()=>scene?.key===key && scene?.art.skin
    ? Object.fromEntries(Object.entries(scene.art.skin).map(([k,v])=>['--skin-'+k,v])) : undefined,[key,scene])
  // Popovers and dialogs live outside the app tree. Never project report-only art onto them.
  useLayoutEffect(()=>{
    if(!desktop||!skin)return
    const root=document.documentElement
    root.dataset.desktopSkin=''
    for(const [k,v] of Object.entries(skin))root.style.setProperty(k,v)
    return ()=>{
      delete root.dataset.desktopSkin
      for(const k of Object.keys(skin))root.style.removeProperty(k)
    }
  },[desktop,skin])
  return useMemo(()=>{
    if(!scene||scene.key!==key)return undefined
    const {motion,radius,ink,illustrated}=scene.art
    const picture=dark&&scene.art.darkPicture||scene.art.picture
    const style={...skin,'--moect-art-content':'""','--moect-illustration':'url("'+picture+'")','--moect-motion':'url("'+motion+'")',
      '--moect-opacity':illustrated?'.98':'.74','--moect-corner':radius+'px','--moect-ink':ink} as CSSProperties
    return {style,lines:scene.art.quips}
  },[key,scene,skin,dark])
}
// A tap uses local state only. No timer, bridge call or navigation rerender.
export function ThemeCompanion({lines}:{lines:string[]}) {
  const [tap,setTap]=useState(0)
  if(!lines?.length)return <div className="nav-theme-art" aria-hidden="true"/>
  return <div className="nav-theme-art interactive">
    <button type="button" aria-label="和主题互动" className="companion-button" onClick={()=>setTap(n=>n+1)}>
      <span key={tap} className={tap?'companion-picture tapped':'companion-picture'}/>
    </button>
    {tap>0&&<span key={tap} className="companion-quip" role="status">{lines[(tap-1)%lines.length]}</span>}
  </div>
}

export function artStyle(art?:CSSProperties,colors?:Record<string,string>):CSSProperties|undefined {
  if(!colors)return art
  return {...art,...Object.fromEntries(Object.entries(colors).map(([key,value])=>['--'+key,value]))} as CSSProperties
}

type Shape={shape?:DialogTriggerShape;close:()=>void;changed:()=>Promise<void>}
const offerDay=new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',dateStyle:'long'})
function offerText(pass:Pass) {
  const names=pass.offerNames
  if(!pass.offerFrom||!pass.offerUntil||!names?.length)return ''
  const products=names.length>2?names.slice(0,2).join('、')+'等 '+names.length+' 款插件':names.join('、')
  return `北京时间 ${offerDay.format(pass.offerFrom*1000)}至${offerDay.format(pass.offerUntil*1000-1)}，${products}限时免费。`
}

function PurchaseButton({pass,disabled,className,showError}:{pass:Pass;disabled?:boolean;className?:string;showError?:(message:string)=>void}) {
  const [opening,setOpening]=useState(false)
  if(pass.active||pass.bound||!pass.store)return null
  async function buy(){
    if(opening)return
    setOpening(true)
    showError?.('')
    try {
      // The native bridge validates the current signed listing again at click time.
      await call('plus_store')
    } catch(err) {
      const message=(err as Error).message
      if(showError)showError(message)
      else toast.error(message)
    } finally {setOpening(false)}
  }
  return <Button type="button" variant="outline" className={className} disabled={disabled||opening} onClick={buy}>
    购买卡密{opening?<Loader/>:<ArrowUpRight/>}
  </Button>
}

export function PassDialog({pass,open,close,changed,shape}:{pass:Pass;open:boolean}&Shape) {
  const [card,setCard]=useState('')
  const [pending,setPending]=useState('')
  const [confirm,setConfirm]=useState('')
  const [error,setError]=useState('')
  const [unbind,setUnbind]=useState(false)
  const [visible,setVisible]=useState(false)
  const [keys,setKeys]=useState<'none'|'saved'|'confirm'>('none')
  useEffect(()=>{
    if(!open)return
    let live=true
    setKeys('none')
    call('plus_credentials',{}).then(v=>{if(live&&v.stored)setKeys('saved')}).catch(()=>{})
    return ()=>{live=false}
  },[open])
  async function clearKeys(){
    if(keys!=='confirm'){setKeys('confirm');return}
    setPending('clear');setError('')
    try{
      await call('plus_clear_credentials',{confirm:true})
      setKeys('none');toast.success('已清除本机保存的全部模型密钥')
    }catch(e){setError((e as Error).message)}
    finally{setPending('')}
  }
  useEffect(()=>{
    if(!open||pass.active){setCard('');setConfirm('');setVisible(false)}
    if(!open||!pass.bound)setUnbind(false)
    if(!open)setError('')
  },[open,pass.active,pass.bound])
  async function submit(op:'activate'|'verify'|'release') {
    if(pending)return
    setPending(op);setError('')
    try {
      const data=await call('plus_'+op,op==='activate'?{card,confirm}:{})
      if(data?.confirm){setConfirm(data.confirm);return}
      setUnbind(false);setCard('');setConfirm('')
      await changed()
      toast.success(op==='release'?'已解绑这台设备':op==='verify'?'已刷新授权':'全部付费插件已激活')
      close()
    } catch(err) {
      setError((err as Error).message)
      await changed().catch(()=>{})
    } finally {setPending('')}
  }
  const waiting=!!pending
  const showActivation=!pass.active&&!unbind
  return <Dialog open={open} onOpenChange={value=>{if(!value&&!waiting)close()}}>
    <DialogContent frosted triggerShape={shape} className="w-[calc(100%_-_2rem)] max-w-[478px] max-h-[92vh]" scrollAreaClassName="overflow-x-hidden p-6">
      <div className="flex items-center gap-3">
        <span className="plugin-symbol !size-10 !rounded-[14px]">{pass.active?<ShieldCheck size={20}/>:<KeyRound size={20}/>}</span>
        <DialogTitle className="flex-1">{pass.active?'管理永久授权':pass.bound?'验证永久授权':'激活全部付费插件'}</DialogTitle>
        <Button variant="ghost" size="icon" className="size-7" disabled={waiting} aria-label="关闭" onClick={close}><X/></Button>
      </div>
      <DialogDescription className="mt-3 leading-6">一次支付 ¥6.66，永久使用全部付费插件及后续更新。AI 服务的调用费用由模型服务商另计。</DialogDescription>
      <div className="pass-note mt-4">
        {pass.bound?<><span className="flex items-center gap-2 font-semibold"><Laptop size={16}/>本机 · 尾号 {pass.tail}</span>
          <p>最近一次验证的离线凭证有效至 {new Date(pass.until*1000).toLocaleString('zh-CN',{hour12:false})}。</p></>
          :<p>一张卡密同时限一台设备使用。请妥善保留卡密，在新设备输入即可换机。</p>}
        {!!pass.offerNames?.length&&!pass.active&&<p className="text-primary">{offerText(pass)}</p>}
        <p>软件更新会保留授权和插件。每 24 小时最多换机 5 次，联网时自动验证。断网后最多可用 24 小时，重新联网即可续验。</p>
      </div>
      {keys!=='none'&&!unbind&&!confirm&&<div className="mt-3 flex items-center gap-3 text-xs">
        <button className={keys==='confirm'?'text-red-500':'text-muted-foreground hover:text-primary'} disabled={waiting} onClick={clearKeys}>
          {keys==='confirm'?'确认清除本机全部模型密钥':'清除本机模型密钥'}
        </button>
        {keys==='confirm'&&<button className="text-primary" disabled={waiting} onClick={()=>setKeys('saved')}>取消</button>}
      </div>}
      {pass.notice&&!error&&<p className="mt-3 text-xs leading-5 text-muted-foreground">{pass.notice}</p>}
      {showActivation&&<form className="mt-5" onSubmit={event=>{event.preventDefault();if(!confirm&&card.trim())void submit('activate')}}>
        <label className="mb-2 block text-[13px] font-medium" htmlFor="pass-card">卡密</label>
        <div className="relative">
          <input id="pass-card" className="plus-input pr-14 font-mono" type={visible?'text':'password'} placeholder="MOE-…" maxLength={90} value={card}
            autoComplete="off" spellCheck={false} disabled={waiting} onChange={e=>{setCard(e.target.value);setConfirm('');setError('')}}/>
          <button type="button" className="absolute right-3 top-1/2 -translate-y-1/2 text-xs text-primary" onClick={()=>setVisible(!visible)}>{visible?'隐藏':'显示'}</button>
        </div>
      </form>}
      <AnimatedCollapse open={!!confirm||unbind}>
        <div role="alert" className="mt-3 rounded-xl bg-amber-500/10 p-3 text-[13px] leading-5 text-amber-800 dark:text-amber-300">
          {unbind?'解绑后，本机将停用限免范围以外的付费插件。插件和文件不会删除，再次激活需要原卡密。':'卡密已绑定其他设备。确认换机后，旧设备的永久授权将在联网复核或离线凭证到期后失效。'}
        </div>
      </AnimatedCollapse>
      {error&&<p role="alert" className="mt-3 text-[13px] text-red-600 dark:text-red-400">{error}</p>}
      <div className="mt-5 flex flex-wrap items-center justify-end gap-2">
        {pass.bound&&!confirm&&<Button disabled={waiting} variant="ghost" className="mr-auto" onClick={()=>{setUnbind(!unbind);setVisible(false);setCard('');setError('')}}>{unbind?'取消':'解除绑定'}</Button>}
        {!confirm&&<PurchaseButton pass={pass} disabled={waiting} className="mr-auto" showError={setError}/>}
        {unbind?<Button disabled={waiting} variant="destructive" onClick={()=>submit('release')}>确认解绑</Button>:<>
          {pass.bound&&!confirm&&<Button variant={pass.active?'default':'outline'} disabled={waiting} onClick={()=>submit('verify')}>{pending==='verify'?<Loader/>:<RefreshCw/>}联网验证</Button>}
          {confirm&&<Button variant="outline" disabled={waiting} onClick={()=>setConfirm('')}>取消</Button>}
          {!pass.active&&<Button disabled={waiting||!card.trim()} onClick={()=>submit('activate')}>{pending==='activate'?<Loader/>:<Check/>}{confirm?'确认换机':'激活本机'}</Button>}
        </>}
      </div>
    </DialogContent>
  </Dialog>
}

export function PassBanner({pass,open,refresh,manual,pending}:{pass:Pass;open:(event:React.MouseEvent<HTMLElement>)=>void;refresh:()=>void;manual:boolean;pending:boolean}) {
  const active=pass.active
  const status=!manual?'':pass.checking||pending?'正在检查全部在线插件…':pass.refreshOK?'已刷新插件目录并检查更新。':
    pass.refreshPartial?'部分插件检查失败，已保留上次结果。':'刷新失败，请检查网络后重试。'

  return <div className={'pass-banner'+(active?' is-active':'')}>
    <div className="pass-stamp">{active?<CheckCircle2/>:<Sparkles/>}</div>
    <div className="min-w-0 flex-1">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[15px] font-semibold">
        {active?'已激活全部付费插件':pass.bound?'本机授权待验证':'全部付费插件'}
        <span className="pass-chip">{active?'永久有效':pass.bound?'请联网验证':'¥6.66 · 一次购买'}</span>
      </div>
      <p role="status" className="mt-1.5 text-xs leading-5 text-muted-foreground">{status||pass.notice||(active?
        '包含后续所有付费插件和更新，可在下方按需安装。':'永久使用，包含后续新增的付费插件和更新。免费功能照常使用。')}</p>
      {!!pass.offerNames?.length&&!active&&<p className="mt-1 text-xs leading-5 text-primary">{offerText(pass)}</p>}
    </div>
    <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-2">
      <Button variant="ghost" size="icon" className="size-8" aria-label="检查全部插件更新" title="刷新目录并检查全部在线插件更新" disabled={pass.checking||pending} onClick={refresh}>
        <RefreshCw className={manual&&(pass.checking||pending)?'animate-spin':''}/>
      </Button>
      <PurchaseButton pass={pass}/>
      <Button variant={active?'outline':'default'} onClick={open}>{active?<ShieldCheck/>:<KeyRound/>}{pass.bound?'管理授权':'卡密激活'}</Button>
    </div>
  </div>
}

const targets=[['app','软件外观','侧栏、界面和卡片配色'],['archive','HTML 导出','会话、朋友圈、收藏等导出页面'],['annual','年报','个人、双人、群聊年报和 HTML 文件']]
export function ThemeTargets({item,pass,accent,open,close,changed,shape}:{item:Plugin;pass:Pass;accent:string;open:boolean}&Shape) {
  const art=useArtwork(item.id+'/'+item.version,document.documentElement.classList.contains('dark'))
  const {archive,annual}=pass.styles
  const [enabled,setEnabled]=useState<string[]>([])
  useLayoutEffect(()=>{
    if(open)setEnabled(targets.map(([key])=>key).filter(k=>k==='app'||pass.styles[k]==='inherit'?accent==='plugin:'+item.id:pass.styles[k]===item.id))
  },[open,item.id,accent,archive,annual])
  const [saving,setSaving]=useState(false)
  const commit=async(follow=false)=>{
    setSaving(true)
    try {
      await call(follow?'plus_follow':'plus_style',{id:item.id,targets:enabled})
      await changed()
      close()
      toast.success(follow?'导出和年报已跟随软件主题':'已保存主题设置')
    } catch(err){toast.error((err as Error).message)}
    finally {setSaving(false)}
  }
  return <Dialog open={open} onOpenChange={v=>{if(!v&&!saving)close()}}>
    <DialogContent frosted triggerShape={shape} className="max-w-[440px] p-6">
      <div className="flex items-center justify-between">
        <DialogTitle>{item.name}</DialogTitle>
        <Button variant="ghost" size="icon" className="size-7" disabled={saving} onClick={close} aria-label="关闭"><X/></Button>
      </div>
      <DialogDescription>选择应用位置。已导出的文件会保留原来的外观。</DialogDescription>
      <div className="theme-showcase" aria-hidden="true" style={{...art?.style,'--swatch':item.light,'--night':item.dark} as CSSProperties}>
        <div className="theme-sample"><i/><i/><i/></div><div className="theme-figure"/>
      </div>
      <div className="mt-3 divide-y divide-border/60">
        {targets.map(([id,label,hint])=><label className="flex cursor-pointer items-center justify-between gap-3 py-3" key={id}>
          <div><h4 className="text-sm font-medium">{label}</h4><p className="mt-1 text-xs text-muted-foreground">{hint}</p></div>
          <Switch aria-label={'应用到'+label} disabled={saving} checked={enabled.includes(id)} onCheckedChange={v=>setEnabled(prev=>v?[...prev,id]:prev.filter(t=>t!==id))}/>
        </label>)}
      </div>
      <div className="mt-4 flex items-center justify-between gap-2">
        <Button variant="ghost" className="text-xs text-muted-foreground" disabled={saving} onClick={()=>commit(true)}>导出和年报跟随软件</Button>
        <Button disabled={saving} onClick={()=>commit()}><Check/>保存设置</Button>
      </div>
    </DialogContent>
  </Dialog>
}

export function LockedButton({open}:{open:(e:React.MouseEvent<HTMLElement>)=>void}) {
  return <Button variant="outline" onClick={open}><LockKeyhole/>激活使用</Button>
}
