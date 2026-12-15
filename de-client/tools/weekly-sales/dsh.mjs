import {readWeeklySales} from './core.mjs';

export const name = 'de-weekly-sales';
export const inject = ['tools', 'agents'];
const amount = {type:'integer'};
const totals = {type:'object', properties:{sales:amount, refunds:amount, net:amount}, required:['sales','refunds','net'], additionalProperties:false};
const region = {type:'object', properties:{'华东':totals,'华南':totals}, additionalProperties:false};
const text = value => [{type:'text', text:value}];
const denied = () => new Error('ACCESS_DENIED');

// Local structured sink; do not log CSV, host paths, user content or policy records.
function audit({type, sessionId, callId, allow, revision, file, code}) {
  const row = {type,sessionId,callId,allow,revision,file,code};
  return new Promise((resolve,reject) => process.stderr.write('DE_SALES_AUDIT '+JSON.stringify(row)+'\n', e=>e?reject(e):resolve()));
}

export function apply(ctx) {
  ctx.tools.register({
    name:'read_weekly_sales', description:'读取已获授权的本周销售汇总（元）；退款按退款日统计。支持总计或按区域汇总。',
    parameters:{type:'object',properties:{dataset:{type:'string',description:'数据集标识；周销售使用 weekly-sales。'},view:{type:'string',enum:['total','region']}},required:['dataset','view'],additionalProperties:false},
    output:{schema:{oneOf:[totals,region]},render:(_args,result)=>text(JSON.stringify(result))},
    async execute(args,exec) {
      const a = exec.agent;
      if (!a || ctx.agents.get(a.id)!==a || ctx.agents.currentInitiator()!==a || a.status!=='running' || a.session.id!==a.id || exec.parent!==undefined) throw denied();
      try {
        exec.signal.throwIfAborted();
        const result = await readWeeklySales({sessionId:a.session.id,callId:exec.callId}, args, {deploymentRoot:'/de-deployment',dataRoot:'/de-data',audit});
        exec.signal.throwIfAborted();
        return result;
      } catch (e) { throw new Error(e?.code==='BAD_ARGUMENT'?'BAD_ARGUMENT':'ACCESS_DENIED'); }
    },
    finalizeContent(_exec,result) {
      if (result.isError) return text(result.error?.message==='BAD_ARGUMENT'?'BAD_ARGUMENT':'ACCESS_DENIED');
    },
  });
}
