"""群聊年度报告的版式：一屏一页的故事页，单个 HTML 文件，不引用任何外部资源，可离线打开、直接发到群里。

每页聚焦一个主题，配合数据、头像和图表。电脑上滚轮 / 方向键 / 底部按钮翻页，手机上上下滑。
横屏按窗口高度分配各区空间，手机竖屏按 600×1200 设计尺寸缩放。

所有文字都来自统计结果（``stats.compute``），没有任何群专属文案；某一页数据不足时整页不出。
名字和聊天内容全部经过转义；头像、表情图以 data URI 内嵌，没有的人显示名字首字。
"""

from __future__ import annotations
import hashlib
import math
import re
from html import escape
from typing import Any, Callable, Optional
from .stats import DOMESTIC_PLACES

_INVISIBLE = re.compile('[\\s\\u200b-\\u200f\\u2060\\ufeff\\u3164\\uffa0\\u115f\\u1160\\u2800]+')
TILE_MAP = {
    '黑龙江': (8, 0),
    '内蒙古': (5, 1),
    '北京': (6, 1),
    '辽宁': (7, 1),
    '吉林': (8, 1),
    '新疆': (1, 2),
    '甘肃': (3, 2),
    '宁夏': (4, 2),
    '山西': (5, 2),
    '河北': (6, 2),
    '天津': (7, 2),
    '青海': (2, 3),
    '陕西': (4, 3),
    '河南': (5, 3),
    '山东': (6, 3),
    '西藏': (1, 4),
    '四川': (3, 4),
    '重庆': (4, 4),
    '湖北': (5, 4),
    '安徽': (6, 4),
    '江苏': (7, 4),
    '贵州': (4, 5),
    '湖南': (5, 5),
    '江西': (6, 5),
    '浙江': (7, 5),
    '上海': (8, 5),
    '云南': (3, 6),
    '广西': (4, 6),
    '广东': (5, 6),
    '福建': (6, 6),
    '台湾': (8, 6),
    '海南': (4, 7),
    '澳门': (5, 7),
    '香港': (6, 7),
}
_CSS_SRC = r"""/* The parent is always a sized container, in Moect and in the exported document. */
:host{display:block;container-type:size;overflow:hidden;outline:none}
.book{position:relative;width:100%;height:100%;--s:min(calc(100cqw/1280),calc(100cqh/800));
--paper:var(--card);--ink:var(--foreground);--t2:color-mix(in srgb,var(--ink) 80%,var(--paper));--mute:var(--muted-foreground);
--line:var(--border);--soft:var(--muted);--bar:var(--secondary);--acc:var(--primary);--acc-t:var(--primary);--acc-soft:var(--accent);
--h0:var(--muted);--h1:color-mix(in srgb,var(--acc) 16%,var(--paper));--h2:color-mix(in srgb,var(--acc) 35%,var(--paper));
--h3:color-mix(in srgb,var(--acc) 59%,var(--paper));--h4:color-mix(in srgb,var(--acc) 79%,var(--paper));--h5:var(--acc);
--tile-lo:var(--ink);--ease:cubic-bezier(.22,1,.36,1);
--c0b:color-mix(in srgb,var(--primary) 13%,var(--paper));--c0f:color-mix(in srgb,var(--primary) 46%,var(--ink));
--c1b:color-mix(in srgb,#3975ef 13%,var(--paper));--c1f:color-mix(in srgb,#3975ef 46%,var(--ink));
--c2b:color-mix(in srgb,#e58242 13%,var(--paper));--c2f:color-mix(in srgb,#e58242 46%,var(--ink));
--c3b:color-mix(in srgb,#a551c6 13%,var(--paper));--c3f:color-mix(in srgb,#a551c6 46%,var(--ink));
--c4b:color-mix(in srgb,#10aec0 13%,var(--paper));--c4f:color-mix(in srgb,#10aec0 46%,var(--ink));
--c5b:color-mix(in srgb,#ec5476 13%,var(--paper));--c5f:color-mix(in srgb,#ec5476 46%,var(--ink));
--c6b:color-mix(in srgb,#859734 13%,var(--paper));--c6f:color-mix(in srgb,#859734 46%,var(--ink));
--c7b:color-mix(in srgb,var(--muted-foreground) 13%,var(--paper));--c7f:color-mix(in srgb,var(--muted-foreground) 46%,var(--ink));}
*{box-sizing:border-box}
.book{margin:0;height:100%;overflow:hidden;background:var(--paper);color:var(--ink);-webkit-text-size-adjust:100%;text-size-adjust:100%}
.book{font-family:"Segoe UI Variable Display","Segoe UI",-apple-system,BlinkMacSystemFont,"SF Pro Display","PingFang SC","Microsoft YaHei UI","Microsoft YaHei",sans-serif;
font-size:16u;line-height:1.5;-webkit-font-smoothing:antialiased;font-variant-numeric:tabular-nums;overscroll-behavior:none;touch-action:pan-y pinch-zoom}
p,h1,h2,h3,ol,ul,figure{margin:0;padding:0}
ol,ul{list-style:none}
.deck{position:absolute;inset:0;overflow:hidden}
.pg{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;opacity:0;visibility:hidden;transform:translateY(3%);
transition:opacity .5s var(--ease),transform .7s var(--ease),visibility 0s linear .7s}
.pg.up{transform:translateY(-3%)}
.pg.on{opacity:1;visibility:visible;transform:none;transition:opacity .5s var(--ease),transform .7s var(--ease),visibility 0s}
.st{position:relative;width:1280u;height:800u;padding:92u 96u 104u;display:flex;flex-direction:column;min-height:0}
.rv{opacity:0;transform:translateY(16u);transition:opacity .6s var(--ease),transform .7s var(--ease);transition-delay:calc(var(--d,0)*80ms + 120ms)}
.pg.on .rv{opacity:1;transform:none}
.kick{font-size:15u;font-weight:600;letter-spacing:.16em;color:var(--acc-t);margin-bottom:20u}
.h2{font-size:48u;font-weight:500;line-height:1.3;letter-spacing:-.03em;color:var(--ink);overflow-wrap:anywhere}
.h2 em{font-style:normal;color:var(--acc-t)}
/* 大数字：最大 --cap，位数多时缩到放得下 --room 这么宽，不压到右边一栏或超出屏幕（--em、--unit 见 _fit） */
.big{--cap:164;--room:488;font-size:calc(var(--s)*min(var(--cap),(var(--room) - var(--unit))/var(--em)));line-height:1;font-weight:500;letter-spacing:-.06em;color:var(--ink);white-space:nowrap;margin:36u 0 0 -6u}
.big small{font-size:28u;letter-spacing:0;margin-left:14u;color:var(--mute);font-weight:400;white-space:nowrap}
.big.mid{--cap:120}
.note{font-size:18u;line-height:1.75;color:var(--mute);margin-top:22u;overflow-wrap:anywhere}
.note b{color:var(--ink);font-weight:500}
.split{flex:1;min-height:0;display:grid;grid-template-columns:minmax(0,5fr) minmax(0,6fr);gap:80u;align-items:center}
.split.even{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
.col{min-width:0;min-height:0;display:flex;flex-direction:column}
.stack{flex:1;min-height:0;display:flex;flex-direction:column}
.grow1{flex:1;min-height:0}
.row-head{display:flex;align-items:flex-end;justify-content:space-between;gap:48u}
.row-head .big{margin-top:0}
.ell{overflow:hidden;white-space:nowrap;text-overflow:ellipsis;min-width:0}
.av{position:relative;display:inline-flex;align-items:center;justify-content:center;flex:none;width:var(--a,44u);height:var(--a,44u);border-radius:50%;
overflow:hidden;background:var(--avb,var(--c7b));color:var(--avf,var(--c7f));font-size:calc(var(--a,44u)*.42);font-weight:500;line-height:1;user-select:none}
.av img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.a-xl{--a:176u}.a-l{--a:120u}.a-m{--a:72u}.a-s{--a:44u}.a-xs{--a:34u}
.c0{--avb:var(--c0b);--avf:var(--c0f)}.c1{--avb:var(--c1b);--avf:var(--c1f)}.c2{--avb:var(--c2b);--avf:var(--c2f)}.c3{--avb:var(--c3b);--avf:var(--c3f)}
.c4{--avb:var(--c4b);--avf:var(--c4f)}.c5{--avb:var(--c5b);--avf:var(--c5f)}.c6{--avb:var(--c6b);--avf:var(--c6f)}.c7{--avb:var(--c7b);--avf:var(--c7f)}
.pile{display:flex}.pile .av{box-shadow:0 0 0 3u var(--paper)}.pile .av+.av{margin-left:-10u}
/* 底部：群名、页码、上一页 / 下一页 */
.nav{position:absolute;left:50%;bottom:0;transform:translateX(-50%);width:1280u;height:96u;padding:0 96u;display:flex;align-items:center;gap:28u;
font-size:14u;color:var(--mute);z-index:5}
.nav:before{content:"";position:absolute;left:96u;right:96u;top:14u;border-top:1px solid var(--line)}
.nav-name{flex:1;min-width:0}
.nav-no{font-weight:500;color:var(--ink);letter-spacing:.02em}
.nav-track{width:120u;height:2px;background:var(--line);overflow:hidden}
.nav-track i{display:block;height:100%;width:0;background:var(--acc);transition:width .6s var(--ease)}
.nav button{font:inherit;color:var(--mute);background:none;border:0;padding:10u 6u;min-height:44u;cursor:pointer;white-space:nowrap}
.nav button:hover:not(:disabled){color:var(--ink)}
.nav button:disabled{opacity:.3;cursor:default}
.nav button:focus-visible{outline:2px solid var(--acc);outline-offset:2px;border-radius:4px}
/* 封面 */
.cv{flex:1;min-height:0;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:72u;align-items:center}
.cv-name{font-size:40u;font-weight:500;line-height:1.35;letter-spacing:-.03em;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.cv-year{position:relative;align-self:flex-start;font-size:232u;line-height:.95;font-weight:500;letter-spacing:-.07em;margin:28u 0 30u -10u}
.cv-year:after{content:"";position:absolute;right:-30u;top:6u;width:34u;height:34u;border-radius:50%;background:var(--acc)}
.cv-range{font-size:18u;color:var(--mute);line-height:1.8}
/* 以发言次数为序，星轨上的头像是可以点选的群友。 */
.book{--tint:color-mix(in srgb,var(--acc) 8%,var(--paper));--ring:color-mix(in srgb,var(--acc) 27%,var(--line))}
.pg{background:var(--book-page,radial-gradient(ellipse at 95% 0,color-mix(in srgb,var(--acc) 7%,transparent),transparent 62%))}
.pg-cover,.pg-ending{background:var(--book-cover,radial-gradient(circle at 75% 43%,color-mix(in srgb,var(--acc) 20%,transparent),transparent 48%),radial-gradient(ellipse at 0 80%,color-mix(in srgb,#7cd5fb 11%,transparent),transparent 58%))}
.pg-cover:before,.pg-ending:before{content:"";position:absolute;inset:0;pointer-events:none;background:radial-gradient(var(--ring) .95u,transparent 1.1u) 0 0/23u 23u;opacity:.42;mask-image:linear-gradient(100deg,transparent 12%,#000)}
.cv-year{font-weight:680;letter-spacing:-.075em}
.cv-year:before{content:attr(data-year);position:absolute;inset:-.09em 0 0 .09em;z-index:-1;color:transparent;-webkit-text-stroke:1.5u var(--ring)}
.cv .col{isolation:isolate}
.orbit{width:512u;height:512u;position:relative;display:grid;place-items:center;justify-self:center}
.orbit:before,.orbit:after,.orbit-core{content:"";position:absolute;border-radius:50%;border:1px solid var(--ring);width:248u;height:248u;pointer-events:none}
.orbit:before{width:382u;height:382u;border-style:dashed}
.orbit:after{width:492u;height:492u}
.orbit-core{display:flex;flex-direction:column;justify-content:center;align-items:center;color:var(--mute);font-size:16u;background:radial-gradient(var(--paper),transparent 68%)}
.orbit-core:before{content:var(--moect-art-content,none);width:108u;height:60u;margin-bottom:1u;pointer-events:none;opacity:var(--moect-opacity,.75);background:var(--moect-motion,none) center/contain no-repeat,var(--moect-illustration,none) center/contain no-repeat}
.orbit-core b{max-width:170u;font-size:28u;color:var(--ink);margin-block:2u}
.orbit-core span:last-child{color:var(--acc-t);font-weight:600;font-size:19u}
.orbit button,.spot-picks button,.hm button{padding:0;font:inherit;color:inherit;cursor:pointer;background:none;border:0}
.orbit button{position:absolute;z-index:1;border-radius:50%;display:flex;scale:0;transition:scale .6s cubic-bezier(.2,1.45,.38,1) calc(.2s + var(--i)*15ms)}
.pg.on .orbit button{scale:1}
.orbit button .av{box-shadow:0 0 0 3u var(--paper),0 5u 16u -6u var(--ring);transition:transform .35s cubic-bezier(.2,1.45,.38,1),box-shadow .25s}
.orbit button:is(:hover,:focus-visible,[aria-pressed=true]){z-index:2}
.orbit button:is(:hover,:focus-visible,[aria-pressed=true]) .av{transform:scale(1.16);box-shadow:0 0 0 3u var(--paper),0 0 0 6u var(--acc)}
.orbit button:focus-visible,.spot-picks button:focus-visible{outline:2px solid var(--ink);outline-offset:5u}
.orbit i{position:absolute;color:var(--acc-t);font-size:28u;opacity:.65;line-height:1}
.orbit i:first-child{left:8%;top:12%}.orbit i:nth-child(2){right:9%;bottom:9%;font-size:40u}.orbit i:nth-child(3){right:10%;top:18%;font-size:20u}
.cv-foot{display:flex;justify-content:space-between;align-items:baseline;gap:24u;border-top:1px solid var(--line);padding-top:18u;font-size:15u;color:var(--mute)}
.cv-foot b{font-size:32u;line-height:1;font-weight:500;letter-spacing:-.04em;color:var(--acc-t)}
/* 数字组 */
.facts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 56u}
.facts.three{grid-template-columns:repeat(3,minmax(0,1fr))}
.fact{padding:22u 0 24u;border-top:1px solid var(--line);min-width:0}
.fact b{display:block;font-size:52u;font-weight:500;letter-spacing:-.045em;line-height:1.1;color:var(--ink);white-space:nowrap}
.fact b small{font-size:18u;color:var(--mute);margin-left:6u;font-weight:400;letter-spacing:0}
.fact span{display:block;margin-top:8u;font-size:15u;color:var(--mute)}
/* 排行 */
.rank{display:flex;flex-direction:column}
.rank li{display:grid;grid-template-columns:30u auto minmax(0,1fr) auto;align-items:center;gap:16u;padding:9u 0}
.rank .no{font-size:14u;color:var(--mute)}
.rank .who{min-width:0}
.rank .nm{display:block;font-size:19u;color:var(--ink)}
.rank .tr{display:block;height:2px;margin-top:8u;background:var(--soft)}
.rank .tr i{display:block;height:100%;background:var(--acc);transform-origin:left;transform:scaleX(0);transition:transform .9s var(--ease);transition-delay:calc(var(--d,0)*60ms + 200ms)}
.pg.on .rank .tr i{transform:none}
.rank .vl{font-size:21u;font-weight:500;letter-spacing:-.02em;color:var(--ink);white-space:nowrap}
.rank .vl small{font-size:13u;color:var(--mute);margin-left:4u;font-weight:400;letter-spacing:0}
.rank.nono li{grid-template-columns:auto minmax(0,1fr) auto}
.rank.compact li{padding:6u 0}.rank.compact .nm{font-size:17u}.rank.compact .vl{font-size:18u}
.hero-who{display:flex;align-items:center;gap:28u;margin-top:34u}
.hero-who .nm{font-size:34u;font-weight:500;letter-spacing:-.02em;color:var(--ink)}
.hero-who .sub{font-size:16u;color:var(--mute);margin-top:6u}
.hero-who .big{--room:340;margin:0}
/* 日历热力 */
.spot{display:grid;align-items:center;grid-template-columns:4fr 5fr;gap:40u;min-height:155u}
.spot h2{font-size:25u;color:var(--acc-t);font-weight:600}
.spot .col>div{font-size:21u;color:var(--mute)}
.spot b{color:var(--ink);font-weight:600}
#spot-total{font-size:clamp(52u,calc(440u / var(--length,5)),102u);letter-spacing:-.055em;line-height:1.15}
.spot-info{min-width:0;padding-left:28u;border-left:3u solid var(--acc);font-size:20u;color:var(--mute)}
.spot-info>div:not([hidden]){display:flex;gap:20u;align-items:center;animation:peek .35s var(--ease)}
.spot-info .col{gap:6u}.spot-info .col b{font-size:24u}
@keyframes peek{from{opacity:0;transform:translateX(12u)}}
.spot-picks{display:flex;align-items:center;gap:12u;color:var(--mute);font-size:18u;margin:20u 0}
.spot-picks button{padding:8u 21u;border-radius:28u;background:var(--soft);font-weight:600;transition:background .2s,transform .25s var(--ease)}
.spot-picks button:hover{transform:translateY(-3u);background:var(--h1)}
.spot-picks button[aria-pressed=true]{background:var(--acc);color:var(--primary-foreground)}
.hm-box{margin-block:auto;user-select:none}
.hm-mo,.hm{display:grid;gap:4u;grid-template-columns:repeat(var(--weeks),minmax(0,1fr))}
.hm-mo{grid-auto-flow:column;font-size:15u;color:var(--mute);margin-bottom:8u;height:22u}
.hm-mo span{grid-column:var(--week);white-space:nowrap}
.hm{grid-auto-flow:column;grid-template-rows:repeat(7,calc(23u + .7 * var(--air,0px)));touch-action:pinch-zoom}
.hm button{position:relative;min-width:0;border-radius:4u;background:var(--h0)}
.hm .l1{background:var(--h1)}.hm .l2{background:var(--h2)}.hm .l3{background:var(--h3)}.hm .l4{background:var(--h4)}.hm .l5{background:var(--h5)}
.hm .peak{background:#ef922d}
.hm button:is([aria-current=true],:focus-visible,:hover){outline:2px solid var(--ink);outline-offset:1px;z-index:1}
.hm:has(.range) button:not(.range){opacity:.25}
.hm-foot{display:flex;justify-content:space-between;gap:24u;margin-top:16u;font-size:14u;color:var(--mute);min-height:22u}
.hm-legend{display:flex;align-items:center;gap:4u}.hm-legend i{width:12u;height:12u;border-radius:3u}
.hm-read b{color:var(--ink);font-weight:500}
/* 名场面 */
.days li{display:grid;grid-template-columns:200u 170u minmax(0,1fr) auto;align-items:center;gap:32u;padding:15u 0;border-top:1px solid var(--line)}
.days .dt{font-size:38u;font-weight:500;letter-spacing:-.04em;line-height:1;color:var(--ink)}
.days .dt small{display:block;font-size:14u;letter-spacing:0;color:var(--mute);margin-top:8u;font-weight:400}
.days .ct{font-size:30u;font-weight:500;letter-spacing:-.03em;color:var(--ink)}
.days .ct small{font-size:14u;color:var(--mute);margin-left:4u;font-weight:400;letter-spacing:0}
.days .wd{font-size:17u;color:var(--t2);line-height:1.6;min-width:0}
.days .wd span{display:block;font-size:14u;color:var(--mute)}
.days li:first-child .dt,.days li:first-child .ct{color:var(--acc-t)}
/* 暮色与晨光。曲线及交互与个人、双人报告共用。 */
.pg-rhythm .st{gap:20u}
.pg-rhythm .kick{margin:0}
.pg-rhythm .h2{font-size:40u}
#horizon{flex:1;min-height:min(310px,400u);width:100%;border-radius:28u;overflow:hidden;isolation:isolate}
.time-facts{display:grid;grid-template-columns:repeat(4,1fr);font-size:16u;color:var(--mute)}
.time-facts b{display:block;font-size:27u;line-height:1.2;color:var(--ink)}
.time-facts>span+span{border-left:1px solid var(--line);padding-left:28u}
/* 消息类型 */
.mixbar{display:flex;gap:3u;height:64u;border-radius:10u;overflow:hidden}
.mixbar i{height:100%;min-width:3u;transform-origin:left;transform:scaleX(0);transition:transform .9s var(--ease) .2s}
.pg.on .mixbar i{transform:none}
.k0{background:var(--acc)}.k1{background:var(--h3)}.k2{background:var(--h2)}.k3{background:var(--h1)}.k4{background:var(--bar)}.k5{background:var(--soft)}
.legend{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 40u;margin-top:30u}
.legend li{display:flex;align-items:center;gap:12u;padding:11u 0;border-top:1px solid var(--line);font-size:16u;color:var(--t2)}
.legend li i{width:12u;height:12u;border-radius:3u;flex:none}
.legend li span{flex:1}
.legend li b{font-weight:500;color:var(--ink)}
.kings{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:22u 28u;margin-top:34u}
.king{display:flex;align-items:center;gap:14u;min-width:0}
.king div{min-width:0}
.king span{display:block;font-size:13u;color:var(--mute)}
.king b{display:block;font-size:17u;font-weight:500;color:var(--ink)}
/* 词 */
.cloud{flex:1;min-height:0;display:flex;flex-wrap:wrap;align-content:center;justify-content:center;align-items:baseline;gap:4u 30u;padding:10u 20u}
.cloud span{font-size:var(--f);font-weight:500;letter-spacing:-.035em;line-height:1.2;color:var(--ink);white-space:nowrap}
.cloud span.w1{color:var(--acc-t)}.cloud span.w3{color:var(--mute)}
.phr{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 64u;margin-top:34u}
.phr li{display:flex;align-items:baseline;justify-content:space-between;gap:20u;padding:15u 0;border-top:1px solid var(--line);min-width:0}
.phr .tx{font-size:32u;font-weight:500;letter-spacing:-.02em;color:var(--ink)}
.phr li:first-child .tx{color:var(--acc-t)}
.phr .ct{font-size:16u;color:var(--mute);white-space:nowrap}
.echo{margin-top:auto;padding-top:22u;font-size:17u;color:var(--mute);line-height:1.8}
.echo b{color:var(--ink);font-weight:500}
/* 表情 */
.emo-hero{display:flex;align-items:center;gap:40u;margin-top:34u}
.emo-hero .big{--room:280;margin:0}
.emo-img{width:var(--e,64u);height:var(--e,64u);object-fit:contain;flex:none}
.emo-code{font-size:40u;font-weight:500;color:var(--ink)}
.emo-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:30u 24u}
.emo-grid figure{display:flex;flex-direction:column;align-items:center;gap:12u;min-width:0}
.emo-grid figcaption{font-size:15u;color:var(--mute);text-align:center}
.emo-grid figcaption b{display:block;font-size:22u;font-weight:500;color:var(--ink)}
.emo-txt{font-size:26u;font-weight:500;color:var(--ink);height:64u;display:flex;align-items:center}
/* 搭档 */
.duo{display:flex;align-items:center;gap:30u;margin-top:40u}
.duo .x{font-size:44u;color:var(--mute);font-weight:300}
.duo-names{display:flex;gap:30u;margin-top:18u;font-size:20u;color:var(--ink);font-weight:500}
.duo-names span{width:176u;text-align:center}
.duo-names span:last-child{margin-left:58u}
.pairs li{display:grid;grid-template-columns:auto minmax(0,1fr) auto;align-items:center;gap:18u;padding:13u 0;border-top:1px solid var(--line)}
.pairs .nm{font-size:18u;color:var(--ink)}
.pairs .vl{font-size:20u;font-weight:500;color:var(--ink)}.pairs .vl small{font-size:13u;color:var(--mute);margin-left:4u;font-weight:400}
/* 称号 */
.pg-awards{background:radial-gradient(ellipse at 50% 35%,color-mix(in srgb,#e6b957 13%,transparent),transparent 70%)}
.aw{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:22u;margin-top:32u}
.aw li{display:grid;grid-template-columns:auto minmax(0,1fr);gap:4u 20u;align-items:center;min-width:0;padding:24u;border:1px solid var(--ring);border-radius:24u;background:linear-gradient(140deg,var(--paper),var(--tint));position:relative}
.aw li:after{content:"✦";position:absolute;top:12u;right:18u;color:#d4a037;font-size:24u;transition:rotate .45s var(--ease)}
.aw li .av{grid-row:1/4;box-shadow:0 0 0 4u var(--paper),0 0 0 6u #d4a03799;transition:rotate .35s,scale .4s cubic-bezier(.18,1.5,.35,1)}
.aw li:hover .av{rotate:-6deg;scale:1.1}
.aw li:hover:after{rotate:90deg}
.aw .tt{font-size:14u;font-weight:600;letter-spacing:.06em;color:var(--acc-t)}
.aw .wn{font-size:25u;font-weight:500;letter-spacing:-.02em;color:var(--ink)}
.aw .dt{font-size:14u;color:var(--mute);line-height:1.55;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
/* 地图 */
.tiles{display:grid;grid-template-columns:repeat(9,54u);grid-template-rows:repeat(8,46u);gap:5u}
.tile{display:flex;flex-direction:column;align-items:center;justify-content:center;border-radius:8u;background:var(--soft);color:var(--mute);font-size:13u;line-height:1.2}
.tile b{font-size:15u;font-weight:600}
.tile.t1{background:var(--h1);color:var(--tile-lo,#14532d)}.tile.t2{background:var(--h2);color:var(--tile-lo,#14532d)}.tile.t3{background:var(--h3);color:var(--primary-foreground)}
.tile.t4{background:var(--h4);color:var(--primary-foreground)}.tile.t5{background:var(--h5);color:var(--primary-foreground)}
.abroad{margin-top:26u;font-size:16u;color:var(--mute);line-height:1.8}
.abroad b{color:var(--ink);font-weight:500}
/* 每月柱 */
.mb{display:flex;align-items:flex-end;gap:10u;height:150u}
.mb div{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;height:100%;gap:6u;font-size:12u;color:var(--mute);min-width:0}
.mb i{width:100%;max-width:44u;height:var(--h);min-height:2u;background:var(--bar);border-radius:3u 3u 0 0;transform-origin:bottom;transform:scaleY(0);transition:transform .8s var(--ease) .25s}
.mb i.pk{background:var(--acc)}
.pg.on .mb i{transform:none}
.mb b{font-size:13u;color:var(--ink);font-weight:500}
.sub-h{font-size:14u;font-weight:600;letter-spacing:.08em;color:var(--mute);margin:0 0 12u}
.end-facts{display:flex;flex-wrap:wrap;gap:12u 44u;margin-top:40u}
.end-facts div b{display:block;font-size:46u;font-weight:500;letter-spacing:-.045em;line-height:1.1;color:var(--ink)}
.end-facts div span{font-size:15u;color:var(--mute)}
.meta{font-size:13u;color:var(--mute);margin-top:auto;padding-top:24u;line-height:1.7}
@media(prefers-reduced-motion:reduce){.book *,.book *::before,.book *::after{transition:none!important;animation:none!important}}
.history{overflow:auto;min-height:0;scrollbar-width:thin;scrollbar-color:var(--acc) var(--paper);margin-top:42u;padding-right:20u;touch-action:pan-y}
.history li{display:grid;grid-template-columns:140u 1fr;gap:24u;align-items:baseline;padding:20u 0;font-size:22u;line-height:1.6;border-top:1px solid var(--line);overflow-wrap:anywhere}
.history time{font-variant-numeric:tabular-nums;color:var(--acc);font-weight:600}
.nav button{font-size:clamp(11px,16u,18px);border-radius:999px;padding:10u 17u;transition:background .15s,color .15s}
.nav button:hover:not(:disabled){background:var(--soft);color:var(--acc)}
.nav #nav-next:not(:disabled){background:var(--acc);color:var(--primary-foreground)}
.nav-no{white-space:nowrap}
/* 横向窗口按实高分配空间，翻页栏和正文共用左右边线。 */
@container (aspect-ratio > 4/5){
.book{--s:min(calc(100cqw / 1200),calc(100cqh / 800));--sheet:min(100cqw,1280u);
--edge:calc((var(--sheet) - 1088u)/2);--air:clamp(0u,calc(5cqh - 40u),16u)}
.st{width:var(--sheet);height:100%;padding:clamp(52u,8cqh,100u) var(--edge) 120u}
.nav{width:var(--sheet);padding-inline:var(--edge);font-size:clamp(11px,17u,17px)}.nav:before{inset-inline:var(--edge)}
.kick{font-size:18u;margin-bottom:calc(22u + var(--air))}
.h2{font-size:52u}.note{font-size:20u}
.split{grid-template-rows:minmax(0,1fr)}
.split>.col:first-child{gap:var(--air)}
.fact{padding-block:calc(27u + var(--air))}.fact span{font-size:18u}
.fact b{font-size:56u}
.summary{grid-template-columns:minmax(0,1fr);grid-template-rows:1fr 1.5fr;gap:28u}
.summary>.col:first-child{display:grid;grid-template-columns:minmax(0,1fr) auto;grid-template-rows:auto auto;gap:14u 40u;align-items:center}
.summary>.col:first-child:has(.note){grid-template-rows:auto auto auto}
.summary .kick,.summary .note{margin:0}
.summary .h2{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
.summary :is(.big,.hero-who,.emo-hero){grid-area:1/2/-1/3;margin:0}
.pg-volume .h2{font-size:62u}
.cv .col{gap:var(--air)}.cv-year{margin-block:calc(28u + var(--air))}
.pg-newcomers .split:has(>.col:last-child:empty){grid-template-columns:1fr;text-align:center}
.pg-volume .big{--room:620;--cap:196}
.summary>.col:last-child{align-self:stretch;justify-content:center}
.summary .facts:has(.fact:nth-child(5)){grid-template-columns:repeat(3,minmax(0,1fr));--size:66u}
.pg-popular .col:last-child{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);align-items:center}
.pg-popular .sub-h{font-size:20u}
.pg-popular .rank .nm,.pg-popular .rank .vl{font-size:21u}
.pg-popular .rank li{padding-block:calc(6u + .6 * var(--air))}
.pg-emoji .emo-grid{display:flex;justify-content:space-evenly;column-gap:12u;border-top:1px solid var(--line);padding-top:60u}
.emo-grid .emo-img{width:92u;height:92u}.emo-grid figcaption{font-size:18u}
.legend{grid-template-columns:repeat(4,minmax(0,1fr))}.legend li{font-size:20u}
.king .av{--a:60u}.king span{font-size:16u}.king b{font-size:21u}
.summary .facts{flex:1;grid-auto-rows:1fr}
.summary .fact{display:flex;flex-direction:column;justify-content:center;padding-block:12u}
.summary .fact b{font-size:var(--size,calc(76u + var(--air)))}
.summary .fact span{font-size:21u}
.pg-talkers .col:last-child{align-self:stretch}
.pg-talkers .rank{height:100%;justify-content:center}
.pg-talkers .rank li{flex:1;max-height:104u;padding:0}
.pg-talkers .rank .av{--a:calc(46u + var(--air))}
.pg-talkers .rank .nm,.pg-talkers .rank .vl{font-size:23u}
.pg-talkers .hero-who{margin-block:calc(42u + var(--air)) var(--air)}
.pg-talkers .h2 em{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;font-size:62u}
.pg-talkers .hero-who .sub{font-size:19u}
.pairs li{padding-block:calc(12u + .8 * var(--air))}.legend li{padding-block:calc(8u + .6 * var(--air))}
.rank .no{font-size:17u}.rank .vl small{font-size:15u}
.pg-pairs .col:last-child{align-self:stretch;justify-content:center}
.pairs{display:grid;grid-auto-rows:1fr;flex:1;max-height:calc(410u + 5 * var(--air))}
.pairs .av{--a:44u}.pairs .nm,.pairs .vl{font-size:22u}
.days,.aw,.phr{flex:1;min-height:0;display:grid;grid-auto-rows:1fr}
.days li,.phr li{padding-block:6u;align-items:center}
.days .dt{font-size:44u}.days .ct{font-size:34u}
.aw{grid-template-columns:repeat(auto-fit,minmax(300u,1fr))}.aw li{align-content:center;row-gap:6u}.aw li .av{--a:70u}
.aw:not(:has(li:nth-child(4))) li{display:flex;flex-direction:column;justify-content:center;text-align:center;gap:20u}
.aw:not(:has(li:nth-child(4))) li .av{--a:128u}
.aw .wn{max-width:100%}.aw .tt,.aw .dt{font-size:16u}.aw .wn{font-size:28u}
.cloud{row-gap:calc(6u + var(--air))}.hm-foot,.meta{font-size:16u}
.end-facts{gap:24u 44u;margin-block:calc(34u + 2 * var(--air)) 12u}
@container (aspect-ratio < 4/3){
.end-facts{display:grid;grid-template-columns:repeat(3,1fr)}
}
.end-facts div b{font-size:calc(50u + var(--air))}.end-facts div span{font-size:18u}
}
/* 竖屏（手机）：600×1200 设计稿，内容上下排 */
@container(max-aspect-ratio:4/5){
.book{--s:min(calc(100cqw/600),calc(100cqh/1200))}
.history li{grid-template-columns:110u 1fr;font-size:23u;gap:15u}
.st{width:600u;height:1200u;padding:96u 48u 128u}
.nav{width:600u;height:112u;gap:10u;padding:0 28u 12u}.nav:before{left:48u;right:48u}.nav-name{display:none}.nav-track{flex:1;width:auto}
.nav{font-size:17u}
.split,.split.even,.cv{grid-template-columns:minmax(0,1fr);grid-template-rows:auto minmax(0,1fr);gap:44u;align-items:start}
.h2{font-size:46u}.big{--cap:132;--room:504}.big.mid{--cap:104}.kick{font-size:17u}.note{font-size:20u}
.cv{gap:18u;grid-template-rows:auto minmax(0,1fr);align-items:center}
.cv-year{font-size:148u;margin-block:10u}.cv-name{font-size:37u}.cv-range{font-size:20u}
.cv-foot{font-size:17u}.cv-foot>span:last-child{white-space:nowrap}
.time-facts{grid-template-columns:repeat(2,1fr);gap:16u;font-size:20u}
.time-facts>span+span{padding-left:0;border:0}
.pg-rhythm .h2{font-size:38u}
.rank .nm{font-size:21u}.rank .vl{font-size:22u}.rank li:nth-child(n+7){display:none}
.hide-p{display:none!important}
.hm{grid-auto-flow:row;grid-template-rows:repeat(var(--weeks),8.5u);grid-template-columns:repeat(7,minmax(0,1fr));gap:2u 4u}
.hm-box{display:grid;grid-template-columns:44u minmax(0,1fr)}
.hm button{border-radius:2u}.hm-foot{font-size:18u;grid-column:1/-1}
.hm-mo{grid-template-columns:1fr;grid-template-rows:repeat(var(--weeks),8.5u);gap:2u;height:auto;margin:0;font-size:14u}
.hm-mo span{grid-column:1;grid-row:var(--week);align-self:center}
.spot{grid-template-columns:minmax(0,1fr);gap:16u}
.spot-info{min-height:72u}.spot-picks{gap:8u;font-size:19u}.spot-picks button{padding:9u 13u}
.row-head{flex-direction:column;align-items:flex-start;gap:20u}.cloud span{font-size:calc(var(--f)*.86)}.rank.compact li:nth-child(n+5){display:none}
.days li{grid-template-columns:minmax(0,1fr) auto;gap:10u 20u}.days .wd{grid-column:1/-1}.days .pile{display:none}.days li:nth-child(n+5){display:none}
.legend{grid-template-columns:minmax(0,1fr)}.legend li:nth-child(n+7){display:none}
.kings{grid-template-columns:repeat(2,minmax(0,1fr))}.kings .king:nth-child(n+5){display:none}
.phr{grid-template-columns:minmax(0,1fr)}.phr li:nth-child(n+8){display:none}
.emo-grid{grid-template-columns:repeat(4,minmax(0,1fr))}
.aw{grid-template-columns:minmax(0,1fr);gap:10u;margin-top:22u}.aw li{padding:8u 24u;align-content:center}
.tiles{grid-template-columns:repeat(9,52u);grid-template-rows:repeat(8,44u);gap:4u}
.pairs li:nth-child(n+4){display:none}
.duo .a-xl{--a:150u}.duo-names span{width:150u}
.hero-who{gap:22u}.hero-who .a-l{--a:100u}.hero-who .big{--room:382}.emo-hero .big{--room:296}
.facts.three{grid-template-columns:repeat(2,minmax(0,1fr))}
}
/* The nested group viewer receives only the report's own skin variables. */
.book .orbit:before{border-color:var(--book-pen,var(--ring))}
.book .orbit-core{background-image:var(--book-light,radial-gradient(var(--paper),transparent 68%))}
.book .nav button{border-radius:var(--book-chip,999px)}
.book .nav #nav-next:not(:disabled){background-image:var(--book-action,none)}
.book .nav #nav-next:hover:not(:disabled){background-color:var(--book-hover,var(--acc))}
.book .nav #nav-next:active:not(:disabled){background-color:var(--book-press,var(--acc))}
.book .nav-track i{background-image:var(--book-track,none)}
.book .nav:before{border-color:var(--book-rule,var(--line))}
.book .fact{padding-inline:var(--book-pad,0);border-color:var(--book-rule,var(--line));background-image:var(--book-light,none);border-radius:var(--book-panel,0);box-shadow:var(--book-edge,none)}
.book .spot-info,.book .hm-box{background-image:var(--book-light,none)}
.book .aw li{border-color:var(--book-rule,var(--ring));background-image:var(--book-light,linear-gradient(140deg,var(--paper),var(--tint)))}
.book .aw li:after{color:var(--book-pen,#d4a037)}
.book .rank .tr i{background-image:var(--book-track,none)}
"""
_CSS = re.sub('(?<![\\w#.%])(-?\\d+(?:\\.\\d+)?)u\\b', (lambda m: f'calc(var(--s)*{m.group(1)})'), _CSS_SRC)


