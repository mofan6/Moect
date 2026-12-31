import { useEffect, useRef, useState } from "react";
import { call, isMac } from "./native";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTitle, DialogDescription, useDialogTriggerShape } from "@/components/ui/dialog";
import { formatBytes } from "./formatBytes";
import {Database, Trash2} from 'lucide-react';

const STORAGE_LIMITS = [1, 3, 5, 10, 20, 0];

export function RestoreCacheButton({disabled,onConfirm}: {disabled:boolean; onConfirm:()=>Promise<void>}) {
  const [open,setOpen] = useState(false);
  const [shape,recordShape] = useDialogTriggerShape();
  return <>
    <Button variant="outline" className="rounded-full" disabled={disabled}
      onClick={event=>{recordShape(event);setOpen(true)}}>恢复默认缓存位置</Button>
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent frosted triggerShape={shape} className="w-[calc(100%_-_2rem)] max-w-md p-6">
        <div className="space-y-2">
          <DialogTitle>恢复默认缓存位置</DialogTitle>
          <DialogDescription className="text-sm leading-relaxed">
            将断开当前归档，恢复本机默认缓存位置。原缓存和已导出的文件会保留。完成后请{!isMac&&'重新连接微信，或'}重新打开本地备份。
          </DialogDescription>
        </div>
        <div className="mt-6 flex flex-wrap justify-end gap-2">
          <Button variant="ghost" className="rounded-full" onClick={()=>setOpen(false)}>取消</Button>
          <Button className="rounded-full" disabled={disabled} onClick={()=>{setOpen(false);void onConfirm()}}>恢复默认位置</Button>
        </div>
      </DialogContent>
    </Dialog>
  </>;
}

