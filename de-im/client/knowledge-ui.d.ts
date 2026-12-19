import type {ComponentType} from 'react'
export function installStyle():()=>void
export const KnowledgePage:ComponentType<{startConversation:()=>void;files:{canSaveAs:boolean;save:(source:{name:string;read:(signal:AbortSignal)=>Promise<Blob>})=>Promise<{status:'requested'}>}}>
