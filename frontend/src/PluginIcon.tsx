import { memo, type CSSProperties, type ReactNode } from 'react'

// Marks share a 64-unit grid. Leave about 12 units around each silhouette.
const paper = 'var(--emblem-paper)'
const quote = 'M28 19q0 2-2.5 4c-4 3-5 5-5 8h4q3 0 3 3v10q0 3-3 3H15q-3 0-3-3V34q0-12 13-17 3-1 3 2Z'
type Artwork = [tint: string, mark: ReactNode]
const artwork = new Map(Object.entries<Artwork>({
  sensevoice: ['#539bd1', (
    <g stroke="currentColor" strokeWidth="5">
      <path d="M12.5 30v4m13-18v32m13-28v24m13-15v6"/>
      <path opacity=".58" d="M19 23v18m13-16v14m13-17v20"/>
    </g>
  )],
  annual: ['#ce925d', <>
    <path opacity=".56" d="M30.5 21c-5-3.6-10.4-5-16.9-4.6q-2.6.1-2.6 3v23q0 2.5 2.6 2.4c6.2-.3 11.7 1.2 16.9 4.4z"/>
    <path d="M33.5 21q2-1.4 4.5-2.5V33l4-3 4 3V16.6q2.1-.4 4.4-.2 2.6.1 2.6 3v23q0 2.5-2.6 2.4c-6.2-.3-11.7 1.2-16.9 4.4z"/>
  </>],
  schedule: ['#459e8e', <>
    <rect x="13" y="16" width="38" height="35" rx="8.5" opacity=".25"/>
    <g fill="none" stroke="currentColor" strokeWidth="3.8">
      <rect x="13" y="16" width="38" height="35" rx="8.5"/>
      <path d="M23 12v8m18-8v8"/>
      <path d="M32 26v9l6 4" strokeWidth="4.4"/>
    </g>
  </>],
  groups: ['#c87a92', <>
    <path opacity=".55" d="M28 13c10.2 0 18 6.5 18 15s-7.8 15-18 15q-3.5 0-7-1.1l-7 2q-2 .6-1.4-1.5l1.7-4.7A13.7 13.7 0 0 1 10 28c0-8.5 7.8-15 18-15"/>
    <path stroke={paper} strokeWidth="2.8" d="M38 23c9.5 0 17 6.2 17 14q0 5-4.1 9.1l1.6 4.6q.5 2-1.5 1.4l-6.5-2Q41.5 51 38 51c-9.5 0-17-6.2-17-14s7.5-14 17-14Z"/>
    <path stroke={paper} strokeWidth="4" d="M31 37h.1m6.9 0h.1m6.9 0h.1"/>
  </>],
  assistant: ['#9585ce', <>
    <path d="M10 28q0-14 14-14h16q14 0 14 14v4q0 14-14 14H29l-10 6q-2 1-2-1.6v-6Q10 41 10 32Z"/>
    <g fill={paper} transform="translate(13 12) scale(.59)">
      <path d={quote}/>
      <path d={quote} transform="translate(24)"/>
    </g>
  </>],
  knowledge: ['#6a9eaa', <>
    <rect x="12" y="17" width="9" height="33" rx="2.6" opacity=".6"/>
    <rect x="24" y="13" width="10" height="37" rx="2.8"/>
    <g transform="rotate(-16 45 33)">
      <rect x="40" y="17" width="10" height="33" rx="2.8" opacity=".78"/>
      <path stroke={paper} strokeWidth="2.6" d="M43.5 24h3"/>
    </g>
    <path stroke={paper} strokeWidth="2.6" d="M27.5 20h3m-3 23h3"/>
  </>],
  reply: ['#778fd6', <>
    <path opacity=".54" d="M28 24c16 0 25 9 25 23q0 3-2 1C44 40 38 36 28 36z"/>
    <path d="M26 15q3-2 3 1.5v27q0 3.5-3 1.5L11 32q-2-2 0-4Z"/>
  </>],
  media: ['#72a183', <>
    <rect x="11" y="14" width="35" height="29" rx="6" opacity=".5" transform="rotate(-12 28.5 28.5)"/>
    <rect x="16" y="19" width="38" height="32" rx="7" stroke={paper} strokeWidth="2.8"/>
    <circle fill={paper} cx="42" cy="29" r="3.8"/>
    <path fill={paper} d="m22 40 6-7q2-2.4 4 0l7 8 3-3q2-2 4 0l2 2.5V43q0 2-2 2H24q-2 0-2-2Z"/>
  </>],
  bge: ['#648cbd', <>
    <circle cx="28" cy="28" r="15" stroke="currentColor" strokeWidth="4.7" fill="none"/>
    <path stroke="currentColor" strokeWidth="6.5" d="m40 40 10 10"/>
    <path opacity=".65" stroke="currentColor" strokeWidth="3.5" d="M21.5 25h13m-13 6h8"/>
  </>],
  voice: ['#ce8170', <>
    <rect x="23.5" y="11" width="17" height="26.5" rx="8.5"/>
    <path fill="none" stroke="currentColor" strokeWidth="4" opacity=".68" d="M16.5 29a15.5 15.5 0 0 0 31 0M32 45v7m-6 0h12"/>
  </>],
  'plus-dawn': ['#d19a54', (
    <g transform="translate(32 31.5)">
      {Array.from({ length: 12 }, (_, i) => (
        <g key={i} transform={`rotate(${i * 30})`} opacity={i % 2 ? .56 : 1}>
          <path stroke="currentColor" strokeWidth="3.6" d={i % 2 ? 'M0-8v-5' : 'M0-9v-10'}/>
          {i % 2 === 1 && <circle cy="-19.7" r="1.9"/>}
        </g>
      ))}
      <circle r="3"/>
    </g>
  )],
  'plus-spring': ['#d27771', <>
    <rect x="11" y="18" width="42" height="25" rx="12.5" opacity=".48"/>
    <ellipse cx="32" cy="30.5" rx="10" ry="12.5"/>
    <path stroke="currentColor" strokeWidth="3.8" d="M25 14h14M25 47h14m-7 0v6"/>
  </>],
  'plus-tide': ['#609ebc', <>
    <circle cx="39" cy="22" r="9" opacity=".58"/>
    <path fill="none" stroke="currentColor" strokeWidth="4.2" d="M13 35q9.5-7 19 0t19 0M13 45q9.5-7 19 0t19 0"/>
  </>],
  'plus-preview-dino': ['#c49a56', <>
    <path d="M34 11 18 35h12l-2 18 18-26H34Z"/>
    <path opacity=".5" stroke="currentColor" strokeWidth="4" d="M15 21l4 3m-7 5 4 1m33 13-4-3m7-5-4-1"/>
  </>],
  'plus-preview-meadow': ['#7da46c', <>
    <circle cx="22" cy="22" r="8"/>
    <path opacity=".56" d="M11 37q16-11 36 7-23 17-36-7"/>
    <path d="M20 47q17-21 34-19-6 27-34 19"/>
  </>],
  'plus-preview-pig': ['#ca8396', <>
    <path d="M32 11q8 5 18 6 0 26-18 36-18-10-18-36 10-1 18-6"/>
    <path fill="none" stroke={paper} strokeWidth="4" d="m24 31 6 6 10-12"/>
  </>],
  theme: ['#968bba', colourFan()],
}))

