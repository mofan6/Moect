import {useState} from 'react'
import {FolderOpen, LogOut} from 'lucide-react'
import {Button} from '@/components/ui/button'
import {DialogDescription, DialogTitle} from '@/components/ui/dialog'
import {call} from './native'

type Backup = {id: string; name: string; wxid: string}
type PartialBackup = {detail: string; token: string}
type Props = {
  hasLibrary: boolean
  onCloseLibrary: () => void
  onOpen: (id: string, wxid: string, confirm?: string) => Promise<PartialBackup | void>
  busy: boolean
}

export function BackupDialog({hasLibrary, onCloseLibrary, onOpen, busy}: Props) {
  const [account, setAccount] = useState<Backup>()
  const [wxid, setWxid] = useState('')
  const [picking, setPicking] = useState(false)
  const [error, setError] = useState('')
  const [partial, setPartial] = useState<PartialBackup>()

  async function choose() {
    setPicking(true)
    setPartial(undefined)
    setError('')
    try {
      const result = await call('choose_archive')
      if (result.cancelled) return
      setAccount(result.backups[0])
      setWxid(result.backups[0].wxid)
    } catch (reason) {
      setAccount(undefined)
      setError((reason as Error).message)
    } finally {
      setPicking(false)
    }
  }

  async function load() {
    if (!account) return
    setError('')
    try {
      setPartial(await onOpen(account.id, wxid, partial?.token) || undefined)
    } catch (reason) {
      setPartial(undefined)
      setError((reason as Error).message)
    }
  }

  return <>
    <DialogTitle className="text-lg font-semibold">打开备份</DialogTitle>
    <DialogDescription className="text-[13px] leading-relaxed">
      选择已解密的电脑微信 4.x 备份。Moect 会在本机只读打开。
    </DialogDescription>
    <div className="rounded-xl bg-primary/5 p-4 text-[13px] space-y-2 leading-relaxed">
      <p>选择包含 <b>session</b> 和 <b>message</b> 的文件夹。</p>
      <p>如果还带有 <b>msg</b> 媒体目录，请选择同时包含 db_storage 或 decrypted 和 msg 的上一级文件夹。</p>
    </div>
    <Button variant="outline" className="rounded-full self-start" onClick={choose} disabled={busy || picking}>
      <FolderOpen size={16} className="mr-2"/>{account ? '重新选择文件夹' : '选择备份文件夹'}
    </Button>
    {account && <div className="space-y-2 text-sm min-h-0 overflow-y-auto">
      <p className="break-words">{account.name}</p>
      <label className="block text-[13px]">本人 UID（选填，用于区分本人消息和朋友圈）
        <input className="settings-path w-full mt-2" placeholder="例如 wxid_…" value={wxid}
          onChange={e => {setPartial(undefined); setWxid(e.target.value)}} maxLength={192} disabled={busy || picking}/>
      </label>
    </div>}
    {partial && !error && <p role="status" className="text-sm text-amber-800 dark:text-amber-200">{partial.detail}</p>}
    {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
    <div className="flex justify-end gap-2">
      {hasLibrary && <Button variant="ghost" className="rounded-full mr-auto" onClick={onCloseLibrary} disabled={busy || picking}>
        <LogOut size={15} className="mr-2"/>关闭当前备份
      </Button>}
      <Button className="rounded-full" disabled={!account || busy || picking} onClick={load}>
        {busy ? '正在读取…' : partial ? '仅打开可用部分' : '打开会话'}
      </Button>
    </div>
  </>
}