export function StoragePage({
  state,
  onChanged,
  onError,
}: {
  state: any;
  onChanged: () => Promise<any>;
  onError: (error: any) => void;
}) {
  const [data, setData] = useState<any>(null),
    [busy, setBusy] = useState(false),
    [confirm, setConfirm] = useState(false);
  const [storageJob, setStorageJob] = useState("");
  const [cleanupTriggerShape, recordCleanupTriggerShape] = useDialogTriggerShape();
  const [hidingHelp, setHidingHelp] = useState(false);
  const hideLimitHelp = async () => {
    setHidingHelp(true);
    try {
      await call('settings', {storage_limit_help_hidden: true});
      await onChanged();
    } catch (error) {
      onError(error);
    } finally {
      setHidingHelp(false);
    }
  };
  const [limit, setLimit] = useState(state.storage_limit_gb ?? 0);
  const pendingLimit = useRef<number | null>(null);
  const savedLimit = useRef(state.storage_limit_gb ?? 0);
  useEffect(() => {
    savedLimit.current = state.storage_limit_gb ?? 0;
    if (pendingLimit.current === null) setLimit(savedLimit.current);
  }, [state.storage_limit_gb]);
  const changeLimit = async (index: number) => {
    const saving = pendingLimit.current !== null;
    pendingLimit.current = STORAGE_LIMITS[index];
    setLimit(pendingLimit.current);
    if (saving) return;
    // While a disk write is in flight only the final slider position matters.
    while (pendingLimit.current !== null) {
      const value = pendingLimit.current;
      try {
        savedLimit.current = (await call('settings', {storage_limit_gb: value})).storage_limit_gb;
      } catch (error) {
        onError(error);
      }
      if (pendingLimit.current === value) pendingLimit.current = null;
    }
    setLimit(savedLimit.current);
    await onChanged();
  };
  const loadSequence = useRef(0);
  const load = () => {
    const sequence = ++loadSequence.current;
    setBusy(true);
    return call("storage_info")
      .then(async (result) => {
        if (sequence !== loadSequence.current) return;
        setData(result);
        if ((result.warning || "") !== (state.storage_warning || "")) await onChanged();
      })
      .catch((error) => { if (sequence === loadSequence.current) onError(error); })
      .finally(() => { if (sequence === loadSequence.current) setBusy(false); });
  };
  // A quick cleanup can start and finish between two state polls.
  const latestStorage = state.tasks?.find((task: any) =>
    task.kind === "storage_cleanup" || task.kind === "storage_migrate",
  );
  useEffect(() => {
    if (state.storage_busy) setBusy(false);
    else load();
    return () => { loadSequence.current += 1; };
  }, [state.storage_dir, state.storage_busy, state.storage_warning, latestStorage?.id]);
  const active = state.tasks?.some((task: any) =>
    ["queued", "running"].includes(task.status),
  );
  const storageResult = latestStorage?.id === storageJob ? latestStorage : undefined;
  const act = async (action: string) => {
    setConfirm(false);
    setBusy(true);
    try {
      const result = await call(action);
      if (result.job) setStorageJob(result.job);
      if (!result.cancelled) await onChanged();
    } catch (error) {
      onError(error);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="settings-card space-y-4">
      <header className="settings-card-heading"><h3><Database/>缓存与存储</h3></header>
      {state.storage_warning ? (
        <div role="alert" className="space-y-1 rounded-xl bg-muted/30 p-4 text-xs">
          <p className="text-amber-700 dark:text-amber-300">{state.storage_warning}</p>
          {data?.unavailable_path && <p className="break-all text-muted-foreground">{data.unavailable_path}</p>}
        </div>
      ) : <div className="storage-summary grid gap-3 rounded-xl bg-muted/30 p-4 text-xs">
        <div>
          缓存总占用{" "}
          <strong className="block mt-1 text-lg font-medium">
            {data ? formatBytes(data.bytes) : "正在统计…"}
          </strong>
        </div>
        <div className="space-y-1 text-muted-foreground">
          {data?.roots?.map((root: any) => (
            <div key={root.path}>
              <span>
                {root.current ? "当前位置" : "旧位置剩余缓存"}{" "}
                {formatBytes(root.bytes)}
              </span>
              <div className="break-all text-[11px]">{root.path}</div><p className="text-[11px]">快照 {formatBytes(root.categories?.archives||0)} · 媒体缓存 {formatBytes(root.categories?.["media-cache"]||0)} · 头像 {formatBytes(root.categories?.["avatar-cache"]||0)} · 预览 {formatBytes(root.categories?.previews||0)}{root.categories?.["mcp-cache"] > 0 && <> · MCP 索引与查询 {formatBytes(root.categories["mcp-cache"])}</>}{root.categories?.["transcript-cache"] > 0 && <> · 语音转写 {formatBytes(root.categories["transcript-cache"])}</>}</p>
            </div>
          ))}
        </div>
      </div>}
      {data?.plugin_download_bytes>0&&<p className="text-xs text-muted-foreground">
        另有插件下载暂存 {formatBytes(data.plugin_download_bytes)}。清理后需重新下载，正在安装的插件不受影响。
      </p>}
      {!state.storage_warning && data?.incomplete && <p className="text-xs text-amber-700 dark:text-amber-300">部分缓存暂时无法统计，合计仅包含已读取的文件。</p>}
      <div className="storage-limit space-y-3">
        <div className="flex items-center justify-between gap-3 text-sm">
          <label htmlFor="storage-limit">缓存占用上限</label>
          <span className="text-primary">{limit ? `${limit} GB` : '不限制'}</span>
        </div>
        <input id="storage-limit" type="range" min="0" max="5" step="1" list="storage-limit-steps"
          value={Math.max(0, STORAGE_LIMITS.indexOf(limit))}
          aria-valuetext={limit ? `${limit} GB` : '不限制'}
          disabled={state.storage_busy} onChange={event => changeLimit(Number(event.target.value))}/>
        <datalist id="storage-limit-steps">{STORAGE_LIMITS.map((_, index) => <option key={index} value={index}/>)}</datalist>
        <div className="storage-limit-labels" aria-hidden="true">
          {STORAGE_LIMITS.map(value => <span key={value}>{value ? `${value} GB` : '不限制'}</span>)}
        </div>
        {!state.storage_limit_help_hidden && <div className="flex items-start gap-2">
          <p className="min-w-0 flex-1 text-xs leading-relaxed text-muted-foreground">下次启动 10 秒后检查，超限时从最旧的过期快照与缓存开始清理。当前使用的快照、读取凭据和导出文件会保留，实际占用可能仍超过上限；正在处理任务时会延后检查。</p>
          <Button variant="ghost" size="icon" className="h-6 w-6 shrink-0 rounded-md text-muted-foreground hover:text-primary"
            title="不再显示此说明" aria-label="不再显示此说明" disabled={hidingHelp} onClick={hideLimitHelp}>
            <Trash2 className="h-3.5 w-3.5"/>
          </Button>
        </div>}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button
          variant="outline"
          className="rounded-full"
          disabled={busy || active || state.storage_busy || !!state.storage_warning}
          onClick={() => act("choose_cache")}
        >
          更改缓存位置
        </Button>
        <Button
          variant="outline"
          className="rounded-full"
          disabled={busy || active || state.storage_busy || !!state.storage_warning}
          onClick={event => { recordCleanupTriggerShape(event); setConfirm(true); }}
        >
          清理过期快照与缓存
        </Button>
        {(state.storage_warning || data?.incomplete) && (
          <Button variant="outline" className="rounded-full" disabled={busy || state.storage_busy} onClick={load}>
            {busy ? "正在检查…" : "重新检查缓存"}
          </Button>
        )}
        {state.storage_warning && <RestoreCacheButton disabled={busy||active||state.storage_busy}
          onConfirm={()=>act('storage_reset')}/>}
      </div>
      {(state.storage_busy || storageResult?.detail) && (
        <p role="status" className={storageResult?.status === "failed" && !state.storage_busy ? "text-xs text-red-600 dark:text-red-400" : "text-xs text-primary"}>
          {state.storage_busy ? "正在处理存储任务，可在任务页面查看进度。" : storageResult.detail}
        </p>
      )}
      <Dialog open={confirm} onOpenChange={setConfirm}>
        <DialogContent frosted triggerShape={cleanupTriggerShape} className="w-[calc(100%_-_2rem)] max-w-md p-6">
          <div className="space-y-2">
            <DialogTitle>清理过期缓存</DialogTitle>
            <DialogDescription className="text-sm leading-relaxed">
              将清理过期快照、MCP 索引与查询缓存、语音转写缓存等可重新生成的数据，以及旧位置中已确认迁移的副本。未完成的插件下载也会清理，正在安装的除外。当前快照、导出文件、已安装的插件和授权都会保留。
            </DialogDescription>
          </div>
          <div className="mt-6 flex flex-wrap justify-end gap-2">
            <Button variant="ghost" className="rounded-full" onClick={() => setConfirm(false)}>
              取消
            </Button>
            <Button className="rounded-full" onClick={() => act("storage_cleanup")}>开始清理</Button>
          </div>
        </DialogContent>
      </Dialog>
    </section>
  );
}
