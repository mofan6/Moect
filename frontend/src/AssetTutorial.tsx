import {useEffect,useState} from 'react'
import {BookOpen} from 'lucide-react'
import {WindowControls,WindowDragRegion} from '@/components/ui/window-controls'
import {toast} from '@/components/ui/toast'
import {call} from './native'
import './asset-tutorial.css'

type Kind='app'
const shownThisSession=new Set<Kind>()

/** Read first; acknowledge only when shown, so a cancelled React mount loses nothing. */
export function useAssetTutorial(kind:Kind,enabled=true){
  const [open,setOpen]=useState(false)
  const [checked,setChecked]=useState(false)
  useEffect(()=>{
    let stopped=false
    if(enabled&&shownThisSession.has(kind))setChecked(true)
    const showIfNeeded=(seen:boolean)=>{
      if(stopped)return
      setChecked(true)
      if(!seen&&!shownThisSession.has(kind)){shownThisSession.add(kind);setOpen(true)}
    }
    if(enabled&&!shownThisSession.has(kind))void call('tutorial_status',{kind})
      .then(result=>showIfNeeded(result.seen===true)).catch(()=>showIfNeeded(false))
    return()=>{stopped=true}
  },[kind,enabled])
  useEffect(()=>{
    if(!open)return
    shownThisSession.add(kind)
    void call('tutorial_seen',{kind}).catch(error=>toast.warning('教程显示记录未保存',{description:(error as Error).message}))
  },[open,kind])
  return {open,checked,show:()=>{shownThisSession.add(kind);setOpen(true)},close:()=>setOpen(false)}
}

export function TutorialTopBar({label}:{label:string}){
  return <header className="tutorial-topbar">
    <span className="tutorial-brand"><img src="./icon.svg" alt=""/>Moect</span>
    <span className="tutorial-header-divider"/>
    <span className="tutorial-header-label"><BookOpen size={13}/>{label}</span>
    <WindowDragRegion/><WindowControls/>
  </header>
}
