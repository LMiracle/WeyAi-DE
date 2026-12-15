#!/usr/bin/env python3
"""Generate a reviewed source-only overlay into an empty fixture directory."""
import hashlib
from pathlib import Path
import sys

PIN = {
    'api/router.ts': '3061385d5af85a71cca4f97a61dc3e45dcbff39be4f5863b70221c540d0051f6',
    'agents/computer/registry.ts': 'b092077f51fda40d98bb8af340a6fca3e1f6745a539836323dc888239aa32e6b',
}

def sha(data):
    return hashlib.sha256(data).hexdigest()


def compose(source, out):
    files = {}
    for name, digest in PIN.items():
        raw = (source / name).read_bytes()
        if sha(raw) != digest:
            raise ValueError('upstream digest mismatch: ' + name)
        files[name] = raw.decode('utf-8')

    def change(file, old, new):
        content = files[file]
        if content.count(old) != 1:
            raise ValueError('overlay anchor mismatch: ' + file)
        files[file] = content.replace(old, new, 1)

    r = 'api/router.ts'
    change(r, 'api.delete(\'/computers/:id\', safe(async (req, res) => {\n  const { companyId } = await requireCompanyRole(req)\n  const ok = await revokeComputer({ computerId: String(req.params.id), companyId })', '''api.delete('/computers/:id', safe(async (req, res) => {
  const { companyId, userId } = await requireCompanyRole(req)
  const computerId = String(req.params.id)
  const args = { computerId, companyId }
  const retire = nativeRetirement(req, companyId, userId, 'device', computerId)
  if (retire === null) throw new HttpError(403, 'retirement scope mismatch')
  const ok = retire ? await retire((client) => revokeComputer(args, client)) : await revokeComputer(args)''')
    change(r, 'api.delete(\'/agents/:id\', async (req, res) => {\n  const { companyId: tenant } = await requireCompanyRole(req)\n  const id = req.params.id', '''api.delete('/agents/:id', async (req, res) => {
  const { companyId: tenant, userId } = await requireCompanyRole(req)
  const id = String(req.params.id)
  const retire = nativeRetirement(req, tenant, userId, 'agent', id)
  if (retire === null) throw new HttpError(403, 'retirement scope mismatch')''')
    change(r, '  await withOutboxTransaction(async (client) => {\n    // Same lock order every membership mutation uses:', '''  const transaction = retire ?? withOutboxTransaction
  await transaction(async (client) => {
    // Same lock order every membership mutation uses:''')
    change(r, '          AND c.kind <> \'direct\'\n        ORDER BY c.id\n        FOR UPDATE OF c`,\n      [tenant, id],\n    )\n    const conversationIds = conversations.map((row) => row.id)', '''          AND c.kind <> 'direct'
        ORDER BY c.id
        FOR UPDATE OF c`,
      [tenant, id],
    )
    const conversationIds = conversations.map((row) => row.id)''')
    anchor = files[r].index('    const conversationIds = conversations.map((row) => row.id)', files[r].index("api.delete('/agents/:id'"))
    start = files[r].rindex('    const { rows: conversations } = await client.query', 0, anchor)
    files[r] = files[r][:start] + files[r][start:anchor].replace(
        '    const { rows: conversations } = await client.query',
        '    // SQL entry proved and fenced the absence of non-direct membership.\n'
        '    const { rows: conversations } = retire ? { rows: [] } : await client.query', 1) + files[r][anchor:]
    change(r, "  void import('../agents/runtime/orchestrator.js').then(({ deleteChromeProfilePvc }) =>", "  // The opt-in lane admits only a local BYOA seat; no cluster cleanup authority.\n  if (!retire) void import('../agents/runtime/orchestrator.js').then(({ deleteChromeProfilePvc }) =>")
    change(r, 'api.use(errorHandler)', '''api.use(errorHandler)''')
    files[r] = "import { nativeRetirement } from './native-retirement.js'\n" + files[r]
    c = 'agents/computer/registry.ts'
    change(c, "export async function revokeComputer(args: { computerId: string; companyId: string }): Promise<boolean> {\n  const { rowCount } = await pool.query(", '''export async function revokeComputer(args: { computerId: string; companyId: string },
                                     retirement?: import('pg').PoolClient): Promise<boolean> {
  const { rowCount } = await (retirement ?? pool).query(''')
    change(c, "  await broadcastComputerStatus(args.computerId, args.companyId, 'offline')\n  return true", '''  if (retirement) {
    await enqueueBroadcast(retirement, CH_STATUS, {
      type: 'computers.status', computerId: args.computerId, companyId: args.companyId, status: 'offline',
    })
  } else {
    await broadcastComputerStatus(args.computerId, args.companyId, 'offline')
  }
  return true''')
    for name, data in files.items():
        dest = out / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open('xb') as file:
            file.write(data.encode())
        print(name, PIN[name], sha(dest.read_bytes()))

if __name__ == '__main__':
    compose(Path(sys.argv[1]), Path(sys.argv[2]))
