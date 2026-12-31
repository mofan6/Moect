"""Host-owned visual recipes. Plugin manifests never supply CSS or markup."""
from base64 import b64encode

# Unit tile, pen path, panel radius, button radius, message radius, sender corner,
# surface finish, direction of light. The two swatches come from the verified theme.
_STYLES = {
    'dawn': (88, 'M44 7v20m0 34v20M7 44h20m34 0h20M18 18l14 14m24 24 14 14M18 70l14-14m24-24 14-14M2 2h5M4 0v5',
             20, 24, 19, 5, 'foil', 135),
    'spring': (60, 'M0 30Q15 0 30 30T60 30M0 40Q15 10 30 40T60 40M0 50Q15 20 30 50T60 50M0 0H60M0 60H60',
               13, 10, 14, 3, 'frame', 120),
    'tide': (72, 'M0 12Q18-2 36 12T72 12M0 20Q18 6 36 20T72 20M0 48Q18 34 36 48T72 48M0 56Q18 42 36 56T72 56',
             26, 28, 23, 10, 'mist', 165),
}
_DEFAULTS = {'spark':'dawn', 'lantern':'spring', 'tide':'tide', 'orbit':'dawn'}
_PREVIEWS = {'preview-dino':'dawn','preview-meadow':'tide','preview-pig':'spring'}


# Silhouettes for the right side of the yearbook. One path is printed in two
# offset layers. The readable column stays clear at every aspect ratio.
_HORIZONS = {
    'dawn': 'M0 232H65V205H104V218H155V166H190V210H242V139H274V208H302V180H345V199H375V110H388L394 67L400 110H412V169H444V134H486V191H520V127H544V170H571V81H620V128H673V156H720V300H0Z',
    'spring': 'M0 260Q159 235 260 192Q279 215 322 207V180Q295 175 278 154Q314 169 356 123L360 98L364 123Q405 169 442 154Q425 175 398 180V210Q452 235 515 202V171Q481 161 468 136Q508 159 551 104L555 69L559 104Q609 159 645 136Q636 159 595 171V204Q658 208 720 157V300H0Z',
    'tide': 'M0 230C174 126 236 288 395 170S554 125 629 77Q667 46 720 69V300H0Z',
}
_SKY = {'dawn':'#404da4','spring':'#ba3045','tide':'#197aac'}


def _image(svg):
    return 'url("data:image/svg+xml;base64,'+b64encode(svg.encode()).decode()+'")'


def _horizon(name, detail):
    path = _HORIZONS[name]
    return _image(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 300" preserveAspectRatio="none">'
        f'<circle cx="516" cy="135" r="102" fill="{detail}" opacity=".13"/>'
        f'<circle cx="516" cy="135" r="118" stroke="{detail}" stroke-width="1.3" opacity=".45" fill="none"/>'
        f'<path d="{path}" fill="{detail}" opacity=".27"/>'
        f'<path d="{path}" transform="translate(110 43)" fill="{_SKY[name]}" opacity=".44"/></svg>')