function colourFan(light?: string, dark?: string) {
  return <>
    <rect x="25" y="12" width="14" height="40" rx="5" transform="rotate(47 32 44)" fill={dark} opacity=".54"/>
    <rect x="25" y="12" width="14" height="40" rx="5" fill={light} opacity=".72"/>
    <rect x="25" y="12" width="14" height="40" rx="5" transform="rotate(-47 32 44)"/>
    <circle fill={paper} cx="32" cy="44" r="2.8"/>
  </>
}

const fallback: Artwork = ['#858fa5', <>
  <rect x="14" y="14" width="16" height="16" rx="5"/>
  <rect x="34" y="14" width="16" height="16" rx="5" opacity=".6"/>
  <rect x="14" y="34" width="16" height="16" rx="5" opacity=".6"/>
  <path stroke="currentColor" strokeWidth="4.5" d="M42 36v12m-6-6h12"/>
</>]

type IconProps = { id: string; type?: string; light?: string; dark?: string }
export const PluginIcon = memo(function PluginIcon({id, type, light, dark}: IconProps) {
  // A local theme may have the same id as a built-in tool.
  const specific = type === 'theme' && !id.startsWith('plus-') ? undefined : artwork.get(id)
  const [tint, mark] = specific ?? artwork.get(type ?? '') ?? fallback
  const custom = !specific && type === 'theme' && light && dark
  const style = { '--emblem-tint': custom ? `color-mix(in srgb, ${light} 55%, ${tint})` : tint } as CSSProperties
  return <span className="plugin-emblem" aria-hidden="true" style={style}>
    <svg viewBox="0 0 64 64" width="50" height="50" fill="currentColor" strokeLinecap="round" strokeLinejoin="round">
      {custom ? colourFan(light, dark) : mark}
    </svg>
  </span>
})
