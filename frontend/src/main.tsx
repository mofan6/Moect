import {Component} from 'react'
import {createRoot} from 'react-dom/client'
import {App} from './App'
import {CloseDialog} from './CloseDialog'
import {finishFailedStartup} from './useStartupScreen'
import {Button} from '@/components/ui/button'
import {WindowControls,WindowDragRegion} from '@/components/ui/window-controls'
import '../styles/globals.css'
import '../styles/fonts.css'

// A render failure must leave the frameless window operable. Retry only the UI,
// keeping the native service and its running jobs alive.
class AppBoundary extends Component {
  state={failed:false}

  static getDerivedStateFromError(){return {failed:true}}

  componentDidCatch(){
    window.__wce=undefined
    if(!window.__ready)finishFailedStartup()
  }

  render(){
    if(!this.state.failed)return <App/>
    return <div className="flex h-screen flex-col bg-background text-foreground">
      <CloseDialog/>
      <div className="flex h-12 items-center px-4"><WindowDragRegion/><WindowControls/></div>
      <div className="flex flex-1 flex-col items-center justify-center gap-4 pb-12">
        <p role="alert">界面显示异常，请重新加载。</p>
        <Button onClick={()=>this.setState({failed:false})}>重新加载界面</Button>
      </div>
    </div>
  }
}

createRoot(document.getElementById('root')!).render(<AppBoundary/>)
