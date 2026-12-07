"""
밴드(성도 전용) 영상은 사이트에 암호화해서 올립니다.
- 자동화는 공개 열쇠(band_pub.pem)로 잠그기만 합니다 → 비밀번호가 필요 없음.
- 푸는 열쇠는 성도 비밀번호로 잠겨 index.html 의 BAND_LOCK 에 들어 있습니다 (비밀번호 변경: scripts/band_password.mjs).
- 공개 저장소에 드라이브 파일 ID가 남지 않도록 중복 확인은 해시(dh)로 합니다.
"""
import base64, hashlib, json, os

PUB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'band_pub.pem')


def drive_hash(fid):
    return hashlib.sha256(fid.encode()).hexdigest()


def seal(item):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    pub = serialization.load_pem_public_key(open(PUB, 'rb').read())
    key, iv = AESGCM.generate_key(256), os.urandom(12)
    ct = AESGCM(key).encrypt(iv, json.dumps(item, ensure_ascii=False).encode('utf-8'), None)
    ek = pub.encrypt(key, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    b = lambda x: base64.b64encode(x).decode()
    h = drive_hash(item['drive'])
    return {'id': 'band_' + h[:16], 'dh': h, 'year': item['year'], 'date': item['date'], 'month': item['month'],
            'source': 'band', 'ai': True, 'ai_v': item.get('ai_v', 0), 'ek': b(ek), 'iv': b(iv), 'ct': b(ct)}
