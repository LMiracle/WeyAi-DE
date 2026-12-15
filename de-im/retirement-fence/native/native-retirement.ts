// Test-composition-only entry. A caller can never construct this context through HTTP.
import {createHash} from 'node:crypto'
import type {IncomingMessage} from 'node:http'
import type {Pool, PoolClient} from 'pg'

export type Lane = Readonly<{
  workspace: string; employee: string; device: string; actor: string;
  request: string; grant: string; proof: string;
}>
const leases = new WeakMap<IncomingMessage, {lane: Lane; worker: Pool}>()

export function bindNativeRequest(req: IncomingMessage, lane: Lane, worker: Pool): void {
  if (leases.has(req)) throw new Error('retirement request already bound')
  leases.set(req, {lane, worker})
}
export function nativeRetirement(req: IncomingMessage, workspace: string, actor: string,
                                 op: 'device' | 'agent', id: string) {
  const scope = leases.get(req)
  if (!scope) return undefined
  const {lane, worker} = scope
  // These values select/confirm the bound operation, never create a permit.
  if (workspace !== lane.workspace || actor !== lane.actor || id !== (op === 'device' ? lane.device : lane.employee)) {
    return null
  }
  return async function run<T>(action: (client: PoolClient) => Promise<T>): Promise<T> {
    const client = await worker.connect()
    let healthy = true
    try {
      await client.query('BEGIN')
      const token = /^Bearer ([A-Za-z0-9_-]{43})$/.exec(req.headers.authorization ?? '')?.[1]
      const session = token ? createHash('sha256').update(token).digest('base64url') : null
      await client.query('SELECT de_native.enter($1,$2,$3,$4,$5,$6,$7,$8)',
        [workspace,id,actor,op,lane.request,lane.grant,lane.proof,session])
      const response = await action(client)
      await client.query('COMMIT')
      return response
    } catch (error) {
      try { await client.query('ROLLBACK') } catch { healthy = false }
      throw error
    } finally {
      client.release(!healthy)
    }
  }
}