def skin(scene, key):
    """Small, stable set of values shared by the desktop and both offline viewers."""
    name = key.removeprefix('plus-')
    name = _PREVIEWS.get(name,name)
    if name not in _STYLES:
        name = _DEFAULTS[scene.get('motif','spark')]
    size, path, panel, control, bubble, tip, finish, angle = _STYLES[name]
    pen = scene['ink']
    tile = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 {size} {size}">'
            f'<path d="{path}" fill="none" stroke="{pen}" stroke-width="1.45" stroke-opacity=".085" stroke-linecap="round"/></svg>')
    texture = _image(tile)
    edge = {
        'frame':'inset 0 0 0 3px var(--card), inset 0 0 0 4px var(--skin-line)',
        'mist':'inset 0 1px 0 #ffffff36,0 6px 14px -10px var(--skin-shade)',
        'foil':'inset 0 1px 0 var(--skin-line),inset 0 -1px 0 var(--skin-line)',
    }[finish]
    # All color-mix expressions use the palette of the current rendering target.
    return {
        'detail':pen, 'pattern':texture, 'horizon':_horizon(name,pen),
        'glyph':f'"{path}"', 'unit':str(size), 'panel':f'{panel}px', 'control':f'{control}px',
        'bubble':f'{bubble}px', 'tip':f'{tip}px', 'angle':f'{angle}deg', 'edge':edge,
        'wash':'color-mix(in srgb,var(--skin-detail) 9%,var(--card))',
        'tint':'color-mix(in srgb,var(--primary) 10%,var(--card))',
        'line':'color-mix(in srgb,var(--skin-detail) 31%,var(--border))',
        'shade':'color-mix(in srgb,var(--primary) 25%,transparent)',
        # A translucent finish remains stable while the control underneath changes state.
        'glaze':'linear-gradient(var(--skin-angle),transparent 22%,color-mix(in srgb,var(--skin-detail) 8%,transparent))',
        'press':'color-mix(in srgb,var(--primary) 17%,var(--card))',
        'label':'color-mix(in srgb,var(--primary) 68%,var(--foreground))',
        'action-hover':'color-mix(in srgb,var(--primary) 91%,var(--foreground))',
        'action-press':'color-mix(in srgb,var(--primary) 83%,var(--foreground))',
        'surface':'linear-gradient(var(--skin-angle),var(--card) 22%,var(--skin-wash))',
        'action':'linear-gradient(var(--skin-angle),var(--primary) 24%,color-mix(in srgb,var(--primary) 88%,var(--skin-detail)))',
        'sent':'linear-gradient(var(--skin-angle),color-mix(in srgb,var(--primary) 20%,var(--card)),color-mix(in srgb,var(--skin-detail) 16%,var(--skin-tint)))',
        'accent':'linear-gradient(105deg,var(--primary),var(--skin-detail))',
    }


