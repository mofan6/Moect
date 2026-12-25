"""AppKit cover displayed while the first WKWebView frame is prepared."""
from threading import Event
from time import monotonic

from .startup_cards import CARD_OFFSETS, StartupProgress, card_images, startup_payload


def install_cover(window, palette, ui):
    """Runs in pywebview's synchronous before_show event on the main thread."""
    import AppKit as ns
    from Foundation import NSData, NSRunLoop, NSRunLoopCommonModes, NSTimer
    from webview.platforms.cocoa import BrowserView

    host = window.native.contentView()
    bounds = host.bounds()
    stretch = ns.NSViewWidthSizable | ns.NSViewHeightSizable
    cover = ns.NSView.alloc().initWithFrame_(bounds)
    cover.setAutoresizingMask_(stretch)
    cover.setWantsLayer_(True)

    def box(parent, rect, color, radius=0):
        view = ns.NSBox.alloc().initWithFrame_(rect)
        view.setBoxType_(ns.NSBoxCustom)
        view.setBorderType_(ns.NSNoBorder)
        view.setTitlePosition_(ns.NSNoTitle)
        view.setTransparent_(False)
        view.setFillColor_(BrowserView.nscolor_from_hex(palette[color]))
        view.setCornerRadius_(radius)
        parent.addSubview_(view)
        return view

    box(cover, bounds, 'background').setAutoresizingMask_(stretch)
    # Use a centred group so resizing the window never moves cards relative to one another.
    cx, cy = 280, 168
    group = ns.NSView.alloc().initWithFrame_(ns.NSMakeRect(
        bounds.size.width/2-cx, bounds.size.height/2-cy, 2*cx, 2*cy))
    group.setAutoresizingMask_(ns.NSViewMinXMargin | ns.NSViewMaxXMargin |
                               ns.NSViewMinYMargin | ns.NSViewMaxYMargin)
    cover.addSubview_(group)
    layers = card_images(ui, palette)
    for png, (dx, dy) in zip(layers, CARD_OFFSETS):
        image = ns.NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(png, len(png)))
        image.setSize_(ns.NSMakeSize(384, 304))
        # Positive Y points upwards in AppKit.
        rect = ns.NSMakeRect(cx+dx-192, cy-dy-152, 384, 304)
        card = ns.NSImageView.alloc().initWithFrame_(rect)
        card.setImage_(image)
        group.addSubview_(card)
    reduced = ns.NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion()
    progress = StartupProgress()
    amount = progress.value()
    box(group, ns.NSMakeRect(cx-112, cy-154, 224, 5), 'border', 2.5)
    bar = box(group, ns.NSMakeRect(cx-112, cy-154, 224*amount, 5), 'primary', 2.5)

    # pywebview 6.1 replaces the entire content view at navigation completion
    # unless WKWebView already has a window. Keep it live below the cover.
    web = BrowserView.instances[window.uid].webview
    web.setFrame_(bounds)
    web.setAutoresizingMask_(stretch)
    host.addSubview_(web)
    window.native.makeFirstResponder_(web)
    started, ready, removed = monotonic(), Event(), Event()

    def release():
        nonlocal layers
        layers = None
        removed.set()

    window.events.closed += release

    def tick(timer):
        nonlocal amount
        # Leave the full bar up through the next display tick before handing off.
        if (removed.is_set() or monotonic()-started >= 8 or amount >= 1 or
                (ready.is_set() and (reduced or not window.native.isVisible() or window.native.isMiniaturized()))):
            timer.invalidate()
            cover.removeFromSuperview()
            release()
        elif not reduced:
            if ready.is_set():
                ready.clear()
                progress.finish()
            amount = progress.value()
            bar.setFrameSize_(ns.NSMakeSize(224*amount, 5))

    timer = NSTimer.timerWithTimeInterval_repeats_block_(1/60, True, tick)
    NSRunLoop.mainRunLoop().addTimer_forMode_(timer, NSRunLoopCommonModes)
    host.addSubview_(cover)

    def startup(action):
        # JS callbacks run on workers. Hand off the original PNGs, never native objects.
        if action == 'window_startup':
            snapshot = layers
            return startup_payload(snapshot) if snapshot else None
        ready.set()
        removed.wait(.7)
        return True

    return startup
