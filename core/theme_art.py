"""Safe theme graphics. Packages contain path data or a signed PNG, never scripts or CSS."""
import base64
import hashlib
import re
from .paths import is_link

COLOR = re.compile(r'#[a-fA-F0-9]{6}')
MOTIFS = ('spark','lantern','tide','orbit')


# Curves are owned by the app. Recipes can select a cue for a group of paths,
# never supply CSS, URLs, timers or event handlers. Only used cues are emitted.
MOTIONS = {
    'lift': (4, '0%,100%{transform:translateY(3px) rotate(-2deg)}50%{transform:translateY(-9px) rotate(2deg)}'),
    'breathe': (3.1, '0%,100%{transform:rotate(-1.5deg)}50%{transform:translateY(-3px) rotate(1.5deg)}'),
    'glint': (2.5, '0%,100%{opacity:.25}52%{opacity:1}'),
    'laugh': (5.6, '0%,30%,83%,100%{transform:none}18%{transform:rotate(-3deg)}'
              '39%,52%,65%{transform:scale(1.045,.91) rotate(2deg)}'
              '45%,58%,71%{transform:scale(.965,1.04) rotate(-3deg)}'),
    'hop': (5.6, '0%,30%,83%,100%{transform:none}18%{transform:translate(5px,1px) rotate(6deg)}'
            '39%,52%,65%{transform:translate(-6px,10px) scale(1.06,.91)}'
            '45%,58%,71%{transform:translate(7px,-13px) rotate(13deg)}76%{transform:translate(3px,-6px)}'),
    'puff': (5.6, '0%,30%,85%,100%{opacity:0;transform:scale(.65)}'
             '39%,52%,65%{opacity:.9;transform:scale(.94)}45%,58%,71%{opacity:1;transform:scale(1.06)}'),
    'zip': (6.4, '0%,25%,100%{transform:none}30%{transform:translateX(-13px) rotate(-5deg)}'
            '45%,46%{transform:translateX(320px) rotate(9deg);opacity:1}'
            '47%{transform:translateX(320px);opacity:0}48%{transform:translateX(-310px);opacity:0}'
            '49%{transform:translateX(-310px);opacity:1}68%{transform:translateX(10px) rotate(4deg)}'
            '74%{transform:translateX(-4px) rotate(-2deg)}80%{transform:none}'),
    'steam': (6.4, '0%,26%,72%,100%{opacity:0;transform:translateX(25px)}'
              '32%,55%{opacity:1;transform:translateX(0)}65%{opacity:.3;transform:translateX(-22px)}'),
    'tick': (6.4, '0%,24%,82%,100%{transform:none}27%,34%,41%,48%,55%,62%{transform:rotate(10deg)}'
             '30%,37%,44%,51%,58%,65%{transform:rotate(-10deg)}'),
    'cast': (5.8, '0%,18%,50%,100%{transform:none}25%{transform:rotate(-21deg)}'
             '30%{transform:rotate(14deg)}36%{transform:rotate(-8deg)}42%{transform:rotate(5deg)}'),
    'vanish': (5.8, '0%,28%,83%,100%{transform:none;opacity:1}35%{transform:scale(1.08) rotate(-7deg)}'
               '43%,62%{transform:translate(0,-27px) scale(0) rotate(80deg);opacity:0}'
               '71%{transform:scale(1.09) rotate(-8deg);opacity:1}76%{transform:scale(.95) rotate(4deg)}'),
    'burst': (5.8, '0%,25%,70%,100%{opacity:0;transform:scale(.6)}36%{opacity:1;transform:scale(.94)}'
              '48%{opacity:.7;transform:scale(1.11)}58%{opacity:0;transform:scale(1.2)}'),
    'flip': (4.8, '0%,22%,64%,100%{transform:none}27%{transform:scale(1.035,.86) translateY(5px)}'
             '36%{transform:translate(-7px,-32px) scale(.82) rotate(-10deg)}44%{transform:translate(6px,-26px) scale(.87) rotate(6deg)}'
             '51%{transform:scale(1.09,.84) translateY(9px)}56%{transform:scale(.98,1.025) rotate(-2deg)}'),
    'toss': (4.8, '0%,20%,62%,100%{transform:none}27%,52%{transform:rotate(5deg) translateY(5px)}'
             '34%{transform:rotate(-6deg) translateY(-11px)}45%{transform:rotate(-2deg) translateY(-2px)}'
             '57%{transform:translateY(-3px)}'),
    'sizzle': (4.8, '0%,23%,64%,100%{transform:scale(.8);opacity:0}35%,53%{transform:scale(1.08);opacity:1}'
               '44%{transform:scale(1);opacity:.55}'),
}