def _e(value: Any) -> str:
    return escape(str(value if value is not None else ''), quote=True)


def _n(value: Any) -> str:
    try:
        return f'{int(value):,}'
    except (TypeError, ValueError):
        return _e(value)


def _k(value: float) -> str:
    value = float(value or 0)
    if value >= 10000:
        return f'{value / 10000:.1f}万'.replace('.0万', '万')
    return f'{int(value):,}'


def _u(value: float) -> str:
    return f'calc(var(--s)*{value:g})'


def _pct(part: float, whole: float) -> float:
    return max(0.0, min(100.0, part / whole * 100)) if whole else 0.0


def _fit(text: str, unit: str = '') -> str:
    """大数字自己的宽度，字号由样式据此算出：--em 是数字的宽度（字号按 1 算，取各系统字体里较宽的），--unit 是单位的宽度"""

    em = sum((0.57 if ch.isdigit() else 0.93 if ch == '%' else 0.21 for ch in text))
    return f'--em:{em:.2f};--unit:{28 * len(unit) + 14 if unit else 0}'


def _big(value: int, unit: str = '', cls: str = '', d: int | None = 2) -> str:
    """d 是第几个出现；放在头像、图片旁边时随外层一起出现，传 None"""

    rv, delay = ('', '') if d is None else (' rv', f'--d:{d};')
    unit_html = f'<small>{_e(unit)}</small>' if unit else ''
    return f'<div class="big{f" {cls}" if cls else ""}{rv}" style="{delay}{_fit(_n(value), unit)}" data-count="{int(value)}">{_n(value)}{unit_html}</div>'


