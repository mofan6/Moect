import {useMemo} from 'react'
import ReactMarkdown,{type Components} from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type {Element,ElementContent,Root,RootContent} from 'hast'
import './AssistantAnswer.css'

type AnswerProps={answer:string;included:readonly number[];onCite:(number:number)=>void}

// Never mount remote resources or turn model-generated URLs into navigation.
// The only interactive nodes are the local buttons inserted below.
const allowed=['p','h1','h2','h3','h4','h5','h6','blockquote','strong','em','del','ul','ol','li',
  'br','hr','table','thead','tbody','tr','th','td','pre','code','button','sup','sub']
const components:Components={
  table:({children})=><div className="assistant-answer-table"><table>{children}</table></div>,
}

function inline(text:string,sent?:Set<number>):ElementContent[] {
  const parts:ElementContent[]=[]
  let offset=0
  // CommonMark leaves emphasis literal around Chinese punctuation in phrases
  // such as 将**“周六”**改为周日. Only repair text nodes, never code or links.
  for(const match of text.matchAll(/\*\*([^*\n]+)\*\*|\[[1-9]\d{0,6}(?:\s*[,，、]\s*[1-9]\d{0,6})*\]|【[1-9]\d{0,6}】/g)){
    const bold=match[1]
    const ids=bold?[]:match[0].slice(1,-1).split(/[,，、]/).map(Number)
    if(bold?!/\p{Script=Han}/u.test(bold):!ids.some(n=>sent?.has(n)))continue
    if(match.index>offset)parts.push({type:'text',value:text.slice(offset,match.index)})
    if(bold)parts.push({type:'element',tagName:'strong',properties:{},children:inline(bold,sent)})
    for(const n of ids){
      if(!sent?.has(n))parts.push({type:'text',value:'['+n+']'})
      else parts.push({type:'element',tagName:'button',properties:{
        type:'button',className:['assistant-citation'],'data-cite':n,'aria-label':'查看第 '+n+' 条原句',
      },children:[{type:'text',value:String(n)}]})
    }
    offset=match.index+match[0].length
  }
  if(offset<text.length)parts.push({type:'text',value:text.slice(offset)})
  return parts
}

function annotate(node:Root|Element,sent?:Set<number>){
  if(node.type==='element'&&['pre','code','a'].includes(node.tagName))return
  const children:RootContent[]=[]
  for(const child of node.children){
    if(child.type==='element'&&child.tagName==='input'){
      children.push({type:'text',value:child.properties.checked?'☑':'☐'})
    }else if(child.type==='text'){
      const last=children.at(-1)
      const text=last?.type==='element'&&last.tagName==='br'?child.value.replace(/^\n/,''):child.value
      if(/[\[【*]/.test(text))children.push(...inline(text,sent))
      else children.push({type:'text',value:text})
    }else{
      if(child.type==='element')annotate(child,sent)
      children.push(child)
    }
  }
  node.children=children
}

// Preserve ordered steps, list indentation, table columns and literal code when
// copying. Stripping punctuation with a regexp would corrupt real chat text.
function plain(node:Root|RootContent):string {
  if(node.type==='text')return node.value
  if(node.type==='root')return node.children.map(plain).filter(t=>t.trim()).map(t=>t.trimEnd()).join('\n\n')
  if(node.type!=='element')return ''
  const {tagName:tag,children}=node
  if(tag==='br')return '\n'
  if(tag==='blockquote')return children.map(plain).join('').trim()
  if(tag==='ul'||tag==='ol'){
    const start=Number(node.properties.start??1)
    return children.filter(c=>c.type==='element'&&c.tagName==='li').map((c,i)=>{
      const text=plain(c).trim().replace(/\n/g,'\n  ')
      return (tag==='ol'?(start+i)+'. ':text.startsWith('☐')||text.startsWith('☑')?'':'• ')+text
    }).join('\n')
  }
  if(tag==='tr')return children.filter(c=>c.type==='element').map(plain).join('\t')
  if(['table','thead','tbody'].includes(tag))return children.filter(c=>c.type==='element').map(plain).join('\n')
  return children.map(plain).join('')
}

function format(answer:string,sent?:Set<number>){
  let text=''
  try{
    const content=ReactMarkdown({
      children:answer,skipHtml:true,allowedElements:allowed,unwrapDisallowed:true,components,
      remarkPlugins:[remarkGfm],
      rehypePlugins:[()=> (tree:Root)=>{
        annotate(tree,sent)
        if(!sent)text=plain(tree).trim()
      }],
    })
    return {content,text}
  }catch{
    // Even malformed or deeply nested responses remain selectable as inert text.
    return {content:<p>{answer}</p>,text:answer}
  }
}

export function answerText(answer:string){return format(answer).text}

export function AssistantAnswer({answer,included,onCite}:AnswerProps) {
  const sent=useMemo(()=>new Set(included.map(index=>index+1)),[included])
  const content=useMemo(()=>format(answer,sent).content,[answer,sent])
  return <article aria-label="模型回答" className="assistant-answer" onClick={event=>{
    const n=Number((event.target as HTMLElement).dataset.cite)
    if(sent.has(n))onCite(n)
  }}>{content}</article>
}
