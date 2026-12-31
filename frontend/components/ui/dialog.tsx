"use client"

import * as React from "react"
import * as DialogPrimitive from "@radix-ui/react-dialog"
import { ArrowLeft } from "lucide-react"
import { cn } from "@/lib/utils"
import { WindowControls, WindowDragRegion } from "@/components/ui/window-controls"

export const Dialog = DialogPrimitive.Root
export const DialogTrigger = DialogPrimitive.Trigger
export const DialogClose = DialogPrimitive.Close

const DialogPortal = DialogPrimitive.Portal

export type DialogTriggerShape = {
  width: number
  height: number
}

export function useDialogTriggerShape() {
  const [triggerShape, setTriggerShape] = React.useState<DialogTriggerShape>()
  const recordTriggerShape = React.useCallback((event?: React.SyntheticEvent<HTMLElement>) => {
    if (!event) {
      setTriggerShape(undefined)
      return
    }
    const trigger = event.currentTarget
    const { width, height } = trigger.getBoundingClientRect()
    setTriggerShape({
      width: Math.max(1, width),
      height: Math.max(1, height),
    })
  }, [])
  return [triggerShape, recordTriggerShape] as const
}

// Paint the blur and moving glass once over the loaded page. A real dialog
// always takes priority, including when opened during the first paint.
export function warmDialogLayers() {
  const sample = document.getElementById("dialog-warmup")
  if (!sample) return
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return sample.remove()
  // Let the main window paint first. Never wait for frames on a user click.
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (!sample.isConnected) return
    sample.hidden = false
    window.setTimeout(() => sample.remove(), 200)
  }))
}

function stopWarmup(overlay: HTMLDivElement | null) {
  if (overlay) document.getElementById("dialog-warmup")?.remove()
}

const DialogOverlay = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Overlay>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Overlay> & { frosted?: boolean }
>(({ className, frosted = false, ...props }, ref) => (
  <DialogPrimitive.Overlay
    ref={ref}
    data-moect-window-overlay=""
    className={cn(
      "fixed inset-0 z-[100]",
      frosted ? "frosted-dialog-overlay" : "bg-black/25 dark:bg-black/50",
      className
    )}
    {...props}
  />
))
DialogOverlay.displayName = DialogPrimitive.Overlay.displayName

type DialogContentProps = React.ComponentPropsWithoutRef<typeof DialogPrimitive.Content> & {
  triggerShape?: DialogTriggerShape
  scrollAreaClassName?: string
  workspace?: boolean
  nested?: boolean
  frosted?: boolean
}

/** Toast 叠在 Dialog 之上且可点；点 toast 时不能当成 Dialog「点外部」关闭。 */
function isInsideQceToaster(target: EventTarget | null): boolean {
  return target instanceof Element && Boolean(target.closest("[data-qce-toaster]"))
}

export const DialogContent = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Content>,
  DialogContentProps
>(
  (
    {
      className,
      children,
      triggerShape,
      style,
      scrollAreaClassName,
      workspace = false,
      nested = false,
      frosted = false,
      onEscapeKeyDown,
      onInteractOutside,
      onPointerDownOutside,
      ...props
    },
    ref
  ) => (
    <DialogPortal>
      <DialogOverlay ref={stopWarmup} frosted={frosted}
        className={cn("moect-centered-overlay", nested ? "z-[102]" : frosted && "moect-page-blur")} />
      <DialogPrimitive.Content
        ref={ref}
        data-dialog-trigger-shape={triggerShape ? "" : undefined}
        style={triggerShape ? {
          ...style,
          "--dialog-trigger-width": `${triggerShape.width}px`,
          "--dialog-trigger-height": `${triggerShape.height}px`,
        } as React.CSSProperties : style}
        className={cn(
          "moect-centered-dialog fixed outline-none",
          nested ? "z-[103]" : "z-[101]",
          workspace
            ? "moect-workspace-dialog inset-4 flex flex-col rounded-2xl"
            : "moect-dialog-reveal inset-0 m-auto h-fit w-full max-w-lg rounded-xl",
          className
        )}
        onEscapeKeyDown={(event) => {
          // Radix can move focus into the child before handing it the Escape listener.
          if (workspace && event.target instanceof HTMLButtonElement && event.target.hasAttribute("data-nested-close")) {
            event.preventDefault()
            event.target.click()
            return
          }
          // Native dialogs inside this modal handle Escape in their own top layer.
          if (event.composedPath().some(target => target instanceof HTMLDialogElement && target.open)) event.preventDefault()
          onEscapeKeyDown?.(event)
        }}
        onOpenAutoFocus={workspace ? event => {
          if (event.currentTarget instanceof HTMLElement) {
            event.preventDefault()
            event.currentTarget.focus({preventScroll: true})
          }
        } : undefined}
        onPointerDownOutside={(event) => {
          if (isInsideQceToaster(event.target)) {
            event.preventDefault()
          }
          onPointerDownOutside?.(event)
        }}
        onInteractOutside={(event) => {
          if (isInsideQceToaster(event.target)) {
            event.preventDefault()
          }
          onInteractOutside?.(event)
        }}
        {...props}
      >
        <span aria-hidden="true" className="moect-dialog-frame">
          <span className={cn(
            "moect-dialog-surface",
            frosted ? "frosted-surface frosted-dialog" : "bg-card shadow-[0_8px_30px_rgba(0,0,0,0.08)]",
          )} />
        </span>
        {workspace ? (
          <div className="moect-dialog-reveal flex min-h-0 flex-1 flex-col">{children}</div>
        ) : scrollAreaClassName ? (
          <div className={cn("relative max-h-[inherit] overflow-y-auto rounded-[inherit]", scrollAreaClassName)}>{children}</div>
        ) : children}
      </DialogPrimitive.Content>
    </DialogPortal>
  )
)
DialogContent.displayName = DialogPrimitive.Content.displayName

// Both Back and the workspace close button follow the same dialog lifecycle.
export function WorkspaceTitlebar({children, backLabel, className}: {
  children: React.ReactNode
  backLabel?: string
  className?: string
}) {
  return (
    <header className={cn("moect-workspace-titlebar flex h-[68px] shrink-0 items-center gap-3 pl-6 pr-4", className)}>
      {backLabel && (
        <DialogClose aria-label={backLabel} title={backLabel}
          className="-ml-2 flex size-8 shrink-0 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-accent hover:text-foreground">
          <ArrowLeft className="size-4" />
        </DialogClose>
      )}
      {children}
      <WindowDragRegion className="min-w-8" />
      <WindowControls dialog />
    </header>
  )
}

export const DialogTitle = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Title>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Title>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Title
    ref={ref}
    className={cn("text-[15px] font-semibold text-foreground", className)}
    {...props}
  />
))
DialogTitle.displayName = DialogPrimitive.Title.displayName

export const DialogDescription = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Description>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Description>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Description
    ref={ref}
    className={cn("text-[13px] text-muted-foreground mt-1", className)}
    {...props}
  />
))
DialogDescription.displayName = DialogPrimitive.Description.displayName
