export function mountReport(root, api) {
  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[ch])
  const num = n => Number(n).toLocaleString('zh-CN')
  const share = n => n&&n*100/report.total<.05?'＜0.1%':(n*100/report.total).toFixed(1)+'%'
  const pad = n => String(n).padStart(2,'0')
  const date = s => s ? Number(s.slice(5,7))+' 月 '+Number(s.slice(8,10))+' 日' : '—'
  const elapsed = n => n==null?'无样本':n>=60?Math.floor(n/60)+' 分 '+Math.floor(n%60)+' 秒':n+' 秒'
  const duration = n => n>=3600 ? Math.floor(n/3600)+' 小时 '+elapsed(n%3600) : elapsed(n)
  const offline=api.offline
  const path = {
    html:'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M10 12l-3 3 3 3M14 12l3 3-3 3',
    shuffle:'M3 6h2c6 0 7 12 13 12h3m-3-3 3 3-3 3M3 18h2q3 0 5-4m4-4q2-4 4-4h3m-3-3 3 3-3 3',
    pair:'M16 21v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2M13.5 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0M17 4a4 4 0 0 1 0 7.5M21 21v-2a4 4 0 0 0-3-3.8',
    left:'M20 12H4m7-7-7 7 7 7',right:'M4 12h16m-7-7 7 7-7 7',down:'m6 9 6 6 6-6',
    calendar:'M7 2v4M17 2v4M3 10h18M5 4h14q2 0 2 2v13q0 2-2 2H5q-2 0-2-2V6q0-2 2-2Z',
    lock:'M7 11V7a5 5 0 0 1 10 0v4M6 11h12q2 0 2 2v6q0 2-2 2H6q-2 0-2-2v-6q0-2 2-2Zm6 4v2',
    save:'M12 3v12m-5-5 5 5 5-5M4 15v4q0 2 2 2h12q2 0 2-2v-4',
    chat:'M4 16a9 9 0 1 1 4 4L3 21Z',
    sun:'M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2'
  }
  const icon = k => `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${path[k]}"/></svg>`
  const list = (n,fn) => Array.from({length:n},(_,i)=>fn(i)).join('')
  const btn = (action,label,css='',extra='') => `<button type="button" class="${css}" data-do="${action}" ${extra}>${label}</button>`
  const quiet = html => `<p class="note">${html}</p>`
  const metric = (label,value) => `<div class="metric"><small>${label}</small><strong>${value}</strong></div>`
  const tile = (title,html,cls='') => `<section class="tile ${cls}"><h3>${title}</h3>${html}</section>`
  const monthName = i => (i+1)+' 月'
  const days=['一','二','三','四','五','六','日']
  let years=[],friends=[],groups=[],groupYears=[],year,peer,mode=api.personalEnabled===false?'group':'personal',page=0,report,prior,serial=0,busy=false
  let pair=false, selectedDay='', saving=false
  const reduced=matchMedia('(prefers-reduced-motion: reduce)')
  const pool = () => (mode==='group'?groups:friends).filter(f=>f.years.includes(year))
  const trimmed = name => `<b class="name" title="${esc(name)}">${esc(name)}</b>`
  // Keep the final value as text. Only the individual digit strips move.
  function roll(value){
    return Array.from(num(value),(c,i)=>{
      if(c<'0'||c>'9')return c
      const steps=6+i%4
      const strip=Array.from({length:steps},(_,j)=>(+c+10+j-steps)%10).join('&#10;')
      return `<span class="digit"><span style="--steps:${steps};--i:${i}" data-strip="${strip}">${c}</span></span>`
    }).join('')
  }
  function paint(html) {
    root.innerHTML=html
    root.scrollTop=0
  }
  // Twelve etched arcs, a rising sun and three slowly drifting contour layers.
  function landscape(){
    const dots=list(37,i=>{
      const t=i*Math.PI/36,x=588+Math.cos(t)*178,y=281-Math.sin(t)*178
      return `<circle cx="${x}" cy="${y}" r="${i%3?.95:2.4}" fill="currentColor"/>`
    })
    const ridge=(k,curve)=>`<g class="ridge r${k}"><path d="${curve}V560H-60Z" fill="currentColor" opacity=".1"/>
      ${list(22,i=>`<path d="${curve}" fill="none" transform="translate(0 ${i*5.4})" opacity="${.54-i*.019}" stroke="currentColor" stroke-width=".86"/>`)}</g>`
    return `<svg class="scene" aria-hidden="true" viewBox="0 0 820 480" preserveAspectRatio="xMidYMid slice">
      <defs><linearGradient id="amber" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#ffb565"/><stop offset="1" stop-color="#f9d795" stop-opacity=".23"/></linearGradient></defs>
      <g class="sky">
        <circle cx="588" cy="281" r="204" fill="none" stroke="currentColor" opacity=".12"/>
        <g opacity=".5">${dots}</g>
        ${list(12,i=>`<circle cx="588" cy="281" r="${106+i*5.1}" fill="none" stroke="currentColor" opacity="${.03+i*.011}"/>`)}
        <circle class="sun" cx="588" cy="281" r="93" fill="url(#amber)"/>
        <path d="M521 146q7 0 9-10 1 10 9 10-8 1-9 10-2-9-9-10M675 92q6 0 7-8 1 8 7 8-6 1-7 8-1-7-7-8" fill="currentColor"/>
      </g>
      ${ridge(1,'M-60 390C112 275 182 458 364 360S644 192 880 297')}
      ${ridge(2,'M-60 448C180 304 346 443 550 342S768 226 880 226')}
      ${ridge(3,'M-60 413C132 370 278 414 419 437S731 276 880 338')}
    </svg>`
  }
  function home(){
    busy=false;report=prior=pickDay=null
    pair=mode==='pair'
    const group=mode==='group',specific=pair||group
    const label=group?'群聊':pair?'双人':'个人', pick=group?'选择群聊':'选择好友'
    const available=group?groupYears:years
    if(!available.includes(year))year=available[0]??years[0]??groupYears[0]
    if(!peer?.years.includes(year))peer=null
    api.homeControls({years:available.length?available:[year],year,mode,
      select:value=>{if(year!==value){year=value;home()}},
      selectMode:value=>{if(mode!==value){mode=value;peer=null;home()}}
    })
    const current=root.querySelector('.home')
    const shell=`<div class="shell home">
      <header><h1>年报</h1><slot name="mode"></slot></header>
      <div class="cover">
        ${current?'':landscape()}
        <div class="intro">
          <div class="kicker">MOECT <i></i> ANNUAL</div>
          <div class="year">${year}</div>
          <h2>${group?'群里的这一年':pair?'我们聊过的这一年':'这一年的对话'}</h2>
          <p>${group?'选一个群，重温最热闹的日子和群友的故事。':pair?'选一位好友，看看你们的聊天默契。':'从第一条消息，到最热闹的那一天。'}</p>
        </div>
      </div>
      <div class="options">
        <div><slot name="year"></slot></div>
        ${specific?btn('pick',icon('pair')+trimmed(peer?.display||pick)+icon('down'),'pick person','aria-label="'+pick+'"'):''}
        ${btn('start','生成'+label+'年报'+icon('right'),'primary start',!available.length||(specific&&!pool().length)?'disabled':'')}
      </div>
      <footer>${icon('lock')}${specific&&!pool().length?'这一年没有可统计的'+(group?'群聊':'好友私聊')+'，请切换年份。':group?
        '仅在本机生成，可能展示群名、成员昵称、头像和群里常说的短句。':'仅在本机分析当前快照。隐藏会话和系统消息不计入年报。'}</footer>
    </div>`
    if(!current){paint(shell);return}
    // Keep the landscape and mode switch mounted while editing the selection.
    const next=document.createElement('template')
    next.innerHTML=shell
    for(const sel of ['.intro','.options','footer']){
      current.querySelector(sel).replaceWith(next.content.querySelector(sel))
    }
  }
  const waiting = (title,sub,action) => paint(`<div class="center"><div class="spinner"></div><h2>${title}</h2>${quiet(sub)}${btn(action,'取消','soft')}</div>`)
  function problem(text,action='home'){
    busy=false
    paint(`<div class="center">${icon('calendar')}<h2>${esc(text)}</h2>${btn(action,action==='init'?'重新读取':'返回','soft')}</div>`)
  }
  let groupsLoaded=false
  async function init(){
    const run=++serial
    waiting('正在整理可选年份','仅查询当前归档中的会话和日期','stop')
    try{
      const result=await api.options()
      if(api.signal.aborted||serial!==run)return
      years=result.years;friends=result.friends;groups=result.groups||[]
      groupsLoaded=!!result.groups
      groupYears=[...new Set(groups.flatMap(g=>g.years))].sort((a,b)=>b-a)
      if(!years.length&&groupYears.length)mode='group'
      if(!years.length&&!groupYears.length)return problem('当前归档没有可统计的聊天记录','init')
      year=years[0];home()
    }catch(e){if(serial===run&&!api.signal.aborted)problem(e.message,'init')}
  }
  async function generate(friend,target=friend?(mode==='group'?'group':'pair'):'personal'){
    if(busy)return
    busy=true
    const run=++serial
    // Keep the originating scene in place on fast local reads.
    root.inert=true
    const pending=setTimeout(()=>{
      if(api.signal.aborted||serial!==run)return
      root.inert=false
      waiting('正在生成'+year+' 年的'+(target==='group'?'群聊':friend?'双人':'个人')+'年报','在本机统计，较大的归档需要一些时间。','cancel')
    },150)
    try{
      const result=await api.generate({year,mode:target,...(friend?{session:friend.username}:{})})
      if(api.signal.aborted||serial!==run)return
      busy=false
      if(!result.total&&!result.hasEvents)return problem('这个年份没有可统计的消息','back')
      report=result;mode=target;pair=target==='pair';peer=friend;page=0;selectedDay=''
      draw()
    }catch(e){if(serial===run&&!api.signal.aborted)problem(e.message,'back')}
    finally{
      clearTimeout(pending)
      if(serial===run){
        root.inert=false
        root.querySelector('.group-host')?.focus({preventScroll:true})
      }
    }
  }
  function back(){
    if(prior){
      report=prior.report;page=prior.page;selectedDay=prior.selectedDay;prior=null;mode='personal';pair=false;peer=null;draw()
    }else if(api.groupEnabled&&!groupsLoaded)init()
    else home()
  }
  function wave(values,width,height,max=Math.max(...values,1)){
    const step=width/values.length, y=v=>height+4-v*height/max
    return values.reduce((p,v,i)=>p+(i?` C${i*step} ${y(values[i-1])} ${i*step} ${y(v)} ${(i+.5)*step} ${y(v)}`:`M0 ${y(v)} H${step/2}`),'')+` H${width}`
  }
  // A point on the same year's chart doubles as a month selector.
  function showMonth(i){
    const count=report.months[i]
    root.querySelector('.summary').textContent=monthName(i)+'　'+num(count)+' 条，占全年 '+share(count)
    root.querySelectorAll('.bars button').forEach((b,j)=>b.setAttribute('aria-pressed',String(i===j)))
  }
  function panorama(){
    const pine=(x,y,h)=>`<path transform="translate(${x} ${y}) scale(${h/100})" d="M0-100L-12-70 -6-72 -21-44 -12-49 -29-21 -18-24 -36-1H36L18-25 29-21 11-49 21-44 5-72 12-70Z"/>`
    const trees=list(35,i=>{
      const x=565+i*13
      return pine(x,367-0.0004*(x-330)**2,12+((i*31)%37)*(i/40+.34))
    })
    const plane=(x,y,scale)=>`<g transform="translate(${x} ${y}) scale(${scale})"><g class="plane">
      <path d="M0 5L113-33 47 34 31 13Z" fill="#fffbee" stroke="#e8c083" stroke-width=".9"/>
      <path d="M31 13L113-33 38 18 36 37Z" fill="#df8955"/><path d="M36 37L38 18 47 34Z" fill="#994d35"/>
      <path d="M38 18L113-33 68 39Z" fill="#ffda94"/><path d="M0 5L113-33 31 13Z" fill="#fff"/>
    </g></g>`
    return `<svg class="journey" viewBox="0 0 1000 365" aria-hidden="true" preserveAspectRatio="xMaxYMid slice">
      <defs>
        <linearGradient id="sunset" x2="0" y2="1"><stop stop-color="#ffb164"/><stop offset="1" stop-color="#ffe2a7"/></linearGradient>
        <linearGradient id="lake" x2="0" y2="1"><stop stop-color="currentColor" stop-opacity=".16"/><stop offset="1" stop-color="currentColor" stop-opacity=".02"/></linearGradient>
      </defs>
      <g class="halo">
        <circle cx="750" cy="155" r="84" fill="url(#sunset)"/>
        ${list(4,i=>`<circle cx="750" cy="155" r="${99+i*14}" stroke="currentColor" opacity="${.21-.04*i}" fill="none" ${i===1?'stroke-dasharray="2 7"':''}/>`)}
      </g>
      <path fill="currentColor" opacity=".14" d="M0 269 Q300 145 460 172 T655 191 Q705 163 794 191 T1000 115V365H0Z"/>
      <path fill="currentColor" opacity=".21" d="M400 270 Q541 130 705 211 Q760 237 851 180T1000 141V365H400Z"/>
      <path fill="currentColor" opacity=".4" d="M200 270Q451 165 583 215T776 257Q887 184 1000 180V365H200Z"/>
      <path fill="var(--paper)" d="M310 261H1000V365H310Z"/>
      <path fill="url(#lake)" d="M310 261H1000V365H310Z"/>
      <g stroke="#ffba6e" opacity=".65" stroke-linecap="round">${list(16,i=>`<path d="M${700+13*Math.sin(i*4)+2*i} ${264+i*4}h${83-i*3+17*Math.cos(i)}"/>`)}</g>
      <g class="shore" fill="currentColor">${trees}<path d="M330 365Q665 365 1000 185V365Z"/></g>
      <path d="M418 248C579 151 701 240 660 267C618 295 553 219 765 115" pathLength="1" stroke="currentColor" fill="none" stroke-width="1.6" stroke-dasharray=".011 .012" class="trail"/>
      ${plane(748,100,.92)}${pair?plane(667,77,.59):''}
      <path d="M872 119q10-1 16 8 4-14 18-15M916 99q6 0 9 5 2-8 12-9M855 146q7-1 10 4 3-6 9-7" stroke="currentColor" fill="none" stroke-width="2"/>
    </svg>`
  }
  function stats(){
    const d=report,top=d.months.indexOf(Math.max(...d.months)),line=wave(d.months,960,72)
    const leading=pair?peer.display:d.topFriends[0]?.name
    const intro=pair?`和 ${trimmed(leading)} 的 ${d.activeDays} 天`:`这一年，聊了 ${d.activeDays} 天`
    const favorite=pair?d.pair.mutualDays+' 天':d.friends+' · '+d.groups
    const headline=pair?`你们最长连续聊了 <b>${d.streak.days}</b> 天。`:
      (leading?`最常聊的好友是 ${trimmed(leading)}。`:'')+`最长连续 <b>${d.streak.days}</b> 天有消息。`
    return `<section class="lead">
      ${panorama()}
      <div class="letter">
        <div class="kicker">MOECT <i></i> ${year}</div>
        <h2>${intro}</h2>
        <p class="total"><strong class="big" aria-label="${num(d.total)}" style="--figures:${num(d.total).length}">${roll(d.total)}</strong> 条消息</p>
        <div class="byline">${headline}</div>
        <div class="facts">${metric('我发出',num(d.sent))}${metric(pair?'对方发出':'我收到',num(d.received))}
        ${d.unknown?metric('方向未知',num(d.unknown)):''}${metric(pair?'双向聊天':'好友 · 群聊',favorite)}</div>
      </div></section>
      <section class="season">
        <div class="inline"><h3>十二个月的起伏</h3><span class="summary" aria-live="polite">${monthName(top)}最热闹，共 ${num(d.months[top])} 条</span></div>
        <div class="bars">
          <svg viewBox="0 0 960 80" preserveAspectRatio="none" aria-hidden="true">
            <defs><linearGradient id="tide" x2="0" y2="1"><stop stop-color="currentColor" stop-opacity=".28"/><stop offset="1" stop-color="currentColor" stop-opacity=".02"/></linearGradient></defs>
            <path d="${line}V80H0Z" fill="url(#tide)"/><path d="${line}" stroke="currentColor" stroke-width="1.8" fill="none" vector-effect="non-scaling-stroke"/>
          </svg>
          ${d.months.map((v,i)=>btn('bar:'+i,`<i style="--point:${(76-72*v/d.months[top])/80*100}%"></i><small>${monthName(i)}</small>`,'',`aria-label="${monthName(i)}，${num(v)} 条" aria-pressed="${i===top}"`)).join('')}
        </div>
      </section>
      <div class="dates"><span>年内首次　${esc(d.first)}</span><i></i><span>年内最后　${esc(d.last)}</span></div>
      ${d.retained?quiet('含 '+num(d.retained)+' 个未识别联系人的本地会话，单独计入总量。'):''}`
  }
  function cell(v,max,label){
    const title=label+' · '+num(v)+' 条'
    const style=`--level:${v?Math.round(19+81*Math.sqrt(v/max)):5}%`
    return `<i class="cell" title="${title}" style="${style}"></i>`
  }
  let pickDay
  function updateCalendar({first,last,end,range,sum,active,span}){
    selectedDay=end.dataset.d
    const day=first.dataset.d, until=last.dataset.d
    const weekday=days[(new Date(day).getUTCDay()+6)%7]
    const part=(s)=>s.slice(5).replace('-','.')
    const text=(key,value)=>{root.querySelector('.date-'+key).textContent=value}
    text('title',range?`选中 ${span} 天`:(day===report.peak.date?'年度高峰日':'星期'+weekday))
    text('value',range?part(day)+' — '+part(until):date(day))
    text('number',num(sum))
    text('share',range?`${active} 天有消息 · 占全年 ${share(sum)}`:sum?'占全年 '+share(sum):'这一天没有消息')
    const preview=root.querySelector('[data-do="dayPreview"]')
    if(preview)preview.hidden=range||!sum
  }
  function calendar(){
    const d=report,n=new Date(Date.UTC(year,1,29)).getUTCMonth()===1?366:365
    if(!d.days[selectedDay])selectedDay=d.peak.date
    const offset=(new Date(Date.UTC(year,0,1)).getUTCDay()+6)%7
    const count=Math.ceil((n+offset)/7),start=Date.UTC(year,0,1)
    const grid=list(n,i=>{
      const day=new Date(start+i*86400000).toISOString().slice(0,10),v=d.days[day]||0
      const style=`--level:${v?Math.round(19+81*Math.sqrt(v/d.peak.count)):5}%`
      return `<button class="cell${day===d.peak.date?' peak':''}" data-d="${day}" data-c="${v}" style="${style}" title="${day} · ${num(v)} 条" aria-label="${day}，${num(v)} 条" tabindex="${day===selectedDay?0:-1}"></button>`
    })
    const top=d.weekdays.indexOf(Math.max(...d.weekdays))
    return `<section class="ticket">
        <div class="stub"><small class="date-title"></small><h2 class="date-value"></h2></div>
        <div class="ticket-count" aria-live="polite"><strong class="date-number"></strong> 条消息<p class="date-share"></p></div>
        <div class="day-tools">${btn('peak','回到最高峰','mini')}
          ${d.activeDays>1?btn('shuffle',icon('shuffle')+'随机一天','mini'):''}
          ${pair&&!offline?btn('dayPreview',icon('chat')+'看当天会话','mini'):''}</div>
      </section>
      <section class="almanac"><div class="inline"><h3>全年聊天日历</h3><small>周${days[top]}最热闹 · ${num(d.weekdays[top])} 条</small></div>
        <div class="labels">${list(12,i=>`<span>${monthName(i)}</span>`)}</div>
        <div class="calendar" role="group" aria-label="选择日期或拖选一段时间" style="--weeks:${count}">${list(offset,()=>'<i></i>')}${grid}</div>
        <div class="legend"><span>点选某天，或拖动选取一段时间</span>少 ${[0,1,3,6,10].map(v=>cell(v,10,'色阶')).join('')} 多</div>
      </section>
      <div class="run"><div><small>最长连续</small><h2>${d.streak.days} 天</h2></div>
        <div class="run-track">${list(36,i=>`<i style="--i:${i}"></i>`)}</div>
        <div><small>全年活跃 ${d.activeDays} 天</small><p>${date(d.streak.start)}${d.streak.days>1?' 至 '+date(d.streak.end):''}</p></div></div>`
  }
  function rhythm(){
    const d=report, peak=d.hours.indexOf(Math.max(...d.hours))
    const late=peak<5||peak>=22
    const label=late?'夜深了，话还没说完':peak<10?'清晨，消息先醒了':peak<14?'正午，消息开始热闹起来':peak<18?'午后，聊天正当时':'入夜，聊兴正浓'
    const hottest=Math.max(...d.heatmap.flat(),1)
    const strongest=counts=>counts.some(Boolean)?pad(counts.indexOf(Math.max(...counts)))+':00':'—'
    return `<div class="opening"><h2>${label}</h2>${quiet(`北京时间，凌晨 0 点至 6 点共收发 ${num(d.night)} 条，占全年 ${share(d.night)}。`)}</div>
      <div class="horizon"></div>
      ${pair?`<div class="clock-pair">${d.pair.hours.map((hours,i)=>metric(i?'对方常聊时段':'我的常聊时段',strongest(hours))).join('')}
        <svg viewBox="0 0 480 76" preserveAspectRatio="none" aria-label="两人各小时发言量">${d.pair.hours.map((row,i)=>`<path d="${wave(row,480,64,Math.max(...d.pair.hours.flat(),1))}" fill="none" stroke="${i?'#dc8955':'var(--tone)'}" stroke-width="2" vector-effect="non-scaling-stroke" pathLength="1"/>`).join('')}</svg></div>`:''}
      <details class="matrix"><summary>查看一周作息热力图</summary><div class="heat"><span></span>${list(24,i=>`<small>${i%3?'':pad(i)}</small>`)}
        ${list(7,i=>`<small>周${days[i]}</small>`+list(24,j=>cell(d.heatmap[i][j],hottest,'周'+days[i]+' '+pad(j)+':00')))}</div></details>`
  }
  function seal(name,uid){
    const src=uid&&report.portraits?.[uid]
    if(src)return `<img class="seal" src="${esc(src)}" alt="">`
    const initial=Array.from(name.trim())[0]||'·'
    return `<i class="seal" aria-hidden="true" style="--hue:${initial.codePointAt(0)*23%360}">${esc(initial)}</i>`
  }
  function leaders(title,rows,group){
    return tile(title,rows.length?rows.map((r,i)=>`<div class="rank" style="--i:${i};--size:${r.count/rows[0].count}">
      <small>${pad(i+1)}</small>${seal(r.name,r.username)}<span>${trimmed(r.name)}<small>${num(r.count)} 条 · ${r.days} 天</small></span>
      ${offline?'':btn((group?'group:':'friend:')+i,icon('chat'),'round','title="预览会话" aria-label="预览会话"')}
      ${offline?'':group?(api.groupEnabled&&groupsLoaded?btn('room:'+i,'群聊年报','mini'):''):btn('dual:'+i,'双人年报','mini')}
    </div>`).join(''):quiet('这一年没有相关记录'),'chart-list')
  }
  function company(){
    return `<div class="opening"><h2>常常说话的人</h2>${quiet('按全年消息总数排序，群聊包含所有成员的消息。')}</div>
      <div class="duo roster">${leaders('好友',report.topFriends,false)}${leaders('群聊',report.topGroups,true)}</div>`
  }
  function ties(){
    const {longest,mutual,streak,quieter}=report.bonds
    const awards=[
      ['长久相伴',longest,`聊天的日子最多，全年共 ${longest?.days} 天。`],
      ['有来有往',mutual,`有 ${mutual?.days} 天，你们都发过消息。`],
      ['连续打卡',streak,`最长连续 ${streak?.days} 天有消息。`],
      ['深夜守夜人',report.nightFriend,`凌晨 0 点到 6 点，私聊了 ${num(report.nightFriend?.count)} 条消息。`],
      ['秒回搭档',report.bestFriend,`你接话 ${num(report.bestFriend?.count)} 次，综合往来数量和回复速度选出。`],
      ['下半年安静了一些',quieter,`上半年 ${num(quieter?.before)} 条，下半年 ${num(quieter?.after)} 条，消息降幅最大。`]
    ].filter(([,who])=>who)
    return `<div class="opening"><h2>那些陪你走过这一年的人</h2>${quiet('按私聊记录统计，聊天记录缺失也会影响天数和前后变化。')}</div>
      ${awards.length?`<div class="badges">${awards.map(([label,who,detail],i)=>`<section style="--i:${i}" class="${who===report.nightFriend?'nocturne':''}">
        <small>${label}</small>${seal(who.name,who.username)}${trimmed(who.name)}<p>${detail}</p>
      </section>`).join('')}</div>`:quiet('这一年没有可统计的私聊。')}`
  }
  function closest(){
    return `<div class="opening"><h2>每个月，和谁聊得最多？</h2>${quiet(offline?'按每月的私聊消息数统计。':'选择有记录的月份，打开与当月常聊好友的双人年报。')}</div>
      <div class="wall">${report.monthlyFriends.map((r,i)=>{
        const content=`<small>${pad(i+1)} 月</small>${r?seal(r.name,r.username)+trimmed(r.name)+`<span>${num(r.count)} 条</span>`:'<span>—</span>'}`
        return offline||!r?`<div style="--i:${i}">${content}</div>`:btn('month:'+i,content,'',`style="--i:${i}"`)
      }).join('')}</div>
      <div class="duo">${report.fastFriends.map((r,i)=>tile(i?'回我最快的好友':'我回复最快的好友',r?`<div class="inline">${trimmed(r.name)}<strong>${elapsed(r.seconds)}</strong></div>`:quiet('可统计的对话不足'))).join('')}</div>
      ${quiet('按双方交替发言的间隔中位数比较，仅含 30 分钟内的回复，每个方向至少 5 次。')}`
  }
  function exchange(){
    const d=report,p=d.pair
    const rows=[
      ['发出的消息',[d.sent,d.received],' 条'],
      ['发出的字数',p.characters,' 字'],
      ['主动开口',p.initiated,' 天'],
      ['先开新话题',p.openers,' 次'],
      ['回复用时中位数',p.replySeconds,'']
    ]
    return `<section class="dialogue">
      <div class="partners">
        <div>${seal('我')}<b>我</b></div>
        <div class="connection">
          <svg viewBox="0 0 460 100" preserveAspectRatio="none" aria-hidden="true">
            <path d="M0 52 C120 -56 302 150 460 48" pathLength="1"/>
            <path d="M0 48 C120 156 302 -50 460 52" pathLength="1"/>
          </svg>
          <span><strong>${roll(p.mutualDays)}</strong> 天有来有回</span>
        </div>
        <div>${seal(peer.display,peer.username)}${trimmed(peer.display)}</div>
      </div>
      <div class="balance">${rows.map(([label,[a,b],unit],i)=>{
        const known=a!=null&&b!=null&&a+b>0
        const fmt=v=>unit?num(v)+unit:elapsed(v)
        return `<div class="comparison" style="--i:${i}">
          <b>${fmt(a)}</b><small>${label}</small><b>${fmt(b)}</b>
          <span>${known?`<i style="width:${100*a/(a+b)}%"></i>`:''}</span>
        </div>`
      }).join('')}</div>
      ${quiet('每天第一条消息计为主动开口。间隔一小时后再发言视作新话题。回复用时仅统计 30 分钟内双方交替发言的间隔。')}
      <div class="dates"><span>年内首次　${esc(d.first)}</span><i></i><span>年内最后　${esc(d.last)}</span></div>
    </section>
    ${offline?'':`<div class="actions">${btn('preview',icon('chat')+'预览会话','soft')}${btn('export',icon('save')+'导出这一年的会话','soft')}</div>`}`
  }
  function wordKey(index){
    const deck=root.querySelector('.typewriter')
    const keys=deck.querySelectorAll('[data-do^="key:"]')
    const row=[...report.words,...report.emojis][index]
    keys.forEach((key,i)=>key.setAttribute('aria-pressed',i===index))
    const display=deck.querySelector('output')
    display.innerHTML=`<b>${esc(row.word)}</b><span>${pair?'共同使用':'出现'} <strong>${num(row.count)}</strong> 次</span>`
    if(!reduced.matches)display.animate([{opacity:.15,transform:'translateY(10px)'},{opacity:1,transform:'none'}],{duration:320,easing:'cubic-bezier(.15,.9,.23,1.14)'})
  }
  function language(){
    const d=report
    const keys=[...d.words,...d.emojis]
    const samples=keys.length?`<section class="typewriter">
      <div class="machine-label"><span>MOECT</span><i></i>${year}</div>
      <output aria-live="polite"></output>
      <div class="keyrow">${keys.map((r,i)=>btn('key:'+i,`<b>${esc(r.word)}</b><small>× ${num(r.count)}</small>`,'',`style="--i:${i}"`)).join('')}</div>
    </section>`:quiet(pair?'没有匹配到双方都用过的词语和表情。':'没有匹配到常用词或表情。')
    return `<div class="opening"><h2>${pair?'我们共同的口头禅':'常挂在嘴边的话'}</h2>${quiet((pair?'统计双方都用过的表达，次数相加。':'仅统计自己发送的内容。')+'匹配本地词表和文本表情，不展示聊天原文。')}</div>
      ${samples}
      <div class="duo">${d.styles.map((s,i)=>tile(i?'对方的表情印记':'我的表情印记',
        '<h2>'+esc(s.persona||'暂无记录')+'</h2>'+quiet('发出 '+num(s.stickers)+' 个表情包，文字里用了 '+num(s.expressions)+' 次表情。'+
        (s.peakHour==null?'':'有 '+s.stickerDays+' 天在斗图，最爱在 '+pad(s.peakHour)+' 点发。'))+
        (pair?`<div class="echo">${[...d.pair.words[i].slice(0,3),...d.pair.emojis[i].slice(0,2)].map(r=>`<span>${esc(r.word)} × ${num(r.count)}</span>`).join('')}</div>`:''))).join('')}
        ${pair?'':tile('一条消息能有多长？','<h2>'+num(d.styles[0].longest)+' 字</h2>'+quiet('这是今年你发出的最长一条文字或引用回复。'))}</div>`
  }
  const posterHint = () => pair ? '海报画面只保留年份和统计数字，文件名包含对方的显示名。' : '海报只保留年份和统计数字，不包含姓名、头像和聊天内容。'
  function studioAction(arg){
    const desk=root.querySelector('.studio-desk')
    if(arg==='book'){
      const book=desk.querySelector('.studio-book'),open=book.getAttribute('aria-expanded')!=='true'
      book.setAttribute('aria-expanded',String(open))
      book.querySelector('.studio-hint').textContent=open?'合上年鉴':'翻开年鉴'
      book.querySelector('.studio-leaf').setAttribute('aria-hidden',String(!open))
      return
    }
    const keys=desk.querySelectorAll('.studio-key')
    if(keys[arg].getAttribute('aria-pressed')==='true')return
    keys.forEach((key,i)=>key.setAttribute('aria-pressed',String(i===+arg)))
    desk.querySelectorAll('.studio-track').forEach((track,i)=>track.hidden=i!==+arg)
    if(!reduced.matches)desk.querySelectorAll('.studio-reel').forEach(el=>{
      el.animate([{transform:'rotate(0turn)'},{transform:'rotate(1turn)'}],{duration:980,easing:'cubic-bezier(.18,.67,.22,1)'})
    })
  }
  function studioDeck(d){
    const c=d.calls
    const tracks=[
      ['收发',num(d.total)+' 条消息','发出 '+num(d.sent)+' 条 · 收到 '+num(d.received)+' 条'+(d.unknown?' · 方向未知 '+num(d.unknown)+' 条':'')],
      ['文字',num(d.characters)+' 字',d.styles.map((s,i)=>(i?'对方':'我')+'写了 '+num(s.characters)+' 字').join(' · ')]
    ]
    for(const [i,s] of d.styles.entries()){
      if(s.voices)tracks.push([i?'对方语音':pair?'我的语音':'语音',num(s.voices)+' 条语音',
        (i?'对方':'我')+'发出 · '+(s.timed?num(s.timed)+' 条有时长记录，共 '+duration(s.voiceSeconds):'没有可统计的语音时长')])
    }
    if(c.count)tracks.push(['通话',duration(c.seconds),(pair?'双人':'私聊')+'通话有时长记录 '+num(c.count)+' 次，最长 '+duration(c.longest)])
    const start=tracks.length>2?2:0
    return `<section class="studio-deck" aria-label="消息统计磁带机">
      <div class="studio-model" aria-hidden="true"><i></i> MOECT · STEREO <span></span> M-${d.year}</div>
      <div class="studio-lcd" aria-live="polite" aria-atomic="true">${tracks.map(([,total,detail],i)=>
        `<div class="studio-track" ${i===start?'':'hidden'}><div><b>${total}</b><span>TR ${pad(i+1)}</span></div>${detail}</div>`).join('')}
      </div>
      <div class="studio-tape" aria-hidden="true"><i class="studio-reel"></i><span></span><i class="studio-reel"></i></div>
      <div class="studio-keys">${tracks.map(([label],i)=>btn('studio:'+i,label,'studio-key',`aria-pressed="${i===start}"`)).join('')}</div>
    </section>`
  }
  function archive(){
    const d=report, title=pair?'我们说过的话':'我说过的话'
    const peak=Math.max(1,...d.months)
    return `<div class="studio-wrap"><section class="studio-desk">
      <div class="studio-volume">
        ${btn('studio:book',`<span class="studio-binding">
          <span class="studio-leaf" aria-hidden="true">最长的一条${d.styles.map((s,i)=>`<b>${i?'对方':'我'} · ${num(s.longest)} 字</b>`).join('')}</span>
          <span class="studio-cover" aria-hidden="true"><span>MOECT</span><strong>${title}</strong>
            <svg viewBox="0 0 100 68" fill="none" stroke="currentColor" stroke-width="1.15">
              <circle cx="50" cy="24" r="16" fill="currentColor" stroke="none"/>
              ${d.months.map((n,i)=>`<path d="M0 ${41+i*2.2}Q 25 ${41+i*2.2-22*Math.sqrt(n/peak)} 50 ${41+i*2.2} T100 ${41+i*2.2}"/>`).join('')}
            </svg>${d.year}</span>
        </span><span class="studio-hint">翻开年鉴</span>`,'studio-book','aria-expanded="false"')}
        <div class="studio-data"><h2>这一年，收发了</h2>
          <p><strong aria-label="${num(d.characters)}">${roll(d.characters)}</strong> 字</p>
          ${d.styles.map((s,i)=>`<div>${i?'对方':'我'}写下的 ${num(s.characters)} 字<b>约 ${num(s.paper.sheets)} 张 A4 纸 · ${esc(s.paper.heightText)}</b></div>`).join('')}
          <small>含文字和引用回复，按每页 1,700 字估算</small>
        </div>
      </div>
      ${studioDeck(d)}
    </section></div>
    ${tile('消息类型',`<div class="studio-kinds">${d.types.map(({label,count},i)=>`<div class="kind">
      <span>${esc(label)}</span><div><i style="--i:${i};width:${count/d.types[0].count*100}%"></i></div>
      <b>${num(count)}</b><small>${share(count)}</small></div>`).join('')}</div>`)}
    <div class="actions">${btn('save',icon('save')+(pair?'保存统计海报':'保存匿名海报'),'primary')}</div>
    ${quiet(posterHint())}`
  }

  // A personal closing page, derived only from the selected year's counts.
  function keepsake(){
    const d=report,h=d.hours.indexOf(Math.max(...d.hours))
    const names=pair?['深夜电台','日出搭档','早安搭子','午间碰头','午后茶友','黄昏同路人','晚间放映室','睡前加时赛']:['夜航员','追光的人','早间播报员','午间来信','午后茶客','日落收藏家','晚间放映员','月光常客']
    const name=names[h<5?0:h<7?1:h<11?2:h<14?3:h<17?4:h<19?5:h<22?6:7]
    const maximum=Math.max(...d.months)
    const stars=d.months.map((n,i)=>{
      const angle=(i-2)*Math.PI/6, r=82+60*Math.sqrt(n/maximum)
      return [174+Math.cos(angle)*r,174+Math.sin(angle)*r]
    })
    const constellation=`<svg viewBox="0 0 348 348" aria-hidden="true" class="constellation">
      ${[82,112,142].map(r=>`<circle cx="174" cy="174" r="${r}" fill="none" stroke="currentColor" stroke-dasharray="2 5" opacity=".27"/>`).join('')}
      <polygon points="${stars.join(' ')}" fill="currentColor" fill-opacity=".07" stroke="currentColor" stroke-opacity=".64" pathLength="1"/>
      ${stars.map(([x,y],i)=>`<g style="--i:${i}">
        <circle cx="${x}" cy="${y}" r="${d.months[i]?5:2}" fill="currentColor"/>
        <text x="${x+(x-174)*.15}" y="${y+(y-174)*.15+4}" text-anchor="middle" fill="currentColor" font-size="11">${pad(i+1)}</text>
      </g>`).join('')}
      <g class="orbit"><path d="M174 121 Q177 171 227 174 Q177 177 174 227 Q171 177 121 174 Q171 171 174 121Z" fill="currentColor"/></g>
    </svg>`
    return `<section class="keepsake">
      <div><div class="kicker">MOECT <i></i> ${year}</div>
        <p>${pair?'你们的':'你的'}年度聊天印记</p><h2>${name}</h2>
        <p>${pad(h)}:00 到 ${pad(h)}:59，一共 ${num(d.hours[h])} 条消息。<br>这一年，${pair?'你们':'你'}在这个时段最活跃。</p>
        <small>${date(d.peak.date)}格外热闹，一天聊了 ${num(d.peak.count)} 条。</small>
      </div>${constellation}
    </section>
    <div class="postnote">${quiet('十二个点对应一到十二月。离中心越远，那个月的消息就越多。')}${btn('poster','预览全景海报'+icon('right'),'soft','aria-expanded="false"')}</div>
    <section class="print" hidden></section>`
  }
  function chapters(){
    return [['总览',stats],['日历',calendar],['作息',rhythm],...(pair?[['默契',exchange]]:[['常聊',company],['陪伴',ties],['每月',closest]]),['词语',language],['构成',archive],['印记',keepsake]]
  }
  function drawGroup(){
    const tools=offline?'':btn('back',icon('left'),'round','aria-label="返回"')+
      '<div class="who">'+year+' · '+esc(report.display)+' 的群聊年报</div>'+
      btn('preview',icon('chat')+'预览','soft')+btn('export',icon('save')+'导出会话','soft')+
      btn('html',icon('html')+'导出 HTML','primary','title="分享前请检查群名、成员昵称、头像和群里常说的短句"')
    paint('<div class="book-shell'+(offline?' offline':'')+'">'+(tools?'<header>'+tools+'</header>':'')+
      (report.partialShards?quiet(num(report.partialShards)+' 个消息库未能读取，仅统计可读取的部分。'):'')+
      '<div class="group-host" tabindex="0"></div></div>')
    const host=root.querySelector('.group-host')
    const book=host.attachShadow({mode:'open'})
    book.innerHTML=report.pages
    mountGroup(host,book)
  }
  function draw(){
    if(mode==='group'){pickDay=null;return drawGroup()}
    paint(`<div class="shell story">
      <header>${offline?'<b class="brand">MOECT</b>':btn('back',icon('left'),'round','aria-label="返回"')}
        <div class="who">${year} · ${pair?'和 '+esc(peer.display)+' 的双人年报':'个人年报'}</div>
        ${btn('save',icon('save')+'保存海报','soft','title="'+posterHint()+'"')}
        ${offline?'':btn('html',icon('html')+'导出 HTML','primary','title="导出离线年报，包含显示名和统计数据，不含聊天原文"')}
      </header>
      ${offline&&report.partialShards?quiet(num(report.partialShards)+' 个消息库未能读取，下方统计只包含可读取的记录。'):''}
      <nav aria-label="年报章节">${chapters().map(([title],i)=>btn('page:'+i,title)).join('')}</nav>
      <div class="stage"><article tabindex="0"></article></div>
      <div class="pager"><small></small>
        <div class="track"><i></i></div>
        ${btn('prev',icon('left'),'round','aria-label="上一章"')}
        ${btn('next','','primary')}
      </div>
    </div>`)
    showPage(0)
  }
  function showPage(dir){
    const pages=chapters(),[title,render]=pages[page]
    const article=root.querySelector('article')
    const nav=root.querySelector('nav')
    const last=page===pages.length-1
    const previous=nav.querySelector('.active')
    const active=nav.children[page]
    if(previous&&previous!==active){
      active.style.setProperty('--travel',(previous.offsetLeft-active.offsetLeft)+'px')
    }
    Array.from(nav.children).forEach((el,index)=>{
      el.classList.toggle('active',index===page)
      el.setAttribute('aria-current',index===page?'page':'false')
    })
    if(active.offsetLeft<nav.scrollLeft||active.offsetLeft+active.offsetWidth>nav.scrollLeft+nav.clientWidth){
      nav.scrollTo({left:active.offsetLeft-(nav.clientWidth-active.clientWidth)/2,behavior:reduced.matches?'instant':'smooth'})
    }
    root.querySelector('.pager small').textContent=pad(page+1)+'　/　'+pad(pages.length)
    root.querySelector('.track i').style.transform='scaleX('+((page+1)/pages.length)+')'
    root.querySelector('[data-do="prev"]').disabled=page===0
    root.querySelector('[data-do="next"]').innerHTML=last?'再看一遍'+icon('left'):'下一章'+icon('right')
    article.setAttribute('aria-label',title)
    article.innerHTML=render()
    if(render===language&&article.querySelector('.typewriter'))wordKey(0)
    if(render===rhythm)mountHorizon(article.querySelector('.horizon'),report.heatmap,report.pair?.hours)
    pickDay=render===calendar?mountCalendar(article.querySelector('.calendar'),updateCalendar):null
    article.scrollTop=0
    for(const anim of article.getAnimations())anim.cancel()
    if(!reduced.matches){
      const ease='cubic-bezier(.19,.78,.22,1)'
      article.animate([
        {opacity:.18,transform:dir?'translateX('+dir*28+'px)':'translateY(12px)'},
        {opacity:1,transform:'translate(0)'}
      ],{duration:420,easing:ease})
      // Start the main scene immediately. Stagger the supporting details, even on fast navigation.
      Array.from(article.children).slice(1,5).forEach((item,i)=>{
        item.animate([{opacity:0,transform:'translateY(-9px)'},{opacity:1,transform:'none'}],
          {duration:390,delay:60+i*52,easing:ease,fill:'backwards'})
      })
    }
    if(dir)article.focus({preventScroll:true})
    for(const b of root.querySelectorAll('[data-do=save],[data-do=html]'))b.disabled=saving
  }
  function turn(to){
    if(to===page||to<0||to>=chapters().length)return
    const direction=Math.sign(to-page)
    page=to
    showPage(direction)
  }
  // The shareable picture uses numeric summaries only, including in offline mode.
  function posterCanvas(){
    const d=report,canvas=document.createElement('canvas')
    canvas.width=1080;canvas.height=1440
    const c=canvas.getContext('2d'),style=getComputedStyle(root)
    const color=key=>style.getPropertyValue('--'+key).trim()
    const ink=color('ink'),tone=color('tone'),sub=color('sub'),paper=color('paper')
    const themed=root.getRootNode().host?.hasAttribute('data-skin')
    const detail=themed?color('skin-detail'):'#f59862'
    function type(text,x,y,size,fill=ink,weight=500,align='left',limit=950){
      c.fillStyle=fill;c.textAlign=align
      const font='px "WCE HarmonyOS Sans","PingFang SC","Microsoft YaHei",sans-serif'
      c.font=weight+' '+size+font
      const width=c.measureText(text).width
      if(width>limit)c.font=weight+' '+Math.floor(size*limit/width)+font
      c.fillText(text,x,y)
      return c.measureText(text).width
    }
    function circle(x,y,r){
      c.beginPath();c.arc(x,y,r,0,Math.PI*2)
    }
    function rule(y){
      c.fillStyle=color('border');c.fillRect(64,y,952,2)
    }
    c.fillStyle=paper;c.fillRect(0,0,1080,1440)
    const sky=c.createLinearGradient(0,0,0,610)
    sky.addColorStop(0,paper);sky.addColorStop(1,tone)
    c.globalAlpha=.14;c.fillStyle=sky;c.fillRect(0,0,1080,610);c.globalAlpha=1
    type('M O E C T',64,78,28,tone,700)
    type(pair?'双 人 年 报':'个 人 年 报',1016,78,26,tone,600,'right')
    rule(114)

    // An etched sun dial above the 24-hour silhouette.
    c.save()
    c.translate(835,310);c.strokeStyle=tone;c.lineWidth=2
    c.globalAlpha=.21;circle(0,0,163);c.stroke()
    for(let i=0;i<72;i++){
      c.beginPath();c.moveTo(0,144);c.lineTo(0,i%3?149:157);c.stroke();c.rotate(Math.PI/36)
    }
    const sun=c.createLinearGradient(0,-120,0,120)
    sun.addColorStop(0,detail);sun.addColorStop(1,themed?tone:'#ffe6a2')
    c.globalAlpha=1;c.fillStyle=sun;circle(0,0,119);c.fill()
    if(themed){
      // The same host-owned tile as the chapter cover, painted without loading external images.
      c.save()
      const size=Number(color('skin-unit'))
      c.scale(194/size,194/size);c.translate(-size/2,-size/2)
      c.strokeStyle=paper;c.globalAlpha=.83;c.lineWidth=1.7;c.lineCap='round'
      c.stroke(new Path2D(color('skin-glyph').slice(1,-1)))
      c.restore()
    }
    if(pair){
      c.globalAlpha=.78;c.fillStyle=tone;circle(-105,58,63);c.fill()
    }
    c.restore()
    type(d.year+' 年，'+(pair?'我们聊了':'我收发了'),64,207,42,ink,600)
    const width=type(num(d.total),59,329,122,tone,700,'left',464)
    type('条消息',80+width,326,30)
    const highest=Math.max(...d.hours),hour=d.hours.indexOf(highest)
    type('最活跃时段   '+pad(hour)+':00 – '+pad(hour)+':59   ·   '+num(highest)+' 条',66,387,25,sub,500,'left',565)
    const ridge=new Path2D(),y=i=>592-161*d.hours[i]/highest
    ridge.moveTo(0,y(0));ridge.lineTo(34,y(0))
    for(let i=1;i<24;i++){
      const x=34+44*i
      ridge.bezierCurveTo(x-22,y(i-1),x-22,y(i),x,y(i))
    }
    ridge.lineTo(1080,y(23))
    c.save()
    c.beginPath();c.rect(0,408,1080,202);c.clip()
    c.fillStyle=tone;c.strokeStyle=tone;c.lineWidth=2
    const hills=new Path2D(ridge)
    hills.lineTo(1080,610);hills.lineTo(0,610);hills.closePath()
    c.globalAlpha=.13;c.fill(hills)
    for(let i=0;i<25;i++){
      c.globalAlpha=i===0?1:.46-i*.018;c.stroke(ridge);c.translate(0,7)
    }
    c.restore()
    circle(34+44*hour,y(hour),9);c.fillStyle=detail;c.fill()
    c.lineWidth=4;c.strokeStyle=paper;c.stroke()
    for(const h of [0,4,8,12,16,20,23])type(pad(h),34+44*h,648,22,sub,500,'center')

    type('我发出  '+num(d.sent),64,728,32,tone,600,'left',340)
    type((pair?'对方发出':'我收到')+'  '+num(d.received),1016,728,32,ink,600,'right',340)
    if(d.unknown)type('方向未知  '+num(d.unknown),540,726,23,sub,500,'center',255)
    c.fillStyle=color('border');c.fillRect(64,756,952,14)
    c.fillStyle=tone;c.fillRect(64,756,952*d.sent/d.total,14)
    c.fillStyle=ink;c.fillRect(1016,756,-952*d.received/d.total,14)

    type('聊天日历',64,870,36,ink,600)
    type(date(d.peak.date)+' 最热闹   ·   '+num(d.peak.count)+' 条',1016,868,26,tone,600,'right')
    const start=Date.UTC(d.year,0,1),offset=(new Date(start).getUTCDay()+6)%7
    const count=(Date.UTC(d.year+1,0,1)-start)/86400000,step=911/Math.ceil((count+offset)/7)
    for(const i of [0,2,4,6])type(days[i],64,972+i*21,20,sub)
    for(let i=0;i<count;i++){
      const day=new Date(start+i*86400000).toISOString().slice(0,10)
      const n=d.days[day]||0,x=105+Math.floor((i+offset)/7)*step
      if(day.endsWith('-01'))type(day.slice(5,7),x,932,22,sub)
      c.fillStyle=day===d.peak.date?detail:tone
      c.globalAlpha=n ? .22+.78*Math.sqrt(n/d.peak.count) : .09
      c.fillRect(Math.round(x),956+(i+offset)%7*21,Math.floor(step)-2,17)
      c.globalAlpha=1
    }
    rule(1156)
    const metrics=[[d.activeDays,'活跃天数'],[d.streak.days,'最长连续天数'],[d.characters,'收发总字数']]
    metrics.forEach(([n,label],i)=>{
      const x=[64,365,679][i]
      type(num(n),x,1253,59,ink,600,'left',i===2?337:266)
      type(label,x,1306,26,sub)
    })
    rule(1357)
    type(pair?'有 '+num(d.pair.mutualDays)+' 天，双方都发过消息':num(d.friends)+' 位好友   /   '+num(d.groups)+' 个群聊',64,1410,24,tone,600)
    type(d.partialShards?'仅含可读取记录':'M O E C T   /   '+d.year,1016,1410,22,sub,500,'right')
    return canvas
  }
  function poster(){
    return posterCanvas().toDataURL('image/png')
  }

  function choose(run=false){
    api.pick(pool(),year,id=>{
      peer=pool().find(f=>f.username===id)
      if(peer&&run)generate(peer)
      else home()
    },mode==='group')
  }
  root.addEventListener('keydown',e=>{
    if(!report||busy||!root.querySelector('article')||e.altKey||e.ctrlKey||e.metaKey||e.target.matches('.horizon'))return
    if(e.key==='ArrowLeft'||e.key==='ArrowRight'){
      e.preventDefault();turn(page+(e.key==='ArrowLeft'?-1:1))
    }
  })
  let swipe
  root.addEventListener('touchstart',e=>{
    swipe=e.touches.length===1&&e.target.closest('article')&&!e.target.closest('.calendar,.horizon')?e.touches[0]:null
  },{passive:true})
  root.addEventListener('touchend',e=>{
    if(!swipe||!report||busy)return
    const end=e.changedTouches[0],dx=end.clientX-swipe.clientX,dy=end.clientY-swipe.clientY
    swipe=null
    if(Math.abs(dx)>55&&Math.abs(dx)>Math.abs(dy)*1.8)turn(page-Math.sign(dx))
  },{passive:true})
  root.addEventListener('pointerover',e=>{
    const month=e.target.closest('[data-do^="bar:"]')
    if(month&&e.pointerType==='mouse'&&month.getAttribute('aria-pressed')!=='true')showMonth(Number(month.dataset.do.slice(4)))
  })
  root.addEventListener('click',async e=>{
    const button=e.target.closest('button')
    if(!button?.dataset.do||button.disabled)return
    const [action,arg]=button.dataset.do.split(':'),i=Number(arg)
    switch(action){
      case 'pick':choose();break
      case 'start':if(mode!=='personal'&&!peer)choose(true);else generate(mode!=='personal'?peer:null);break
      case 'stop':++serial;api.cancel();problem('已停止读取年份','init');break
      case 'init':init();break
      case 'cancel':++serial;api.cancel();busy=false;back();break
      case 'back':back();break
      case 'home':home();break
      case 'prev':turn(page-1);break
      case 'next':turn((page+1)%chapters().length);break
      case 'page':turn(i);break
      case 'month':case 'dual':case 'room':{
        const room=action==='room'
        const item=room?report.topGroups[i]:action==='month'?report.monthlyFriends[i]:report.topFriends[i]
        const friend=(room?groups:friends).find(f=>f.username===item.username)
        if(!friend){api.error('快照已变化，请重新生成年报');break}
        prior={report,page,selectedDay};generate(friend,room?'group':'pair');break
      }
      case 'friend':case 'group':api.preview((action==='friend'?report.topFriends:report.topGroups)[i].username,year);break
      case 'preview':api.preview(peer.username,year);break
      case 'dayPreview':api.preview(peer.username,year,selectedDay);break
      case 'poster':{
        const frame=root.querySelector('.print')
        const open=frame.hidden
        frame.hidden=!open
        root.querySelector('.keepsake').hidden=open
        button.setAttribute('aria-expanded',open)
        button.innerHTML=open?icon('left')+'回到印记':'预览全景海报'+icon('right')
        root.querySelector('.postnote p').textContent=open?posterHint():'十二个点对应一到十二月。离中心越远，那个月的消息就越多。'
        if(open)frame.replaceChildren(posterCanvas())
        else frame.replaceChildren()
        root.querySelector('article').scrollTop=0
        break
      }
      case 'key':wordKey(i);break
      case 'studio':studioAction(arg);break
      case 'bar':showMonth(i);break
      case 'peak':pickDay(report.peak.date);break
      case 'shuffle':{
        const choices=Object.keys(report.days).filter(day=>day!==selectedDay)
        pickDay(choices[Math.floor(Math.random()*choices.length)])
        break
      }
      case 'export':api.exportYear(peer.username,year);break
      case 'save':case 'html':{
        if(saving)return
        saving=true
        const lock=state=>root.querySelectorAll('[data-do=save],[data-do=html]').forEach(b=>b.disabled=state)
        lock(true)
        try{
          if(offline){
            const link=document.createElement('a')
            link.href=poster();link.download=offline.fileStem+'.png';link.click()
          }else{
            await api.save({reportId:report.reportId,...(action==='save'?{png:poster()}:{})})
          }
        }catch(e){if(!api.signal.aborted)api.error?.(e.message||'年报保存失败')}
        finally{saving=false;lock(false)}
        break
      }
    }
  })
  if(offline){
    report=offline.report
    year=report.year;mode=report.mode;pair=mode==='pair'
    peer={display:offline.display}
    draw()
    return
  }
  init()
  // A group entitlement change should never discard a personal or pair report.
  return enabled=>{
    if(api.groupEnabled===enabled)return
    api.groupEnabled=enabled
    if(!enabled){
      groups=[];groupYears=[];groupsLoaded=false
      root.querySelectorAll('[data-do^="room:"]').forEach(node=>node.remove())
      if(mode==='group'){
        ++serial;api.cancel();busy=false;root.inert=false
        mode='personal';peer=null;back()
      }
    }else if(root.querySelector('.home'))init()
  }
}

