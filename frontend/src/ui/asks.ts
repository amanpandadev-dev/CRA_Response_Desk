export interface HelpRequest {
  id: string; tenant: string; company: string; status: 'waiting' | 'live' | 'closed'; requested_at: string; joined_at: string | null; closed_at: string | null; agent_id: string | null; agent_name: string | null
  solved: boolean | null; person: string; person_role: string; last: string | null; last_by: string | null
}

/** What the team member should know first about a chat. */
export function stateOf(r: HelpRequest, me: string): { text: string; due: boolean } {
  if (r.status === 'waiting') return { text: 'Waiting for someone', due: true }
  if (r.status === 'closed') return { text: r.solved ? 'Ended, solved' : 'Ended, not solved', due: false }
  if (r.agent_id !== me) return { text: `With ${r.agent_name}`, due: false }
  return r.last_by === 'person' ? { text: 'Waiting for your answer', due: true } : { text: 'You answered', due: false }
}