def _md(day: str) -> str:
    """2026-10-12 → 10月12日"""

    try:
        return f'{int(day[5:7])}月{int(day[8:10])}日'
    except (TypeError, ValueError, IndexError):
        return str(day or '')


class _Ctx:
    def __init__(self, d: dict[str, Any], media: Optional[dict[str, Any]]):
        self.d = d
        media = media or {}
        self.avatars = dict(media.get('avatars') or {})
        self.emoji = dict(media.get('emoji') or {})

    def av(self, user: Any, name: Any, size: str = 'a-s') -> str:
        user = str(user or '')
        name = str(name or '').strip()
        key = user or name
        tone = int(hashlib.md5(key.encode('utf-8')).hexdigest()[:4], 16) % 8 if key else 7
        uri = self.avatars.get(user, '') if user else ''
        if uri.startswith('data:image/'):
            inner = f'<img src="{_e(uri)}" alt="" loading="lazy" decoding="async"/>'
        else:
            text = _INVISIBLE.sub('', name.removeprefix('群友·'))
            inner = _e(text[:1].upper() if text else '?')
        return f'<span class="av {size} c{tone}" title="{_e(name)}">{inner}</span>'


def _span(c: '_Ctx', whole: str = '全年') -> str:
    """整年的报告说「全年 / 这一年」，自定义时间段说「这段时间」。"""

    return whole if c.d.get('year') else '这段时间'