function mountCalendar(grid,show){
  const cells=[...grid.querySelectorAll('[data-d]')]
  let current=grid.querySelector('[tabindex="0"]'),anchor,dragEnd,rangeStart
  function select(start,end=start){
    const a=cells.indexOf(start),b=cells.indexOf(end)
    if(a<0||b<0)return
    const range=start!==end,first=Math.min(a,b),last=Math.max(a,b)
    let sum=0,active=0
    for(let i=first;i<=last;i++){
      const count=Number(cells[i].dataset.c)
      sum+=count
      if(count)active++
    }
    if(range||rangeStart)cells.forEach((cell,i)=>cell.classList.toggle('range',range&&i>=first&&i<=last))
    rangeStart=range?start:null
    current.tabIndex=-1
    current.removeAttribute('aria-current')
    current=end
    end.tabIndex=0
    end.setAttribute('aria-current','true')
    show({first:cells[first],last:cells[last],end,range,sum,active,span:last-first+1})
  }
  grid.addEventListener('keydown',e=>{
    const vertical=getComputedStyle(grid).gridAutoFlow==='row'
    const step={ArrowRight:vertical?1:7,ArrowLeft:vertical?-1:-7,ArrowUp:vertical?-7:-1,ArrowDown:vertical?7:1}[e.key]
    if(!step)return
    e.preventDefault()
    e.stopPropagation()
    const next=cells[cells.indexOf(current)+step]
    if(next){
      select(e.shiftKey?(rangeStart||current):next,next)
      next.focus({preventScroll:true})
    }
  })
  grid.addEventListener('pointerdown',e=>{
    if(!e.isPrimary||e.button!==0||!e.target.dataset.d)return
    anchor=e.shiftKey?(rangeStart||current):e.target
    dragEnd=e.target
    grid.setPointerCapture(e.pointerId)
    select(anchor,dragEnd)
  })
  grid.addEventListener('pointermove',e=>{
    if(!anchor||!e.isPrimary)return
    const cell=grid.getRootNode().elementFromPoint(e.clientX,e.clientY)
    if(!cell?.dataset.d||!grid.contains(cell)||dragEnd===cell)return
    dragEnd=cell
    select(anchor,cell)
  })
  grid.addEventListener('lostpointercapture',()=>{anchor=dragEnd=null})
  grid.addEventListener('click',e=>{if(!e.detail&&e.target.dataset.d)select(e.target)})
  select(current)
  return date=>select(cells.find(cell=>cell.dataset.d===date))
}

