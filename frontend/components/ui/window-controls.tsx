// Adapted from QCE's window-controls.tsx.
// Native WebView2 regions handle pointer capture on the window's UI thread.
import {useEffect,useState} from 'react'
import {Close as DialogClose} from '@radix-ui/react-dialog'
import {Maximize2,Minus,Square,X} from 'lucide-react'
import {call,isMac} from '@/src/native'

export function WindowDragRegion({className=''}:{className?:string}){
  if(isMac)return <div className={`flex-1 ${className}`}/>
  return <div data-window-drag className={`h-full min-w-0 flex-1 ${className}`}
    onMouseDown={e=>{if(!window.__wceNativeRegions&&e.button===0&&e.target===e.currentTarget)void call('window_drag')}}
    onDoubleClick={e=>{if(!window.__wceNativeRegions&&e.target===e.currentTarget)void call('window_maximize')}}/>
}
const controlStyle='flex items-center justify-center text-muted-foreground/60 transition-colors hover:bg-black/[0.04] hover:text-foreground dark:hover:bg-white/[0.06]'
export function WindowControls({dialog=false}:{dialog?:boolean}){
  const native=!isMac
  const [maximized,setMaximized]=useState(false)
  useEffect(()=>{
    if(!native)return
    const update=(data:{maximized:boolean})=>setMaximized(!!data?.maximized)
    const listener=(event:Event)=>update((event as CustomEvent).detail)
    window.addEventListener('wce-window-state',listener)
    void call('window_state').then(update)
    return ()=>window.removeEventListener('wce-window-state',listener)
  },[native])
  if(!native&&!dialog)return null
  // Only the main window extends its caption buttons to the outer edge.
  const buttonClass=controlStyle+(dialog?' size-9 rounded-full active:bg-accent':' h-full w-11')
  const Close=dialog?DialogClose:'button'
  const maximize=maximized?'还原':'最大化'
  return <div className={'flex ml-1 flex-shrink-0 select-none [-webkit-app-region:no-drag] '+(dialog?'gap-2':'h-12 -mr-4')}>
    {native&&<>
      <button type="button" aria-label="最小化" title="最小化窗口" onClick={()=>void call('window_minimize')} className={buttonClass}>
        <Minus className="w-3.5 h-3.5" strokeWidth={1.6}/>
      </button>
      <button type="button" aria-label={maximize} title={maximize+'窗口'} onClick={()=>void call('window_maximize').then(data=>setMaximized(!!data?.maximized))} className={buttonClass}>
        {maximized?<Square className="w-2.5 h-2.5" strokeWidth={1.4}/>:<Maximize2 className="w-3 h-3" strokeWidth={1.4}/>}
      </button>
    </>}
    <Close type="button" aria-label="关闭" title={dialog?'关闭弹窗':'关闭窗口'}
      onClick={dialog?undefined:()=>window.dispatchEvent(new Event('moect-close'))}
      className={buttonClass+' hover:bg-red-500 hover:text-white dark:hover:bg-red-500'}>
      <X className="w-3.5 h-3.5" strokeWidth={1.6}/>
    </Close>
  </div>
}