def _page(kind: str, body: str) -> str:
    return f'<section class="pg pg-{kind}" aria-label="{_e(kind)}"><div class="st">{body}</div></section>'


def _head(kick: str, title: str, *, d: int = 0) -> str:
    """kick / title 都是已经转义好的 HTML。"""

    return f'<p class="kick rv" style="--d:{d}">{kick}</p><h2 class="h2 rv" style="--d:{d + 1}">{title}</h2>'


def _orbit(c: _Ctx) -> str:
    members = c.d['faces']
    if not members:
        return ''
    # A single ring for small groups; no duplicated faces to fill empty slots.
    buttons = []
    for start, end, radius, size in ((0, 6, 124, 64), (6, 16, 191, 54), (16, 30, 246, 44)):
        ring = members[start:end]
        for i, f in enumerate(ring):
            angle = math.tau * i / len(ring) - 1.3 + start * .14
            x, y = _u(round(radius * math.cos(angle))), _u(round(radius * math.sin(angle)))
            name, count = _e(f['name']), _n(f['value'])
            buttons.append(
                f'<button type="button" style="--i:{start+i};--a:{_u(size)};translate:{x} {y}" '
                f'data-name="{name}" data-value="{count}" aria-label="{name}，{count} 条" '
                f'aria-pressed="{str(not buttons).lower()}">{c.av(f["user"], f["name"], "")}</button>'
            )
    first = members[0]
    return (
        '<div class="orbit rv" role="group" aria-label="群友发言，选择头像查看消息数">'
        '<i aria-hidden="true">✦</i><i aria-hidden="true">✧</i><i aria-hidden="true">✦</i>'
        '<div class="orbit-core" aria-live="polite"><span>群友发言</span>'
        f'<b class="ell">{_e(first["name"])}</b><span>{_n(first["value"])} 条</span></div>'
        + ''.join(buttons) + '</div>'
    )


