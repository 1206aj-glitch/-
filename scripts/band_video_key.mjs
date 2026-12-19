// 밴드 영상 직접 재생용 구글 API 키 넣기: node scripts/band_video_key.mjs <API 키>
// 키는 성도 잠금(공개키)으로 암호화돼 BAND_LOCK.vk 에 들어감 → 비밀번호를 푼 성도 화면에서만 쓰임
import fs from 'node:fs';
const key = process.argv[2];
if (!/^AIza[\w-]{30,}$/.test(key || '')) { console.log('사용법: node scripts/band_video_key.mjs <AIza로 시작하는 API 키>'); process.exit(1); }
const HTML = new URL('../index.html', import.meta.url);
const pem = fs.readFileSync(new URL('band_pub.pem', import.meta.url), 'utf8').replace(/-----[^-]+-----|\s/g, '');
const pub = await crypto.subtle.importKey('spki', Buffer.from(pem, 'base64'), { name: 'RSA-OAEP', hash: 'SHA-256' }, false, ['encrypt']);
const S = '/*BAND_LOCK_START*/', E = '/*BAND_LOCK_END*/';
const html = fs.readFileSync(HTML, 'utf8');
const lock = JSON.parse(html.slice(html.indexOf(S) + S.length, html.indexOf(E)).replace(/^var BAND_LOCK = /, '').replace(/;$/, ''));
lock.vk = Buffer.from(await crypto.subtle.encrypt({ name: 'RSA-OAEP' }, pub, new TextEncoder().encode(key))).toString('base64');
fs.writeFileSync(HTML, html.replace(html.slice(html.indexOf(S), html.indexOf(E) + E.length), S + 'var BAND_LOCK = ' + JSON.stringify(lock) + ';' + E));
console.log('영상 재생 키를 넣었습니다. index.html 을 커밋·푸시하면 사이트에 반영됩니다.');
