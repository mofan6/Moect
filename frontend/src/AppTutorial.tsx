import {useEffect,useRef,useState,type ReactNode} from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import {AnimatePresence,motion,useReducedMotion} from 'framer-motion'
import {ArrowLeft,ArrowRight,Check,CheckCircle2,Download,FileText,FolderOpen,Images,Info,MessageCircle} from 'lucide-react'
import {WindowControls,WindowDragRegion} from '@/components/ui/window-controls'
import './app-tutorial.css'

const pages=[
  {label:'01 / 打开备份',title:<>准备好本地备份<br/><em>点“打开备份”</em></>,
    copy:'选择已解密的电脑微信 4.x 备份目录，里面应有 session 和 message 文件夹。',
    note:'如果只是想先看看导出效果，可以在概览页点“体验演示”。'},
  {label:'02 / 导出会话',title:<>选中好友或群聊<br/><em>预览后再导出</em></>,
    copy:'在“会话”里点击预览。选好时间和导出格式，再点“开始批量导出”。一次可以选多个会话。',
    note:'图片、语音和视频取自备份。表情包、朋友圈和收藏页面需要 4.x 备份中有对应的资源库。'},
  {label:'03 / 查看文件',title:<>打开“任务”<br/><em>找到导出文件</em></>,
    copy:'导出完成后点“打开文件位置”。HTML 归档里的 index.html 可以直接用浏览器打开。',
    note:'移动 HTML 归档时，请带上整个文件夹，里面还放着图片、视频和语音。'},
]

function MockFrame({title,children}:{title:string;children:ReactNode}){
  return <div className="onboarding-mock-frame"><header><span/><span/><span/><b>{title}</b></header>{children}</div>
}

function Scene({page}:{page:number}){
  if(page===0)return <MockFrame title="Moect · 打开备份">
    <div className="onboarding-folder-title"><FolderOpen/>选择一份备份</div>
    <div className="onboarding-file primary"><FolderOpen/><div><b>电脑微信 4.x 备份</b><span>含 session、message 等目录</span></div></div>
    <div className="onboarding-file"><FolderOpen/><div><b>msg 媒体目录</b><span>可选，与 db_storage 或 decrypted 放在同一级</span></div></div>
  </MockFrame>
  if(page===1)return <MockFrame title="Moect · 会话预览">
    <div className="onboarding-chat-title"><MessageCircle/>示例群聊<span>预览</span></div>
    <div className="onboarding-chat-row"><span>甲</span><p>这是一条聊天记录。</p></div>
    <div className="onboarding-chat-row outgoing"><p>图片和语音也可以一起导出。</p><span>你</span></div>
    <div className="onboarding-export-options"><span><Check/>图片 / 动画表情</span><span className="unchecked"><i/>快速导出：关闭</span></div>
    <div className="onboarding-export-action"><span>常用格式：HTML</span><span className="onboarding-mock-button"><Download/>导出</span></div>
  </MockFrame>
  return <MockFrame title="任务 → 打开文件夹">
    <div className="onboarding-folder-title"><FolderOpen/>聊天记录导出</div>
    <div className="onboarding-file primary"><FileText/><div><b>index.html</b><span>双击，用浏览器查看</span></div><ArrowRight/></div>
    <div className="onboarding-file"><FolderOpen/><div><b>资源文件夹</b><span>图片、视频等</span></div><Images/></div>
    <div className="onboarding-folder-tip"><CheckCircle2/>复制时，整个文件夹一起带走</div>
  </MockFrame>
}

export function AppTutorial({open,onClose}:{open:boolean;onClose:()=>void}){
  const [page,setPage]=useState(0),[direction,setDirection]=useState(1)
  const title=useRef<HTMLHeadingElement>(null),reduced=useReducedMotion(),current=pages[page]
  useEffect(()=>{if(open){setPage(0);setDirection(1);title.current?.focus()}},[open])
  const go=(next:number)=>{if(next<0||next>=pages.length)return;setDirection(next>page?1:-1);setPage(next)}
  return <Dialog.Root open={open} onOpenChange={next=>{if(!next)onClose()}}><Dialog.Portal>
    <Dialog.Content className="app-onboarding" aria-describedby="onboarding-copy" onPointerDownOutside={event=>event.preventDefault()} onInteractOutside={event=>event.preventDefault()} onOpenAutoFocus={event=>{event.preventDefault();title.current?.focus()}}>
      <header className="onboarding-topbar"><span className="onboarding-brand"><img src="./icon.svg" alt=""/>Moect <small>使用教程</small></span><WindowDragRegion/><WindowControls/></header>
      <main className="onboarding-stage"><AnimatePresence initial={false} mode="wait" custom={direction}>
        <motion.div key={page} className="onboarding-slide" custom={direction} onAnimationComplete={()=>title.current?.focus({preventScroll:true})}
          initial={reduced?{opacity:0}:{opacity:0,x:direction*32}} animate={{opacity:1,x:0}} exit={reduced?{opacity:0}:{opacity:0,x:-direction*24}} transition={{duration:reduced ? .05 : .28,ease:'easeOut'}}>
          <section className="onboarding-text"><span className="onboarding-kicker">{current.label}</span><Dialog.Title ref={title} tabIndex={-1}>{current.title}</Dialog.Title><Dialog.Description id="onboarding-copy">{current.copy}</Dialog.Description><div className="onboarding-note"><Info/><span>{current.note}</span></div></section>
          <div className="onboarding-scene"><Scene page={page}/></div>
        </motion.div>
      </AnimatePresence></main>
      <footer className="onboarding-footer"><div className="onboarding-progress" aria-label="教程页码">{pages.map((item,index)=><button type="button" key={item.label} aria-label={`第 ${index+1} 页：${item.label}`} aria-current={index===page?'step':undefined} onClick={()=>go(index)}><span/></button>)}<small>{page+1} / {pages.length}</small></div>
        <div className="onboarding-actions"><button type="button" className="onboarding-skip" onClick={onClose}>关闭教程</button><button type="button" className="onboarding-prev" disabled={page===0} onClick={()=>go(page-1)} aria-label="上一页"><ArrowLeft size={17}/></button><button type="button" className="onboarding-next" onClick={()=>page===pages.length-1?onClose():go(page+1)}>{page===pages.length-1?'开始使用':'下一页'}<ArrowRight size={17}/></button></div>
      </footer>
    </Dialog.Content>
  </Dialog.Portal></Dialog.Root>
}
