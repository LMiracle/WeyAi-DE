// Diagnostic plugin only: never registers a WeyAi route, sends requests or reads credentials.
export const name = 'de-qa-route-observer';
export const inject = ['llm','piAiProviders','credentials'];
export function apply(ctx, config) {
  if (config.control === true) ctx.piAiProviders.register('de-qa-control', {
    displayName:'QA control (not WeyAi)', api:'openai-completions',baseURL:'http://127.0.0.1:1/v1',
    models:[{id:'qa-only',input:['text'],contextWindow:16384,maxTokens:1024}]
  });
  function inspect(provider, model) {
    const headers=new Headers();let reachedEnd=false;
    try {ctx.waterfall('llm-pi-ai/request-headers',{provider,model,baseURL:'http://127.0.0.1:1/v1'},headers,()=>{reachedEnd=true;return headers});return {reachedEnd,hasAuth:headers.has('authorization')||headers.has('x-api-key')};}
    catch(error) {return {reachedEnd,hasAuth:headers.has('authorization')||headers.has('x-api-key'),reason:String(error.message)};}
  }
  let previous;
  const inspectAll=()=>{
    const snapshot={providers:ctx.llm.listProviders().map(p=>p.id).sort(),openai:inspect('weyai','weyai-chat'),anthropic:inspect('weyai-anthropic','weyai-claude')};
    const rendered=JSON.stringify(snapshot);if(rendered!==previous){previous=rendered;process.stderr.write('DE_OBSERVE '+rendered+'\n')}
  };
  ctx.effect(()=>{inspectAll();const t=setInterval(inspectAll,100);t.unref();return ()=>clearInterval(t)});
}