function mountHorizon(host, matrix, pairHours){
  // One isolated scene for the three reports and their offline copies.
  const view=host.attachShadow({mode:'open'})
  const full=matrix[0].map((_,h)=>matrix.reduce((sum,row)=>sum+row[h],0))
  const options=['全年','周一','周二','周三','周四','周五','周六','周日']
  const n=v=>v.toLocaleString('zh-CN')
  const hour=h=>String(h).padStart(2,'0')+':00'
  const period=h=>h<5?'深夜':h<8?'清晨':h<12?'上午':h<14?'午间':h<17?'午后':h<19?'黄昏':'夜晚'
  const stars=Array.from({length:50},(_,i)=>`<i style="left:${(i*37+11)%100}%;top:${(i*i*11+i*7+2)%65}%;opacity:${.28+i%6*.11}"></i>`).join('')
  view.innerHTML=`<style>
    :host{display:block;container-type:size;isolation:isolate;position:relative;overflow:hidden;border-radius:clamp(10px,2.4cqw,26px);font-variant-numeric:tabular-nums}
    *{box-sizing:border-box}
    .vista{position:absolute;inset:0;color:white;background:linear-gradient(#0c172f,#314273 42%,#b093a1 90%);font:500 clamp(11px,min(1.65cqw,4.6cqh),16px)/1.4 system-ui,"Microsoft YaHei",sans-serif}
    .light,.glow,.stars,.graph,.sun,.birds,.probe,.dot{position:absolute;pointer-events:none}
    .light,.glow,.stars,.graph{inset:0;transition:opacity .6s}
    .light{background:linear-gradient(170deg,color-mix(in srgb,var(--primary) 25%,#75badd),#abdded 41%,#ffe8b9 81%)}
    .glow{background:linear-gradient(165deg,#594b80 4%,#dc8175 51%,#ffcf84 69%);opacity:0}
    .stars{opacity:0}.stars i{position:absolute;width:2px;height:2px;background:#fff;border-radius:50%;box-shadow:0 0 6px white}
    .vista[data-sky="dusk"] .glow,.vista[data-sky="night"] .stars{opacity:1}
    .vista:not([data-sky="day"]) .light,.vista:not([data-sky="day"]) .birds{opacity:0}
    .sun{top:var(--y);left:var(--x);width:min(10cqw,19cqh);aspect-ratio:1;transform:translate(-50%,-50%);border-radius:50%;background:linear-gradient(white,#ffe283);box-shadow:0 0 14px #fff3b7,0 0 48px 15px #ffe4a980,0 0 0 1.8em #fff2,0 0 0 3em #fff1;transition:top .5s ease-out,left .45s ease-out,background-color .4s}
    [data-sky="night"] .sun{background:#fffbdc;box-shadow:0 0 36px 4px #b3d9ff88,0 0 0 1.3em #d9eaff10,0 0 0 2.8em #d9eaff0a}
    .birds{top:34%;left:55%;width:12%;color:#234f64;transition:opacity .4s;animation:fly 14s infinite alternate ease-in-out}
    @keyframes fly{to{transform:translate(30%,-32%)}}
    .readout{position:absolute;inset:7% 4% auto;display:flex;justify-content:space-between;gap:2%;transition:color .36s}
    [data-sky="day"] .readout{color:#102e42}
    .readout strong{display:block;margin:.1em 0;font-size:clamp(22px,min(5.7cqw,14cqh),76px);font-weight:550;letter-spacing:-.045em;line-height:1.16}
    .readout small{font-size:.9em;letter-spacing:.085em}
    .readout>div:last-child{text-align:right}
    .graph{width:100%;height:100%;animation:unfold .85s cubic-bezier(.16,.78,.22,1)}
    @keyframes unfold{from{clip-path:inset(0 100% 0 0)}}
    .graph .line{transition:d .42s cubic-bezier(.2,.75,.24,1)}
    .marks{position:absolute;top:76%;left:2.08%;width:100%;display:grid;grid-template-columns:repeat(8,1fr);color:#fffd;font-size:clamp(9px,1.35cqw,12px)}
    .marks span{width:fit-content;transform:translateX(-50%)}
    .probe{bottom:10%;left:var(--pos);height:46%;width:1px;background:linear-gradient(transparent,#fff9 50%,transparent)}
    .dot{left:var(--pos);top:var(--top);width:10px;height:10px;border-radius:50%;background:#ffda80;border:2px solid white;transform:translate(-50%,-50%);box-shadow:0 0 14px #ffe999}
    input{position:absolute;margin:0;top:36%;width:100%;height:45%;cursor:ew-resize;opacity:0;touch-action:pan-y}
    .vista:has(input:focus-visible) .dot{outline:2px solid white;outline-offset:4px}
    footer{position:absolute;inset:auto 4% 4%;display:flex;align-items:center;justify-content:space-between;gap:1em}
    .switch{display:flex;gap:.22em;align-items:center}
    button{padding:.38em .77em;cursor:pointer;font:inherit;color:white;font-size:.86em;border:none;background:none;border-radius:3em;transition:transform .24s,background .2s}
    button:hover{background:#fff3;transform:translateY(-1px)}button[aria-pressed=true]{color:#18233b;background:#ffdf9c;font-weight:650}
    .hint{opacity:.84;font-size:.8em}
    @container(max-width:620px){.hint{display:none}.switch{width:100%;justify-content:space-between;gap:0}button{padding:.45em .62em;font-size:clamp(9px,2.8cqw,12px)}}
    @container(max-height:210px){.readout{top:5%}.readout strong{font-size:10cqh}.vista{font-size:clamp(8px,5.4cqh,11px)}button{padding:.25em .4em;font-size:inherit}.hint{display:none}}
    @media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
  </style>
  <div class="vista" lang="zh-CN">
    <div class="light"></div><div class="glow"></div><div class="stars">${stars}</div><div class="sun"></div>
    <svg class="birds" viewBox="0 0 100 40" fill="none" stroke="currentColor" stroke-linecap="round">
      <path d="M3 12q7-1 12 6 2-8 10-10M38 27q4-1 9 4 3-7 8-7M67 7q5-1 7 4 3-6 9-5"/>
    </svg>
    <svg class="graph" viewBox="0 0 960 400" preserveAspectRatio="none" aria-hidden="true">
      <defs><linearGradient id="slope" x2="0" y2="1"><stop stop-color="#365978"/><stop offset="1" stop-color="#101e33"/></linearGradient></defs>
      <path fill="#fcf3dc" opacity=".22" d="M0 260L96 195 140 210 230 160 317 211 493 152 565 210 710 129 771 170 815 157 960 213V400H0Z"/>
      <path fill="#35536a" opacity=".3" d="M0 214L143 153 250 200 372 181 510 241 636 196 770 221 876 160 960 193V400H0Z"/>
      <path fill="#1b394e" opacity=".36" d="M0 220Q140 295 347 214T702 239T960 211V400H0Z"/>
      <path class="line" id="land" fill="url(#slope)"/><path class="line" id="crest" fill="none" stroke="#ffdc94" stroke-width="2.5" vector-effect="non-scaling-stroke"/>
    </svg>
    <div class="marks" aria-hidden="true">${full.map((_,h)=>h%3?'':`<span>${hour(h).slice(0,2)}</span>`).join('')}</div>
    <div class="probe"></div><div class="dot"></div>
    <div class="readout">
      <div><small id="label"></small><strong id="time"></strong><span id="count"></span></div>
      <div><small id="scope"></small><strong id="high"></strong><span id="caption"></span></div>
    </div>
    <input type="range" aria-label="选择聊天时段" min="0" max="23" step="1"/>
    <footer><span class="hint">移动指针，看看一天里的消息起伏</span><div class="switch">${options.map((day,i)=>`<button type="button" data-i="${i}">${day}</button>`).join('')}</div></footer>
  </div>`
  const $=s=>view.querySelector(s), scene=$('.vista'),slider=$('input')
  let values,top,total,scope,index
  function seek(h){
    if(index===h)return
    index=h
    const night=h<5||h>=20
    scene.dataset.sky=night?'night':h<8||h>=17?'dusk':'day'
    scene.style.setProperty('--x',(40+20*h/23)+'%')
    scene.style.setProperty('--y',(night?24:17+24*Math.pow((h-12)/8,2))+'%')
    scene.style.setProperty('--pos',((h+.5)/24*100)+'%')
    scene.style.setProperty('--top',top[h]/4+'%')
    slider.value=h
    slider.setAttribute('aria-valuetext',`${hour(h)}，${n(values[h])} 条`)
    $('#label').textContent=options[scope]+' · '+period(h)
    $('#time').textContent=hour(h)
    $('#count').textContent=pairHours&&!scope?`我 ${n(pairHours[0][h])} · 对方 ${n(pairHours[1][h])} 条`:
      `${n(values[h])} 条`+(total?' · '+(100*values[h]/total).toFixed(1)+'%':'')
  }
  function select(i){
    scope=i;index=-1
    values=i?matrix[i-1]:full
    total=values.reduce((a,b)=>a+b,0)
    const max=Math.max(...values),peak=values.indexOf(max)
    top=values.map(v=>283-v/Math.max(max,1)*109)
    const line=top.reduce((path,y,k)=>path+(k?`C${40*k} ${top[k-1]} ${40*k} ${y} ${40*k+20} ${y}`:`M0 ${y}H20`),'')+'H960'
    $('#crest').setAttribute('d',line)
    $('#land').setAttribute('d',line+'V400H0Z')
    $('#scope').textContent=options[i]+' · 聊天节奏'
    $('#high').textContent=total?period(peak)+'最活跃':'—'
    $('#caption').textContent=total?`峰值 ${hour(peak)} · ${n(max)} 条`:'没有聊天记录'
    view.querySelectorAll('button').forEach((b,k)=>b.setAttribute('aria-pressed',i===k))
    seek(total?peak:12)
  }
  $('.switch').onclick=e=>{if(e.target.matches('button'))select(Number(e.target.dataset.i))}
  slider.oninput=()=>seek(Number(slider.value))
  slider.onpointermove=e=>{
    if(e.pointerType!=='mouse'||e.buttons)return
    seek(Math.min(23,Math.max(0,Math.floor(e.offsetX*24/slider.clientWidth))))
  }
  // The outer deck handles arrows and swipes for page changes.
  slider.onkeydown=e=>e.stopPropagation()
  slider.addEventListener('touchstart',e=>e.stopPropagation(),{passive:true})
  select(0)
}