def _cover(c: _Ctx, total_pages: int) -> str:
    d = c.d
    ov, rng, group = d['overview'], d['range'], d['group']
    year = d.get('year')
    first, last = rng.get('first') or rng.get('start'), rng.get('last') or rng.get('end')
    period = f'{str(first).replace("-", ".")} — {str(last)[5:].replace("-", ".") if str(first)[:4] == str(last)[:4] else str(last).replace("-", ".")}'
    kick = 'MOECT · 群聊年度报告' if year else 'MOECT · 群聊阶段回顾'
    members = group.get('memberCount') or ov['people']
    role = '位成员' if group.get('memberCount') else '位发言者'
    body = (
        f'<div class="cv"><div class="col"><p class="kick rv">{kick}</p>'
        f'<h1 class="cv-name rv" style="--d:1">{_e(group["name"])}</h1>'
        f'<div class="cv-year rv" style="--d:2" data-year="{_e(year or "Recap")}">{_e(year or "Recap")}</div>'
        f'<p class="cv-range rv" style="--d:3">{_e(period)} · 有消息的 {rng["activeDays"]:,} 天</p></div>'
        + _orbit(c)
        + f'</div><div class="cv-foot rv" style="--d:4"><span>{_n(members)} {role} · {_n(ov["total"])} 条消息 · 往下翻，看看{_span(c, "这一年")}</span><span>共 <b>{total_pages}</b> 页</span></div>'
    )
    return _page('cover', body)


def _volume(c: _Ctx) -> str:
    d = c.d
    ov, rng = d['overview'], d['range']
    if not ov['total']:
        return ''
    when = f'{d["year"]} 年' if d.get('year') else '这段时间'
    facts = [
        (f'{_n(ov["people"])}<small>位</small>', '发过言的群友'),
        (f'{_n(rng["days"])}<small>天</small>', f'从第一条到最后一条，其中 {rng["activeDays"]:,} 天有人说话'),
    ]
    if ov.get('chars'):
        facts.append((f'{_e(_k(ov["chars"]))}<small>字</small>', '打出来的文字'))
    per_day = ov['total'] / rng['days'] if rng.get('days') else 0
    if per_day >= 1:
        facts.append((f'{_n(round(per_day))}<small>条</small>', '平均每天'))
    elif per_day > 0:
        facts.append((f'{_n(round(1 / per_day))}<small>天</small>', '平均每隔这么多天有一条'))
    facts_html = ''.join(
        (
            f'<div class="fact rv" style="--d:{3 + i}"><b>{v}</b><span>{_e(t)}</span></div>'
            for i, (v, t) in enumerate(facts)
        )
    )
    body = (
        '<div class="split summary"><div class="col">'
        + _head(f'{_e(when)}', '群里一共说了')
        + _big(ov['total'], '条消息')
        + f'</div><div class="col"><div class="facts">{facts_html}</div></div></div>'
    )
    return _page('volume', body)


def _talkers(c: _Ctx) -> str:
    talkers = c.d['talkers']
    if not talkers:
        return ''
    top = talkers[0]
    best = top['value'] or 1
    rows = []
    for i, t in enumerate(talkers[1:10], start=2):
        rows.append(
            f'<li class="rv" style="--d:{i}"><span class="no">{i:02d}</span>{c.av(t.get("user"), t["name"], "a-s")}<span class="who"><span class="nm ell">{_e(t["name"])}</span><span class="tr"><i style="width:{_pct(t["value"], best):.1f}%"></i></span></span><span class="vl">{_n(t["value"])}<small>条</small></span></li>'
        )
    share = c.d['overview']['top10Share']
    body = (
        '<div class="split"><div class="col">'
        + _head('话最多的人', f'{_span(c)}说得最多的，是<br/><em>{_e(top["name"])}</em>')
        + f'<div class="hero-who rv" style="--d:2">{c.av(top.get("user"), top["name"], "a-l")}<div>{_big(top["value"], "条", "mid", None)}<div class="sub">{_n(top["chars"])} 字 · {top["days"]} 天有发言</div></div></div><p class="note rv" style="--d:3">前 {len(talkers)} 名加起来，占了全群 <b>{share}%</b> 的消息。</p></div><div class="col"><ol class="rank">{"".join(rows)}</ol></div></div>'
    )
    return _page('talkers', body)