def motion_style(cues):
    if not cues:
        return ''
    styles=['<style>@media (prefers-reduced-motion:no-preference){g{transform-box:fill-box;transform-origin:center bottom}']
    for name in sorted(cues):
        duration,curve=MOTIONS[name]
        styles.append(f'.{name}{{animation:{name} {duration}s ease-in-out infinite}}@keyframes {name}{{{curve}}}')
    return ''.join(styles)+'}</style>'


def svg_image(svg):
    return 'data:image/svg+xml;base64,'+base64.b64encode(svg.encode()).decode()


class Scene(dict):
    """PNG data is excluded from state polling, task history, manifests and recovery files."""
    sticker = None
    quips = ()

    def attach(self, root, entry):
        from .plugin_access import _read
        size,sha=entry
        path=root/'sticker.png'
        if is_link(root):
            raise ValueError('主题插画路径不可用。')
        raw=_read(path, size)
        if (len(raw)!=size or hashlib.sha256(raw).hexdigest()!=sha or raw[:8]!=b'\x89PNG\r\n\x1a\n'
                or any(not 1<=int.from_bytes(raw[i:i+4],'big')<=2048 for i in (16,20))):
            raise ValueError('主题插画无效。')
        self.sticker=raw

    def picture(self, mode):
        if self.sticker:
            return 'data:image/png;base64,'+base64.b64encode(self.sticker).decode()
        return self[mode]


def artwork(recipe,colors):
    if not isinstance(recipe,dict) or not isinstance(colors,list) or len(colors)!=2:
        return None
    paths=recipe.get('art')
    ink=recipe.get('ink')
    radius=recipe.get('radius')
    extra=recipe.get('pigments',[])
    motif=recipe.get('motif')
    quips=recipe.get('quips',[])
    if (not isinstance(quips,list) or len(quips)>5 or
            any(not isinstance(line,str) or not line.isprintable() or not 1<=len(line)<=13 for line in quips)):
        return None
    if (type(radius) is not int or not 4<=radius<=30 or motif not in MOTIFS
            or not isinstance(extra,list) or len(extra)>14
            or not all(isinstance(c,str) and COLOR.fullmatch(c) for c in [ink,*colors,*extra])
            or not isinstance(paths,list) or not 1<=len(paths)<=150):
        return None
    for value in paths:
        if not isinstance(value,list) or len(value) not in (3,4):
            return None
        d,width,index,*track=value
        if track and (not extra or not isinstance(track[0],str) or track[0] not in MOTIONS):
            return None
        if (not isinstance(d,str) or not re.fullmatch(r'[MmLlHhVvCcSsQqTtAaZz0-9 .,-]{2,320}',d)
                or type(width) not in (int,float) or not 0<=width<=8 or type(index) is not int
                or not 0<=index<2+len(extra)):
            return None
    images=[]
    for primary in colors:
        svg=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180" stroke-linecap="round" stroke-linejoin="round">']
        palette=[primary,ink,*extra]
        group=''
        svg.append(motion_style({v[3] for v in paths if len(v)==4}))
        for d,width,index,*track in paths:
            tag=track[0] if track else ''
            if tag!=group:
                if group:svg.append('</g>')
                if tag:svg.append(f'<g class="{tag}">')
                group=tag
            paint=f'stroke="{palette[index]}" stroke-width="{width}" fill="none"' if width else f'fill="{palette[index]}"'
            svg.append(f'<path d="{d}" {paint}/>')
        if group:svg.append('</g>')
        svg.append('</svg>')
        images.append(svg_image(''.join(svg)))
    scene=Scene(light=images[0],dark=images[1],radius=radius,ink=ink,motif=motif,illustrated=bool(extra))
    scene.quips=tuple(quips)
    return scene


def valid_scene(scene):
    if not isinstance(scene,dict) or scene.get('motif','spark') not in MOTIFS:
        return False
    if type(scene.get('radius')) is not int or not 4<=scene['radius']<=30:
        return False
    if not isinstance(scene.get('ink'),str) or not COLOR.fullmatch(scene['ink']):
        return False
    return all(isinstance(scene.get(k),str) and re.fullmatch(r'data:image/svg\+xml;base64,[A-Za-z0-9+/=]{1,64000}',scene[k])
               for k in ('light','dark'))