// wuuud group recap controls, scoped to one report instead of the host window.
function mountGroup(host,book){
  const pages=[...book.querySelectorAll('.pg')]
  if(!pages.length)return
  const get=id=>book.getElementById(id)
  const prev=get('nav-prev'),next=get('nav-next'),no=get('nav-no'),bar=get('nav-bar')
  const reduce=matchMedia('(prefers-reduced-motion: reduce)').matches
  const pad=n=>String(n).padStart(2,'0')
  let cur=-1

  function count(el){
    if(el.dataset.done)return
    el.dataset.done='1'
    const target=Number(el.dataset.count),dec=Number(el.dataset.dec)||0
    const first=el.firstChild
    if(!first||!Number.isFinite(target))return
    const put=v=>{first.textContent=(dec?v.toFixed(dec):Math.round(v).toLocaleString('en-US'))+(el.dataset.suf||'')}
    if(reduce){put(target);return}
    let start
    function tick(now){
      if(!host.isConnected)return
      if(!el.closest('.pg.on')){put(target);return}
      start??=now
      const p=Math.min(1,(now-start)/1000)
      put(target*(1-Math.pow(1-p,3)))
      if(p<1)requestAnimationFrame(tick)
    }
    requestAnimationFrame(tick)
  }
  function go(i){
    i=Math.max(0,Math.min(pages.length-1,i))
    if(i===cur)return
    pages.forEach((p,j)=>{
      p.classList.toggle('on',j===i)
      p.classList.toggle('up',j<i)
      p.inert=j!==i
      if(j===i)p.removeAttribute('aria-hidden')
      else p.setAttribute('aria-hidden','true')
    })
    cur=i
    no.textContent=pad(i+1)+' / '+pad(pages.length)
    bar.style.width=(i+1)/pages.length*100+'%'
    prev.disabled=i===0
    next.disabled=i===pages.length-1
    if(!book.activeElement&&host.isConnected&&!host.closest('[inert]'))host.focus({preventScroll:true})
    const horizon=pages[i].querySelector('#horizon')
    if(horizon&&!horizon.shadowRoot)mountHorizon(horizon,JSON.parse(horizon.dataset.heat))
    pages[i].querySelectorAll('[data-count]').forEach(count)
  }
  prev.addEventListener('click',()=>go(cur-1))
  next.addEventListener('click',()=>go(cur+1))
  get('nav-history')?.addEventListener('click',()=>go(pages.indexOf(book.querySelector('.pg-timeline'))))

  const history=e=>e.composedPath().find(el=>el.classList?.contains('history'))
  let sum=0,cool=0,last=0
  host.addEventListener('wheel',e=>{
    if(e.ctrlKey)return
    const list=history(e)
    if(list&&(e.deltaY<0?list.scrollTop>0:list.scrollTop+list.clientHeight<list.scrollHeight-1))return
    e.preventDefault()
    const now=Date.now()
    if(now<cool){cool=Math.max(cool,now+160);return}
    const unit=e.deltaMode===1?33:e.deltaMode===2?innerHeight:1
    const dv=(Math.abs(e.deltaY)>=Math.abs(e.deltaX)?e.deltaY:e.deltaX)*unit
    if(now-last>=600||sum*dv<0)sum=0
    sum+=dv
    if(Math.abs(sum)>=50||(Math.abs(dv)>=20&&now-last>400)){
      go(cur+Math.sign(sum))
      sum=0
      cool=now+650
    }
    last=now
  },{passive:false})
  host.addEventListener('keydown',e=>{
    if(e.altKey||e.ctrlKey||e.metaKey)return
    const k=e.key
    if(history(e)&&['ArrowUp','ArrowDown'].includes(k))return
    if(k===' '&&e.composedPath().some(el=>el.tagName==='BUTTON'))return
    let dest
    if(k==='Home')dest=0
    else if(k==='End')dest=pages.length-1
    else if((k===' '&&e.shiftKey)||['ArrowUp','ArrowLeft','PageUp'].includes(k))dest=cur-1
    else if([' ','ArrowDown','ArrowRight','PageDown'].includes(k))dest=cur+1
    else return
    e.preventDefault()
    go(dest)
  })
  let start
  host.addEventListener('touchstart',e=>{
    const interactive=e.composedPath().some(el=>el.id==='hm'||el.id==='horizon')
    start=e.touches.length===1&&!history(e)&&!interactive?e.touches[0]:null
  },{passive:true})
  host.addEventListener('touchmove',e=>{if(start&&e.cancelable)e.preventDefault()},{passive:false})
  host.addEventListener('touchend',e=>{
    if(!start)return
    const t=e.changedTouches[0],dy=start.clientY-t.clientY,dx=start.clientX-t.clientX
    start=null
    if(Math.abs(dy)>44&&Math.abs(dy)>Math.abs(dx))go(cur+Math.sign(dy))
  })

  const orbit=book.querySelector('.orbit')
  if(orbit){
    const core=orbit.querySelector('.orbit-core')
    const pick=e=>{
      const person=e.target.closest('button')
      if(!person||person.ariaPressed==='true')return
      orbit.querySelector('[aria-pressed=true]').ariaPressed='false'
      person.ariaPressed='true'
      core.querySelector('b').textContent=person.dataset.name
      core.lastElementChild.textContent=person.dataset.value+' 条'
      if(!reduce)core.querySelector('b').animate([{opacity:0,transform:'translateY(4px)'},{opacity:1,transform:'none'}],220)
    }
    orbit.addEventListener('mouseover',pick)
    orbit.addEventListener('focusin',pick)
    orbit.addEventListener('click',pick)
  }

  const read=get('hm-read'),grid=get('hm')
  if(read&&grid){
    const picks=book.querySelectorAll('[data-pick]'),scenes=book.querySelectorAll('[data-scene]')
    const title=get('spot-title'),total=get('spot-total'),memo=get('spot-memo')
    const label=cell=>cell.dataset.d.slice(5).replace('-','.')
    const annual=[...grid.querySelectorAll('[data-d]')].reduce((n,el)=>n+Number(el.dataset.c),0)
    const pick=mountCalendar(grid,({first,last,end,range,sum,active,span})=>{
      const date=range?'':end.dataset.d
      title.textContent=range?label(first)+' — '+label(last):label(end)+' · '+end.dataset.w
      total.textContent=sum.toLocaleString('zh-CN')
      total.style.setProperty('--length',total.textContent.length*.55)
      picks.forEach(p=>p.setAttribute('aria-pressed',String(p.dataset.pick===date)))
      scenes.forEach(scene=>scene.hidden=scene.dataset.scene!==date)
      memo.hidden=end.classList.contains('peak')&&!range
      if(!memo.hidden)memo.textContent=range?'共 '+span+' 天，其中 '+active+' 天有消息':sum?'这天占全部消息的 '+(100*sum/annual).toFixed(1)+'%':'这一天没有聊天记录'
    })
    picks.forEach(p=>p.addEventListener('click',()=>pick(p.dataset.pick)))
    const base=[...read.childNodes]
    grid.addEventListener('mouseover',e=>{
      if(!e.target.hasAttribute('data-d'))return
      const {d,w,c}=e.target.dataset
      const head=document.createElement('b')
      head.textContent=d+' '+w
      read.replaceChildren(head,Number(c)?'  '+Number(c).toLocaleString('en-US')+' 条消息':'  没有消息')
    })
    grid.addEventListener('mouseleave',()=>read.replaceChildren(...base))
  }
  go(0)
}
