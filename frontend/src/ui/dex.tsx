import happy from './dex/happy.webp'
import idle from './dex/idle.webp'
import think from './dex/think.webp'
import unsure from './dex/unsure.webp'

/** The face of the help chat: stills of the 3D character from the Voice Avatar project, one for each mood. Pictures only, no voice. */
export type Mood = 'idle' | 'think' | 'unsure' | 'happy'
const FACE: Record<Mood, string> = { idle, think, unsure, happy }
if (typeof Image !== 'undefined') for (const src of Object.values(FACE)) new Image().src = src // so a change of mood does not blink

export function Dex({ mood = 'idle', size = 64 }: { mood?: Mood; size?: number }) {
  return <img className={`dex ${mood}`} src={FACE[mood]} width={size} height={size} alt="" />
}