def _me(c: _Ctx) -> str:
    me = c.d.get('me')
    if not me:
        return ''
    facts = [
        (f'{_n(me["value"])}<small>条</small>', '发言'),
        (f'{_e(_k(me["chars"]))}<small>字</small>', '打字'),
        (f'{_n(me["days"])}<small>天</small>', '在群里出现'),
    ]
    for key, unit, label in (
        ('emoji', '个', '表情包'),
        ('redPacket', '个', '发出的红包'),
        ('atRecv', '次', '被 @'),
        ('night', '条', '深夜 0–5 点的发言'),
    ):
        if me.get(key):
            facts.append((f'{_n(me[key])}<small>{unit}</small>', label))
    facts_html = ''.join(
        (
            f'<div class="fact rv" style="--d:{3 + i}"><b>{v}</b><span>{_e(t)}</span></div>'
            for i, (v, t) in enumerate(facts[:6])
        )
    )
    people = c.d['overview']['people']
    body = (
        '<div class="split summary"><div class="col">'
        + _head(f'你的{_span(c, "这一年")}', f'在 {_n(people)} 位群友里，<br/>你的发言排第')
        + f'<div class="hero-who rv" style="--d:2">{c.av(me.get("user"), me["name"], "a-l")}<div class="big" style="{_fit(_n(me["rank"]), "名")}">{_n(me["rank"])}<small>名</small></div></div></div><div class="col"><div class="facts">{facts_html}</div></div></div>'
    )
    return _page('me', body)


def _calendar(c: _Ctx) -> str:
    d = c.d
    cal = d['calendar']
    if not cal['cells']:
        return ''
    pad = int(cal['pad'])
    weeks = math.ceil((pad + len(cal['cells'])) / 7)
    peaks = {day['date']: day for day in d['topDays']}
    first = next(iter(peaks))
    cells = ['<i class="p"></i>' * pad]
    months = []
    for i, x in enumerate(cal['cells']):
        week = (pad + i) // 7
        day = x['d']
        if i == 0 or day.endswith('-01'):
            label = f'{int(day[5:7])}月'
            if not months or week > months[-1][0] + 1:
                months.append((week, label))
        cells.append(
            f'<button type="button" class="l{x["l"]}{" peak" if day in peaks else ""}" '
            f'data-d="{day}" data-w="{x["w"]}" data-c="{x["c"]}" '
            f'aria-label="{day} {x["w"]}，{x["c"]} 条" tabindex="{0 if day == first else -1}"></button>'
        )
    labels = ''.join(f'<span style="--week:{w + 1}">{t}</span>' for w, t in months)
    picks, scenes = [], []
    for date, day in peaks.items():
        current = date == first
        picks.append(
            f'<button type="button" data-pick="{date}" aria-pressed="{str(current).lower()}">'
            f'{date[5:].replace("-", ".")}</button>'
        )
        names = '、'.join(m['name'] for m in day['top'])
        words = '、'.join(day['words'])
        avatars = ''.join(c.av(m['user'], m['name'], 'a-s') for m in day['top'])
        people = f'{day["people"]} 位群友' if day['people'] else '未识别发言者'
        detail = f'{people} · {names}' if names else people
        scenes.append(
            f'<div data-scene="{date}" {"" if current else "hidden"}><div class="pile">{avatars}</div>'
            f'<div class="col"><b class="ell" title="{_e(detail)}">{_e(detail)}</b>'
            + (f'<span class="ell">热词 · {_e(words)}</span>' if words else '')
            + '</div></div>'
        )
    hot = max(d['months'], key=lambda m: m['value'])
    note = f'{d["range"]["activeDays"]} 天有消息 · {int(hot["month"][5:7])} 月最热闹，共 {_n(hot["value"])} 条'
    if d['renames']:
        note += f' · 群名改过 {len(d["renames"])} 次'
    legend = ''.join(f'<i style="background:var(--h{i})"></i>' for i in range(6))
    return _page(
        'calendar',
        f'<div class="stack"><p class="kick rv">群聊日历 · {note}</p>'
        '<div class="spot rv" style="--d:1" aria-live="polite"><div class="col">'
        f'<h2 id="spot-title">{_md(first)} · {peaks[first]["weekday"]}</h2>'
        f'<div><b id="spot-total">{_n(peaks[first]["value"])}</b> 条消息</div></div>'
        f'<div class="spot-info">{"".join(scenes)}<div id="spot-memo" hidden></div></div></div>'
        f'<div class="spot-picks rv" style="--d:2" role="group" aria-label="选择高峰日">高峰日 {"".join(picks)}</div>'
        f'<div class="hm-box rv" style="--d:3;--weeks:{weeks}"><div class="hm-mo">{labels}</div>'
        f'<div class="hm" id="hm" role="group" aria-label="按日期查看消息">{"".join(cells)}</div>'
        '<div class="hm-foot"><span class="hm-read" id="hm-read">点选日期查看当天，拖选可统计一段时间。</span>'
        f'<span class="hm-legend hide-p">少{legend}多</span></div></div></div>',
    )


def _days(c: _Ctx) -> str:
    days = c.d['topDays']
    if len(days) < 2:
        return ''
    rows = []
    for i, day in enumerate(days):
        words = '、'.join(day.get('words') or [])
        who = '、'.join((u['name'] for u in day['top'][:3]))
        pile = ''.join((c.av(u.get('user'), u['name'], 'a-xs') for u in day['top'][:3]))
        line = f'聊得最多的词：{_e(words)}' if words else f'{day["people"]} 人参与'
        rows.append(
            f'<li class="rv" style="--d:{2 + i}"><div class="dt">{_e(day["date"][5:].replace("-", "."))}<small>{_e(day["weekday"])} · {day["people"]} 人说话</small></div><div class="ct">{_n(day["value"])}<small>条</small></div><div class="wd ell">{line}<span class="ell">主力：{_e(who)}</span></div><div class="pile">{pile}</div></li>'
        )
        continue
    body = (
        '<div class="stack">'
        + _head('名场面', f'{_span(c, "这一年")}最热闹的 {len(days)} 天')
        + f'<ol class="days grow1" style="margin-top:calc(var(--s)*28)">{"".join(rows)}</ol></div>'
    )
    return _page('days', body)


def _rhythm(c: _Ctx) -> str:
    d = c.d
    hours, weekdays, ov = d['hours'], d['weekdays'], d['overview']
    if not ov['total']:
        return ''
    peak = hours.index(max(hours))
    weekday = '一二三四五六日'[weekdays.index(max(weekdays))]
    facts = (
        (f'周{weekday}', '消息最多的一天'),
        (f'{ov["weekdayShare"]}%', '周一到周五'),
        (f'{ov["workShare"]}%', '每天 9 至 18 点'),
        (f'{sum(hours[:5]) / ov["total"]:.1%}', '凌晨 0 至 5 点'),
    )
    metrics = ''.join(f'<span><b>{n}</b>{label}</span>' for n, label in facts)
    return _page(
        'rhythm',
        _head('群聊作息', f'每天 <em>{peak:02d}:00</em>，群里最热闹')
        + f'<div id="horizon" data-heat="{d["heat"]}"></div>'
        + f'<div class="time-facts rv" style="--d:3">{metrics}</div>',
    )


_KING_LABELS = (
    ('image', '发图最多', '张'),
    ('emoji', '表情包最多', '个'),
    ('quote', '最爱引用回复', '次'),
    ('link', '分享链接最多', '条'),
    ('video', '发视频最多', '个'),
    ('voice', '语音最多', '条'),
)


def _mix(c: _Ctx) -> str:
    mix = sorted(c.d['mix'], key=(lambda m: -m['value']))
    total = sum((m['value'] for m in mix))
    if not total:
        return ''
    first = mix[0]
    share = first['value'] / total * 100
    segs = ''.join(
        (
            f'<i class="k{min(i, 5)}" style="width:{_pct(m["value"], total):.2f}%" title="{_e(m["label"])} {m["value"]:,}"></i>'
            for i, m in enumerate(mix)
        )
    )
    legend = ''.join(
        (
            f'<li><i class="k{min(i, 5)}"></i><span>{_e(m["label"])}</span><b>{_n(m["value"])}</b></li>'
            for i, m in enumerate(mix[:8])
        )
    )
    kings = c.d['kindKings']
    king_html = ''.join(
        (
            f'<div class="king">{c.av(kings[k].get("user"), kings[k]["name"], "a-s")}<div><span>{label}</span><b class="ell">{_e(kings[k]["name"])}</b><span>{_n(kings[k]["value"])} {unit}</span></div></div>'
            for k, label, unit in _KING_LABELS
            if kings.get(k)
        )
    )
    body = (
        '<div class="split summary"><div class="col">'
        + _head('大家都在发什么', f'{_e(first["label"])}，占了')
        + f'<div class="big rv" style="--d:2;{_fit(f"{share:.1f}%")}" data-count="{share:.1f}" data-dec="1" data-suf="%">{share:.1f}%</div><p class="note rv" style="--d:3">一共 {len(mix)} 种消息。</p></div><div class="col rv" style="--d:2"><div class="mixbar">{segs}</div><ul class="legend">{legend}</ul>'
        + (f'<div class="kings">{king_html}</div>' if king_html else '')
        + '</div></div>'
    )
    return _page('mix', body)