def atmosphere(scene):
    """Only particles move. The application owns timing, shapes and reduced-motion behavior."""
    motif=scene.get('motif','spark')
    ink=scene['ink']
    if motif=='tide':
        motion='0%{opacity:0;transform:translate(0,55px)}30%{opacity:.85;transform:translate(5px,12px)}75%{opacity:.63;transform:translate(-6px,-22px)}100%{opacity:0;transform:translate(1px,-69px)}'
    elif motif=='orbit':
        motion='0%,62%{opacity:0;transform:translate(44px,-31px)}66%{opacity:.96}88%,100%{opacity:0;transform:translate(-54px,38px)}'
    elif motif=='lantern':
        motion='0%{opacity:0;transform:translate(0,-60px) rotate(-15deg)}40%{opacity:.88;transform:translate(9px,-7px) rotate(55deg)}100%{opacity:0;transform:translate(-4px,69px) rotate(165deg)}'
    else:
        motion='0%,52%{opacity:0;transform:scale(.2)}59%{opacity:.95}74%{opacity:.6;transform:scale(1.15)}88%,100%{opacity:0;transform:scale(1.35)}'
    svg=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180" fill="'+ink+'">',
         '<style>g{opacity:.6} @media (prefers-reduced-motion:no-preference){g{transform-box:fill-box;transform-origin:center;animation:drift 5s ease-in-out infinite}}@keyframes drift{'+motion+'}</style>']
    points=[(36,48),(281,88),(68,126),(246,27),(292,45),(22,99),(260,143),(110,24)]
    for i,(x,y) in enumerate(points):
        r=(4,8,4,5,7)[i%5]
        svg.append(f'<g style="animation-delay:-{i*.81:.2f}s;animation-duration:{3.9+i*.36:.2f}s">')
        if motif=='tide':
            svg.append(f'<circle cx="{x}" cy="{y}" r="{r}" stroke="{ink}" stroke-width="1.7" fill="none"/><circle cx="{x-2}" cy="{y-2}" r="1.4"/>')
        elif motif=='orbit':
            svg.append(f'<path d="M{x} {y}l37 -24 -34 27Z"/><circle cx="{x}" cy="{y}" r="2.2"/>')
        elif motif=='lantern':
            svg.append(f'<path d="M{x} {y}q-9 -9 0 -14q10 8 0 14"/>')
        elif i<4:
            svg.append(f'<circle cx="{x}" cy="{y}" r="14" fill="none" stroke="{ink}" stroke-width="9" stroke-dasharray="2.2 6.6"/>')
        else:
            svg.append(f'<path d="M{x} {y-8}q1 7 8 8q-7 1 -8 8q-1 -7 -8 -8q7 -1 8 -8"/>')
        svg.append('</g>')
    return svg_image(''.join(svg)+'</svg>')


def layers(scene,mode,key=''):
    from .theme_skins import skin
    illustrated=bool(scene.get('illustrated') or getattr(scene,'sticker',None))
    return dict(picture=scene.picture(mode) if isinstance(scene,Scene) else scene[mode],
                motion=atmosphere(scene),skin=skin(scene,key),ink=scene['ink'],radius=scene['radius'],illustrated=illustrated,
                quips=() if getattr(scene,'sticker',None) else getattr(scene,'quips',()))


def archive_css(theme, *, annual=False):
    from .theme_skins import ARCHIVE_CSS
    scene=theme.get('decoration')
    if not valid_scene(scene):
        return ''
    layer=layers(scene,theme['mode'],theme.get('accent','').removeprefix('plugin:'))
    tokens=''.join(f'--skin-{k}:{v};' for k,v in layer['skin'].items())
    opacity='.98' if layer['illustrated'] else '.67'
    variables=(f':root{{{tokens}--moect-art-content:"";--moect-illustration:url("{layer["picture"]}");--moect-motion:url("{layer["motion"]}");'
            f'--moect-opacity:{opacity};--moect-corner:{layer["radius"]}px;--moect-ink:{layer["ink"]}}}')
    if annual:
        return variables
    return (variables+ARCHIVE_CSS+
            'body::before{content:"";position:fixed;bottom:5vh;right:0;width:clamp(116px,14vw,280px);aspect-ratio:16/9;'
            'pointer-events:none;z-index:0;opacity:.075;background:var(--moect-motion) center/contain no-repeat,var(--moect-illustration) no-repeat center/contain}'
            '@media(min-width:1250px){html:not(.has-sidebar) body::before{opacity:var(--moect-opacity)}}'
            '@media(min-width:1410px){.has-sidebar body::before{width:clamp(0px,calc((100% - var(--archive-width,850px) - var(--span,336px))/2 - 12px),280px);opacity:var(--moect-opacity)}}'
            '@media print,(max-width:760px){body::before{display:none}}')
