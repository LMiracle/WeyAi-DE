// QA peer in the private namespace. No credential file, fallback answer or network beyond loopback.
import assert from 'node:assert/strict';
import {createInterface} from 'node:readline';
import {once} from 'node:events';
export async function askHost(text, requestSha, emit) {
  const lines = createInterface({input:process.stdin, terminal:false});
  const reply = once(lines,'line');
  try {
    emit('model-input',{text,requestSha});
    const [line]=await reply;assert.ok(line.length<1024);
    const r=JSON.parse(line);assert.deepEqual(Object.keys(r).sort(),['answer','requestSha']);
    assert.equal(r.requestSha,requestSha);assert.match(r.answer,/^合计[0-9]{1,5}元。$/u);return r.answer;
  } finally {lines.close();process.stdin.pause();}
}