def _words(c: _Ctx) -> str:
    words = c.d['words'][:26]
    if len(words) < 3:
        return ''
    weights = [float(w.get('weight') or (w.get('count') or 0)) for w in words]
    hi, lo = max(weights) or 1, min(weights)
    spans = []
    for i, (w, wt) in enumerate(zip(words, weights)):
        ratio = (wt - lo) / (hi - lo) if hi > lo else 1
        size = 22 + 74 * math.sqrt(max(0.0, ratio))
        spans.append(
            (
                i,
                f'<span class="w{i % 4} rv" style="--f:{_u(round(size, 1))};--d:{min(i, 12) * 0.5:g}" title="{w["count"]:,} 次">{_e(w["word"])}</span>',
            )
        )
    order = sorted(spans, key=(lambda s: s[0]))
    left, right = [], []
    for j, item in enumerate(order):
        (left if j % 2 else right).append(item[1])
    cloud = ''.join(reversed(left)) + ''.join(right)
    top = words[0]
    body = (
        '<div class="stack">'
        + _head('年度热词', f'群里说得最多的词是「<em>{_e(top["word"])}</em>」，一共 {_n(top["count"])} 次')
        + f'<div class="cloud">{cloud}</div></div>'
    )
    return _page('words', body)


def _phrases(c: _Ctx) -> str:
    phrases, repeats = c.d['commonPhrases'], c.d['repeats']
    if not repeats and not phrases:
        return ''
    items = ''.join(
        (
            f'<li class="rv" style="--d:{2 + i * 0.5:g}"><span class="tx ell">{_e(p["text"])}</span><span class="ct">{_n(p["value"])} 次</span></li>'
            for i, p in enumerate(phrases[:10])
        )
    )
    echo = ''
    if repeats:
        parts = '、'.join((f'「<b>{_e(r["text"])}</b>」{r["runs"]} 轮' for r in repeats[:4]))
        echo = f'<p class="echo rv" style="--d:6">复读现场（至少两人连发三条相同短句）：{parts}</p>'
    body = (
        '<div class="stack">'
        + _head('这句我熟', '群里常说的话')
        + (f'<ul class="phr">{items}</ul>' if items else '')
        + echo + '</div>'
    )
    return _page('phrases', body)


def _emoji(c: _Ctx) -> str:
    emoji = c.d['bracketEmoji']
    if len(emoji) < 2:
        return ''

    def pic(code: str, size: int) -> str:
        uri = c.emoji.get(code, '')
        if uri.startswith('data:image/'):
            return f'<img class="emo-img" style="--e:{_u(size)}" src="{_e(uri)}" alt="{_e(code)}"/>'
        return f'<span class="emo-txt">{_e(code)}</span>'

    top = emoji[0]
    rest = ''.join(
        (
            f'<figure class="rv" style="--d:{2 + i * 0.5:g}">{pic(e["code"], 64)}<figcaption><b>{_n(e["value"])}</b>{_e(e["code"])}</figcaption></figure>'
            for i, e in enumerate(emoji[1:9])
        )
    )
    body = (
        '<div class="split summary"><div class="col">'
        + _head('微信表情', f'用得最多的表情是 <em style="white-space:nowrap">{_e(top["code"])}</em>')
        + f'<div class="emo-hero rv" style="--d:2">{pic(top["code"], 168)}{_big(top["value"], "次", d=None)}</div></div><div class="col"><div class="emo-grid">{rest}</div></div></div>'
    )
    return _page('emoji', body)


def _popular(c: _Ctx) -> str:
    mentions, quotes = c.d['mentions'], c.d['quotes']
    lead = mentions['recv'][0] if mentions['recv'] else quotes['recv'][0] if quotes['recv'] else None
    if not lead:
        return ''
    what = '被 @ ' if mentions['recv'] else '被引用回复'

    def board(title: str, rows: list[dict[str, Any]], d: int) -> str:
        if not rows:
            return ''
        best = rows[0]['value'] or 1
        items = ''.join(
            (
                f'<li><span class="no">{i + 1:02d}</span>{c.av(r.get("user"), r["name"], "a-xs")}<span class="who"><span class="nm ell">{_e(r["name"])}</span><span class="tr"><i style="width:{_pct(r["value"], best):.1f}%"></i></span></span><span class="vl">{_n(r["value"])}<small>次</small></span></li>'
                for i, r in enumerate(rows[:5])
            )
        )
        return f'<div class="rv" style="--d:{d}"><p class="sub-h">{_e(title)}</p><ol class="rank compact">{items}</ol></div>'

    boards = board('被 @ 最多', mentions['recv'], 2) + board('被引用回复最多', quotes['recv'], 3)
    extra = f'@所有人 一共 {mentions["all"]:,} 次。' if mentions.get('all') else ''
    body = (
        '<div class="split summary"><div class="col">'
        + _head('人气', f'群里{what}最多的人，<br/>是 <em>{_e(lead["name"])}</em>')
        + f'<div class="hero-who rv" style="--d:2">{c.av(lead.get("user"), lead["name"], "a-l")}{_big(lead["value"], "次", "mid", None)}</div>'
        + (f'<p class="note rv" style="--d:3">{extra}</p>' if extra else '')
        + f'</div><div class="col" style="gap:calc(var(--s)*30)">{boards}</div></div>'
    )
    return _page('popular', body)


def _pairs(c: _Ctx) -> str:
    pairs = c.d['pairs']
    if not pairs:
        return ''
    p = pairs[0]
    rows = ''.join(
        (
            f'<li class="rv" style="--d:{3 + i}"><span class="pile">{c.av(x.get("ua"), x["a"], "a-xs")}{c.av(x.get("ub"), x["b"], "a-xs")}</span><span class="nm ell">{_e(x["a"])} × {_e(x["b"])}</span><span class="vl">{_n(x["value"])}<small>次</small></span></li>'
            for i, x in enumerate(pairs[1:6])
        )
    )
    body = (
        '<div class="split"><div class="col">'
        + _head('最佳搭档', f'<em>{_e(p["a"])}</em> 和 <em>{_e(p["b"])}</em><br/>最聊得来')
        + f'<p class="note rv" style="--d:2">一个人说完，另一个 90 秒内接话，{_span(c)}一共 <b>{_n(p["value"])}</b> 次。</p></div><div class="col"><div class="rv" style="--d:2"><div class="duo">{c.av(p.get("ua"), p["a"], "a-xl")}<span class="x">×</span>{c.av(p.get("ub"), p["b"], "a-xl")}</div></div>'
        + (f'<ul class="pairs" style="margin-top:calc(var(--s)*40)">{rows}</ul>' if rows else '')
        + '</div></div>'
    )
    return _page('pairs', body)


def _red(c: _Ctx) -> str:
    red = c.d['redPackets']
    if not red['total'] or not red['top']:
        return ''
    boss = red['top'][0]
    best = boss['value'] or 1
    rows = ''.join(
        (
            f'<li class="rv" style="--d:{2 + i}"><span class="no">{i + 2:02d}</span>{c.av(r.get("user"), r["name"], "a-s")}<span class="who"><span class="nm ell">{_e(r["name"])}</span><span class="tr"><i style="width:{_pct(r["value"], best):.1f}%"></i></span></span><span class="vl">{_n(r["value"])}<small>个</small></span></li>'
            for i, r in enumerate(red['top'][1:7])
        )
    )
    transfers = f'另外还有 {red["transfers"]:,} 笔转账。' if red.get('transfers') else ''
    body = (
        '<div class="split"><div class="col">'
        + _head('红包', f'{_span(c, "这一年")}，群里发了')
        + _big(red['total'], '个红包')
        + f'<div class="hero-who rv" style="--d:3">{c.av(boss.get("user"), boss["name"], "a-m")}<div><div class="nm">{_e(boss["name"])}</div><div class="sub">发得最多，{_n(boss["value"])} 个。{_e(transfers)}</div></div></div></div><div class="col"><ol class="rank">{rows}</ol></div></div>'
    )
    return _page('red', body)


def _awards(c: _Ctx) -> list[str]:
    awards = c.d['awards']
    if not awards:
        return []
    pages = []
    chunks = [awards[i : i + 6] for i in range(0, len(awards), 6)]
    for n, chunk in enumerate(chunks):
        items = ''.join(
            (
                f'<li class="rv" style="--d:{2 + i * 0.5:g}">{c.av(a.get("user"), a["winner"], "a-m")}<span class="tt">{_e(a["title"])}</span><span class="wn ell">{_e(a["winner"])}</span><span class="dt" title="{_e(a["detail"])}">{_e(a["detail"])}</span></li>'
                for i, a in enumerate(chunk)
            )
        )
        title = '把这些称号颁给你们' if n == 0 else '还有这些'
        kick = '年度群像' + (f' · {n + 1}/{len(chunks)}' if len(chunks) > 1 else '')
        pages.append(
            _page(
                'awards',
                '<div class="stack">' + _head(_e(kick), _e(title)) + f'<ul class="aw">{items}</ul></div>',
            )
        )
    return pages