ARCHIVE_CSS = """
@media screen {
  body {
    background-image:radial-gradient(ellipse at 0% 0%,var(--skin-tint),transparent 60%),
                     radial-gradient(ellipse at 100% 96%,var(--skin-wash),transparent 64%);
    background-attachment:fixed;
  }
  body > .archive-glass-bar:not(.is-collapsed), .has-sidebar body > header.archive-glass-bar:not(.is-collapsed) {
    border-color:var(--skin-line);
    background-image:var(--skin-pattern),linear-gradient(var(--skin-angle),var(--skin-wash),var(--card) 70%);
    background-size:auto,cover;
  }
  .has-sidebar body > header.archive-glass-bar:not(.is-collapsed) {
    border-radius:var(--skin-panel);
    box-shadow:var(--skin-edge),0 15px 36px -25px var(--skin-shade);
  }
  #header-content h1 {letter-spacing:-.02em;color:color-mix(in srgb,var(--primary) 38%,var(--foreground))}
  #header-content h1::before {
    content:"";display:inline-block;vertical-align:-.05em;margin-right:.48em;width:.23em;height:.9em;
    border-radius:var(--skin-tip);background:var(--skin-accent);
  }
  .archive-brand,.archive-selection,#selection {color:var(--primary);font-weight:600}
  .archive-glass-bar,moect-date-range {--pill-radius:var(--skin-control)}
  .archive-glass-bar :is(button:not([aria-current=page]),.download,input:not([type=checkbox]),select),
  main :is(button.expand,.attachment:not(img,video,audio)),.archive-glass-bar moect-date-range::part(trigger) {
    border-color:var(--skin-line);border-radius:var(--skin-control);
    background:var(--skin-glaze) var(--card);color:var(--foreground);
  }
  .archive-glass-bar :is(button,.download:only-child):hover:not(:disabled):not([aria-current=page]),
  #archive-pagination.archive-glass-bar button:hover:not(:disabled):not([aria-current=page]),
  .archive-glass-bar moect-date-range:not([disabled])::part(trigger):hover {
    background:var(--skin-glaze) var(--skin-tint);border-color:var(--primary);color:var(--skin-label)
  }
  .archive-glass-bar :is(button,.download:only-child):active:not(:disabled):not([aria-current=page]),
  #archive-pagination.archive-glass-bar button:active:not(:disabled):not([aria-current=page]),
  .archive-glass-bar moect-date-range:not([disabled])::part(trigger):active {
    background:var(--skin-glaze) var(--skin-press)
  }
  /* Only the active page is filled. Prev/next are symmetric navigation controls. */
  #archive-pagination.archive-glass-bar button[aria-current=page],
  .archive-glass-bar #go:enabled,.archive-glass-bar .download:not(:only-child) {
    background:var(--skin-glaze) var(--primary);color:var(--primary-foreground);border-color:transparent;
    box-shadow:0 4px 9px -5px var(--skin-shade)
  }
  .archive-glass-bar #go:enabled:hover,.archive-glass-bar .download:not(:only-child):hover {
    background:var(--skin-glaze) var(--skin-action-hover);color:var(--primary-foreground)
  }
  .archive-glass-bar #go:enabled:active,.archive-glass-bar .download:not(:only-child):active {
    background:var(--skin-glaze) var(--skin-action-press);color:var(--primary-foreground)
  }
  .archive-glass-bar moect-date-range::part(panel) {border-color:var(--skin-line);background-image:var(--skin-surface)}
  .has-sidebar body>#messages:not(:empty) {
    border-radius:var(--skin-panel);border-color:var(--skin-line);
    background:linear-gradient(var(--skin-angle),var(--background) 25%,var(--skin-wash) 125%);
  }
  main .avatar,main .person-avatar {box-shadow:0 0 0 2px var(--card),0 0 0 3px var(--skin-line)}
  #messages .by {color:color-mix(in srgb,var(--primary) 30%,var(--muted-foreground))}
  #messages .bubble:not(.has-card) {
    border-radius:var(--skin-tip) var(--skin-bubble) var(--skin-bubble);
    background:var(--skin-surface);border-color:var(--skin-line);
    box-shadow:var(--skin-edge),0 3px 10px -8px var(--skin-shade);
  }
  #messages .me .bubble:not(.has-card) {
    border-radius:var(--skin-bubble) var(--skin-tip) var(--skin-bubble) var(--skin-bubble);
    background:var(--skin-sent);border-color:color-mix(in srgb,var(--primary) 30%,var(--border));
  }
  #messages .quote,main .nested-flow {
    border-left:3px solid var(--skin-detail);background:color-mix(in srgb,var(--card) 76%,transparent);
    border-radius:var(--skin-tip) var(--skin-control) var(--skin-control) var(--skin-tip)
  }
  #messages .wx-card,main .archive-entry,main .card:not(.wx-transfer) {
    border-color:var(--skin-line);border-radius:var(--skin-panel);
    background:var(--skin-surface);box-shadow:var(--skin-edge);
  }
  #messages .me .wx-card {background:var(--skin-sent)}
  #messages .system-text,main .category,main .tag {
    padding:4px 12px;border-radius:var(--skin-control);background:var(--skin-tint);color:var(--primary)
  }
  main :is(.social,.voice-caption,.transcript,.intro) {background:var(--skin-tint);border-radius:var(--skin-bubble)}
  main :is(.post-header,.card-meta,.wx-card-footer,.card-footer) {border-color:var(--skin-line);color:var(--primary)}
  main :is(.post-author,.comment-by,.block-title,.sender,.name,.wx-card-title) {color:color-mix(in srgb,var(--primary) 54%,var(--foreground))}
  main .sticker.archive-entry {background-image:var(--skin-pattern),var(--skin-surface)}
  main :is(.photo,.photo-link,.gallery img,.wx-card-thumb,.attachment:is(img,video)) {border-radius:var(--skin-control)}
  body > ul li {border-color:var(--skin-line);border-radius:var(--skin-panel);background:var(--skin-surface)}
}
"""
