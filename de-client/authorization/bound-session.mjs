// One instance plus one binding generation, never shared by neighbouring employees.
// The consumer invokes refresh on its own supervisory clock; every effect calls action anew.
import {leaseAction} from './lease-action.mjs';
const stopped=Symbol('stopped');
export class BoundSession {
  #binding;#read;#close;#reason;#stop;
  constructor(binding,read,close){this.#binding=Object.freeze({...binding,target:Object.freeze({...binding.target})});this.#read=read;this.#close=close}
  async #stopOnce(denial){
    if(!this.#reason){this.#reason=Object.freeze({...denial});this.#stop=Promise.resolve().then(()=>this.#close(this.#reason))}
    await this.#stop;return this.#reason;
  }
  async action(effect){
    if(this.#reason)return this.#stopOnce(this.#reason);
    const res=await leaseAction(this.#binding,this.#read,()=>this.#reason?stopped:effect());
    if(!res.ok)return this.#stopOnce(res);if(res.value===stopped)return this.#stopOnce(this.#reason);return res;
  }
  refresh(){return this.action(()=>null)}
}