def _newcomers(c: _Ctx) -> str:
    nc = c.d['newcomers']
    if not nc['total']:
        return ''
    facts = []
    if nc['stillIn'] is not None and nc['resolved']:
        facts.append((f'{_n(nc["stillIn"])}<small>人</small>', '现在还在群里'))
    facts.append((f'{_n(nc["spoke"])}<small>人</small>', '年内有过发言'))
    methods = nc['methods']
    if methods['invite']:
        facts.append((f'{_n(methods["invite"])}<small>人</small>', '被群友拉进来'))
    if methods['qr']:
        facts.append((f'{_n(methods["qr"])}<small>人</small>', '扫码进群'))
    facts_html = ''.join(
        (
            f'<div class="fact rv" style="--d:{3 + i * 0.5:g}"><b>{v}</b><span>{_e(t)}</span></div>'
            for i, (v, t) in enumerate(facts[:4])
        )
    )
    right = []
    if len(nc['months']) > 1:
        shown = nc['months'][-12:]
        top = max((m['value'] for m in shown)) or 1
        peak = max(range(len(shown)), key=(lambda i: shown[i]['value']))
        cols = ''.join(
            (
                f'<div><b>{m["value"]}</b><i class="{"pk" if i == peak else ""}" style="--h:{_pct(m["value"], top):.1f}%"></i>{int(m["month"][5:7])}月</div>'
                for i, m in enumerate(shown)
            )
        )
        right.append(
            f'<div class="rv" style="--d:2"><p class="sub-h">每月进群</p><div class="mb">{cols}</div></div>'
        )
    if nc['inviters']:
        best = nc['inviters'][0]['value'] or 1
        rows = ''.join(
            (
                f'<li>{c.av(r.get("user"), r["name"], "a-xs")}<span class="who"><span class="nm ell">{_e(r["name"])}</span><span class="tr"><i style="width:{_pct(r["value"], best):.1f}%"></i></span></span><span class="vl">{_n(r["value"])}<small>人</small></span></li>'
                for r in nc['inviters'][:4]
            )
        )
        right.append(
            f'<div class="rv hide-p" style="--d:3"><p class="sub-h">拉人最多</p><ol class="rank compact nono">{rows}</ol></div>'
        )
    note = ''
    if nc['mostTalkative']:
        m = nc['mostTalkative'][0]
        note = f'年内发言最多的是 <b>{_e(m["name"])}</b>，年内说了 {_n(m["value"])} 条。'
    body = (
        '<div class="split"><div class="col">'
        + _head(f'新朋友 · {_span(c, "这一年")}', '从入群提示中找到')
        + _big(nc['total'], '人', 'mid')
        + (f'<p class="note rv" style="--d:3">{note}</p>' if note else '')
        + f'<div class="facts" style="margin-top:calc(var(--s)*24)">{facts_html}</div></div><div class="col" style="gap:calc(var(--s)*40)">{"".join(right)}</div></div>'
    )
    return _page('newcomers', body)


def _tile_map(places: list[dict[str, Any]]) -> str:
    counts = {p['name']: p['value'] for p in places if p['name'] in TILE_MAP}
    top = max(counts.values(), default=0)

    def level(value: int) -> int:
        if not value:
            return 0
        if top <= 5:
            return min(5, value)
        return 1 + min(4, int((value - 1) / top * 5))

    cells = []
    for name, (col, row) in TILE_MAP.items():
        value = counts.get(name, 0)
        lvl = level(value)
        inner = f'{_e(name)}<b>{value}</b>' if value else _e(name)
        cells.append(
            f'<div class="tile{" t" + str(lvl) if lvl else ""}" style="grid-column:{col + 1};grid-row:{row + 1}" title="{_e(name)} · {value} 人">{inner}</div>'
        )
    return f'<div class="tiles">{"".join(cells)}</div>'


def _region(c: _Ctx) -> str:
    region = c.d['region']
    if not region['known'] or not region['places']:
        return ''
    domestic = [p for p in region['places'] if p['name'] in DOMESTIC_PLACES]
    overseas = [p for p in region['places'] if p['name'] not in DOMESTIC_PLACES]
    lead = (domestic or overseas or [None])[0]
    title = f'群友最多来自 <em>{_e(lead["name"])}</em>' if lead else '群友来自这些地方'
    parts = [
        f'{_n(region["total"])} 位成员里，有 <b>{region["known"]}</b> 位在微信资料里公开了地区；没加好友的群友，本机通常看不到这一项。'
    ]
    if len(domestic) > 1:
        parts.append(f'其次是 {"、".join((_e(p["name"]) for p in domestic[1:3]))}。')
    if region.get('talk'):
        t = region['talk'][0]
        parts.append(f'最能聊的是来自 <b>{_e(t["name"])}</b> 的群友，一共 {_n(t["value"])} 条。')
    abroad = ''
    if overseas:
        abroad = (
            '<p class="abroad rv" style="--d:4">海外：'
            + '、'.join((f'<b>{_e(p["name"])}</b> {p["value"]}' for p in overseas[:6]))
            + '</p>'
        )
    big = _big(lead['value'], '人') if lead else ''
    body = (
        '<div class="split"><div class="col">'
        + _head('群友地图', title)
        + big
        + f'<p class="note rv" style="--d:3">{"".join(parts)}</p></div><div class="col rv" style="--d:2;align-items:center">{_tile_map(domestic)}{abroad}</div></div>'
    )
    return _page('region', body)


def _ending(c: _Ctx) -> str:
    d = c.d
    ov, rng, group = d['overview'], d['range'], d['group']
    facts = [(rng['days'], '天'), (ov['total'], '条消息'), (ov['people'], '位群友')]
    if d['redPackets']['total']:
        facts.append((d['redPackets']['total'], '个红包'))
    if d['newcomers']['total']:
        facts.append((d['newcomers']['total'], '位新朋友'))
    if d['revokesTotal']:
        facts.append((d['revokesTotal'], '次撤回'))
    facts_html = ''.join(
        (
            f'<div class="rv" style="--d:{2 + i * 0.5:g}"><b>{_n(v)}</b><span>{_e(t)}</span></div>'
            for i, (v, t) in enumerate(facts)
        )
    )
    words = d['words'][:3]
    tail = f'说得最多的是「{"」「".join((_e(w["word"]) for w in words))}」。' if words else ''
    faces = ''.join((c.av(f.get('user'), f.get('name'), 'a-s') for f in (d.get('faces') or [])[:24]))
    year = d.get('year')
    kick = f'{year} · 完' if year else '完'
    body = (
        '<div class="stack">'
        + _head(_e(kick), '谢谢每一位群友，<br/>' + ('明年继续聊' if c.d.get('year') else '我们继续聊'))
        + f'<div class="end-facts">{facts_html}</div>'
        + (f'<p class="note rv" style="--d:5">{tail}</p>' if tail else '')
        + (
            f'<div class="pile rv hide-p" style="--d:6;margin-top:calc(var(--s)*32)">{faces}</div>'
            if faces
            else ''
        )
        + f'<p class="meta rv" style="--d:7">{_e(group["name"])} · 数据来自本机聊天记录，在本机统计生成 · {_e(rng["first"] or rng["start"])} 至 {_e(rng["last"] or rng["end"])} · 生成于 {_e(d.get("generatedAt", ""))}</p></div>'
    )
    return _page('ending', body)


def _timeline(c: _Ctx) -> str:
    events = c.d['timeline']
    if not events:
        return ''
    names = {}
    for row in c.d['renames']:
        names.setdefault(row['date'], []).append(row['name'])
    labels = (('join', '入群通知'), ('leave', '离群通知'), ('revoke', '撤回'), ('pat', '拍一拍'))
    rows = []
    for day, counts in sorted(events.items()):
        changes = names.get(day, ())
        details = ['改名为「' + _e(name) + '」' for name in changes]
        if counts['rename'] and not changes:
            details.append(f'改名 {_n(counts["rename"])} 次')
        details.extend(f'{label} {_n(counts[kind])} 次' for kind, label in labels if counts[kind])
        rows.append(f'<li><time>{_e(_md(day))}</time><span>{"　·　".join(details)}</span></li>')
    return _page(
        'timeline',
        '<div class="stack">'
        + _head('群聊历史', '这一路的变化')
        + '<p class="note rv" style="--d:2">按已有系统提示逐日整理。入群和离群均按通知次数统计。</p>'
        f'<ol class="history rv" tabindex="0" style="--d:3">{"".join(rows)}</ol></div>',
    )


_BUILDERS: tuple[Callable[[_Ctx], Any], ...] = (
    _volume,
    _talkers,
    _me,
    _calendar,
    _days,
    _rhythm,
    _mix,
    _words,
    _phrases,
    _emoji,
    _popular,
    _pairs,
    _red,
    _awards,
    _timeline,
    _newcomers,
    _region,
)


def render_html(d: dict[str, Any], media: Optional[dict[str, Any]] = None) -> str:
    """``media``：``media.collect`` 的结果（头像、表情图），不传时头像显示名字首字。"""

    c = _Ctx(d, media)
    middle = []
    for build in _BUILDERS:
        out = build(c)
        if isinstance(out, list):
            middle.extend((p for p in out if p))
        elif out:
            middle.append(out)
    ending = _ending(c)
    total = len(middle) + 2
    pages = [_cover(c, total)] + middle + [ending]
    jump = '<button type="button" id="nav-history">时间线</button>' if d['timeline'] else ''
    return (
        f'<style>{_CSS}</style><div class="book"><div class="deck">{"".join(pages)}</div>'
        f'<nav class="nav" aria-label="翻页"><span class="nav-name ell">{_e(d["group"]["name"])} · 群聊年报</span>'
        f'<span class="nav-no" id="nav-no">01 / {total:02d}</span><span class="nav-track"><i id="nav-bar"></i></span>'
        f'{jump}<button type="button" id="nav-prev">↑ 上一页</button>'
        '<button type="button" id="nav-next">下一页 ↓</button></nav></div>'
    )
