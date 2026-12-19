// 성도 전용 비밀번호 바꾸기: node scripts/band_password.mjs <지금 비밀번호> <새 비밀번호>
// (영상 데이터는 그대로, index.html 의 BAND_LOCK 만 새 비밀번호로 다시 잠금)
import fs from 'node:fs';
const [oldPw, newPw] = process.argv.slice(2);
if (!oldPw || !newPw) { console.log('사용법: node scripts/band_password.mjs <지금 비밀번호> <새 비밀번호>'); process.exit(1); }
const HTML = new URL('../index.html', import.meta.url);
const S = '/*BAND_LOCK_START*/', E = '/*BAND_LOCK_END*/';
const html = fs.readFileSync(HTML, 'utf8');
const lock = JSON.parse(html.slice(html.indexOf(S) + S.length, html.indexOf(E)).replace(/^var BAND_LOCK = /, '').replace(/;$/, ''));
const b64 = (u) => Buffer.from(u).toString('base64');
const un = (s) => Buffer.from(s, 'base64');

async function aesKey(pw, salt, iter) {
  const base = await crypto.subtle.importKey('raw', new TextEncoder().encode(pw), 'PBKDF2', false, ['deriveKey']);
  return crypto.subtle.deriveKey({ name: 'PBKDF2', salt, iterations: iter, hash: 'SHA-256' }, base, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
}
let pkcs8;
try { pkcs8 = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: un(lock.iv) }, await aesKey(oldPw, un(lock.salt), lock.iter), un(lock.ct)); }
catch { console.log('지금 비밀번호가 틀렸습니다.'); process.exit(1); }
const salt = crypto.getRandomValues(new Uint8Array(16)), iv = crypto.getRandomValues(new Uint8Array(12));
const ct = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, await aesKey(newPw, salt, lock.iter), pkcs8);
const next = { ...lock, salt: b64(salt), iv: b64(iv), ct: b64(new Uint8Array(ct)) };   // vk(영상 재생 키) 등 다른 칸은 그대로
fs.writeFileSync(HTML, html.replace(html.slice(html.indexOf(S), html.indexOf(E) + E.length), S + 'var BAND_LOCK = ' + JSON.stringify(next) + ';' + E));
console.log('비밀번호를 바꿨습니다. index.html 을 커밋·푸시하면 사이트에 반영됩니다.');
