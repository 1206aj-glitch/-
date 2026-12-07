#!/usr/bin/env python3
"""
유튜브 채널의 새 설교 영상을 index.html 에 자동으로 추가합니다.

- API 키 없이 YouTube RSS 피드를 사용합니다 (최근 영상 15개).
- 채널은 CHANNEL_ID 환경변수 → index.html 의 YT_EMBED.channel → 기존 설교 영상에서 자동 확인 순으로 정합니다.
- 이미 있는 영상(같은 영상 ID)은 건너뜁니다.
- GitHub Actions(.github/workflows/youtube-sync.yml)가 매주 실행합니다.
"""
import json, os, re, sys, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ai_enrich
import drive_ingest
import band_lock
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = os.path.join(ROOT, 'index.html')
KEYWORD = os.environ.get('SERMON_KEYWORD', '설교|예배|말씀').strip()
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36',
      'Accept-Language': 'ko-KR,ko;q=0.9'}

AUTO_S, AUTO_E = '/*AUTO_SERMONS_START*/', '/*AUTO_SERMONS_END*/'
EMBED_S, EMBED_E = '/*YT_EMBED_START*/', '/*YT_EMBED_END*/'

BOOKS = ['창세기','출애굽기','레위기','민수기','신명기','여호수아','사사기','룻기','사무엘상','사무엘하','열왕기상','열왕기하',
 '역대상','역대하','에스라','느헤미야','에스더','욥기','시편','잠언','전도서','아가','이사야','예레미야','예레미야애가','에스겔',
 '다니엘','호세아','요엘','아모스','오바댜','요나','미가','나훔','하박국','스바냐','학개','스가랴','말라기','마태복음','마가복음',
 '누가복음','요한복음','사도행전','로마서','고린도전서','고린도후서','갈라디아서','에베소서','빌립보서','골로새서','데살로니가전서',
 '데살로니가후서','디모데전서','디모데후서','디도서','빌레몬서','히브리서','야고보서','베드로전서','베드로후서','요한1서','요한2서',
 '요한3서','유다서','요한계시록']


def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode('utf-8', 'replace')


def read_block(html, s, e):
    i, j = html.find(s), html.find(e)
    if i == -1 or j == -1:
        return None
    return html[i + len(s):j]


def resolve_channel(html):
    cid = os.environ.get('CHANNEL_ID', '').strip()
    if re.fullmatch(r'UC[\w-]{22}', cid):
        return cid
    embed = read_block(html, EMBED_S, EMBED_E) or ''
    m = re.search(r'"channel"\s*:\s*"(UC[\w-]{22})"', embed)
    if m:
        return m.group(1)
    # 기존 설교 영상 ID로 채널을 찾아냄
    seeds = re.findall(r'\bid\s*:\s*"([\w-]{11})"', html) + re.findall(r'"id"\s*:\s*"([\w-]{11})"', html)
    for vid in seeds[:6]:
        try:
            page = fetch('https://www.youtube.com/watch?v=' + vid)
        except Exception as ex:
            print('  영상 페이지 조회 실패', vid, ex)
            continue
        m = (re.search(r'itemprop="channelId"\s+content="(UC[\w-]{22})"', page)
             or re.search(r'"channelId"\s*:\s*"(UC[\w-]{22})"', page)
             or re.search(r'/channel/(UC[\w-]{22})', page))
        if m:
            print('  채널 확인 (영상 %s 기준): %s' % (vid, m.group(1)))
            return m.group(1)
    sys.exit('채널을 확인하지 못했습니다. 워크플로 파일의 CHANNEL_ID 에 채널 ID(UC...)를 넣어주세요.')


def build_item(vid, title, published, desc):
    title = title.strip()
    desc = (desc or '').replace('\r', '')
    m = re.search(r'(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일', title) or \
        re.search(r'(\d{4})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})', title)
    if m:
        date = '%s-%02d-%02d' % (m.group(1), int(m.group(2)), int(m.group(3)))
    else:
        dt = datetime.fromisoformat(published.replace('Z', '+00:00')).astimezone(timezone(timedelta(hours=9)))
        date = dt.strftime('%Y-%m-%d')

    tl, seen = [], set()
    for line in desc.split('\n'):
        tm = re.match(r'^\s*[\[(]?\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\s*[\])]?\s*[-–—:|]?\s*(.+)$', line)
        if not tm:
            continue
        h, mi, s = int(tm.group(1) or 0), int(tm.group(2)), int(tm.group(3))
        secs = h * 3600 + mi * 60 + s
        t = tm.group(4).strip()
        if not t or secs in seen:
            continue
        seen.add(secs)
        tl.append({'time': '[%02d:%02d:%02d]' % (h, mi, s), 'secs': secs, 'title': t})
    tl.sort(key=lambda x: x['secs'])

    scripture = ''
    names = sorted(BOOKS, key=len, reverse=True)
    sm = re.search('(' + '|'.join(names) + r')\s*(\d+)\s*(?:장|편|:)\s*(\d+)(?:\s*[~\-–]\s*(\d+))?', title + '\n' + desc)
    if sm:
        unit = '편' if sm.group(1) == '시편' else '장'
        scripture = '%s %s%s %s%s절' % (sm.group(1), sm.group(2), unit, sm.group(3), ('~' + sm.group(4)) if sm.group(4) else '')

    tags = re.findall(r'#[^\s#]+', desc)[:8]
    notes = ('💡 주요 키워드: ' + ' '.join(tags)) if tags else ''

    body = ' '.join(l for l in desc.split('\n')
                    if l.strip() and not re.match(r'^\s*[\[(]?\s*(\d{1,2}:)?\d{1,2}:\d{2}', l)
                    and not re.match(r'^\s*#', l) and 'http' not in l)
    body = re.sub(r'\s+', ' ', body).strip()
    summary = (body[:400] + ('…' if len(body) > 400 else '')) if body else \
        '(자동 등록된 설교입니다 · 요약은 관리자 화면에서 작성할 수 있습니다)'

    cat = '통합설교'
    for k, v in [('음악설교','음악설교'),('비전설교','비전설교'),('영화설교','영화설교'),('문학설교','문학설교'),
                 ('통합설교','통합설교'),('통합예배','통합설교'),('주일','주일예배'),('부활','주일예배'),
                 ('성탄','주일예배'),('감사','주일예배')]:
        if k in title:
            cat = v
            break

    return {'year': date[:4], 'id': vid, 'title': title, 'date': date, 'month': '%d월' % int(date[5:7]),
            'categoryKo': cat, 'scripture': scripture, 'summary': summary, 'notes': notes, 'timeline': tl}



API_KEY = os.environ.get('YT_API_KEY', '').strip()


def api(path, **params):
    q = urllib.parse.urlencode(dict(params, key=API_KEY))
    with urllib.request.urlopen('https://www.googleapis.com/youtube/v3/%s?%s' % (path, q), timeout=30) as r:
        return json.loads(r.read().decode('utf-8'))


def channel_from_api(html):
    """기존 설교 영상 ID로 채널을 확인 (가장 정확)"""
    seeds = list(dict.fromkeys(re.findall(r'\bid\s*:\s*"([\w-]{11})"', html) + re.findall(r'"id"\s*:\s*"([\w-]{11})"', html)))[:20]
    j = api('videos', part='snippet', id=','.join(seeds))
    counts, names = {}, {}
    for it in j.get('items', []):
        c = it['snippet']['channelId']
        counts[c] = counts.get(c, 0) + 1
        names[c] = it['snippet'].get('channelTitle', '')
    if not counts:
        sys.exit('기존 설교 영상으로 채널을 찾지 못했습니다.')
    cid = max(counts, key=counts.get)
    print('  채널 확인 (기존 설교 영상 기준):', cid, names.get(cid, ''))
    return cid


def entries_from_api(channel, since_date):
    """업로드 목록을 최신순으로 읽어 since_date 이전 영상이 나올 때까지 (최대 200개)"""
    uploads = 'UU' + channel[2:]
    out, token = [], None
    for _ in range(4):
        params = dict(part='snippet,contentDetails,status', playlistId=uploads, maxResults=50)
        if token:
            params['pageToken'] = token
        j = api('playlistItems', **params)
        stop = False
        for it in j.get('items', []):
            sn = it['snippet']
            if it.get('status', {}).get('privacyStatus') not in (None, 'public'):
                continue
            pub = it['contentDetails'].get('videoPublishedAt') or sn.get('publishedAt', '')
            out.append({'vid': it['contentDetails']['videoId'], 'title': sn.get('title', ''),
                        'published': pub, 'desc': sn.get('description', ''), 'pending': False})
            if since_date and pub[:10] < since_date:
                stop = True
        token = j.get('nextPageToken')
        if stop or not token:
            break
    print('  YouTube API 사용: 영상 %d개 확인' % len(out))
    return out


NS = {'a': 'http://www.w3.org/2005/Atom', 'yt': 'http://www.youtube.com/xml/schemas/2015',
      'media': 'http://search.yahoo.com/mrss/'}


def entries_from_rss(xml):
    root = ET.fromstring(xml)
    out = []
    for e in root.findall('a:entry', NS):
        stats = e.find('media:group/media:community/media:statistics', NS)
        out.append({'vid': e.findtext('yt:videoId', '', NS), 'title': e.findtext('a:title', '', NS),
                    'published': e.findtext('a:published', '', NS),
                    'desc': e.findtext('media:group/media:description', '', NS),
                    'pending': stats is not None and stats.get('views') == '0'})
    return out


def entries_from_pages(channel, existing):
    """RSS가 막혔을 때: 채널의 동영상/실시간 목록 페이지와 각 영상 페이지에서 직접 정보를 읽음"""
    ids = []
    for tab in ('videos', 'streams'):
        try:
            page = fetch('https://www.youtube.com/channel/%s/%s' % (channel, tab))
        except Exception as ex:
            print('  목록 페이지 조회 실패', tab, ex)
            continue
        for v in re.findall(r'"videoId":"([\w-]{11})"', page):
            if v not in ids:
                ids.append(v)
    out = []
    for vid in [v for v in ids if v not in existing][:20]:
        try:
            w = fetch('https://www.youtube.com/watch?v=' + vid)
            m = re.search(r'ytInitialPlayerResponse\s*=\s*(\{.+?\})\s*;\s*(?:var\s|</script>)', w, re.S)
            pr = json.loads(m.group(1))
        except Exception as ex:
            print('  영상 정보 조회 실패', vid, ex)
            continue
        vd = pr.get('videoDetails', {})
        if not vd.get('title'):
            print('  영상 정보 차단됨(유튜브 봇 확인 페이지):', vid)
            continue
        mf = pr.get('microformat', {}).get('playerMicroformatRenderer', {})
        live = mf.get('liveBroadcastDetails', {})
        published = mf.get('publishDate') or mf.get('uploadDate') or datetime.now(timezone.utc).isoformat()
        if len(published) == 10:
            published += 'T00:00:00+09:00'
        out.append({'vid': vid, 'title': vd.get('title', ''), 'published': published,
                    'desc': vd.get('shortDescription', ''),
                    'pending': bool(vd.get('isUpcoming') or live.get('isLiveNow'))})
    return out


def get_entries(channel, existing):
    if os.environ.get('RSS_FILE'):
        return entries_from_rss(open(os.environ['RSS_FILE'], encoding='utf-8').read())
    urls = ['https://www.youtube.com/feeds/videos.xml?channel_id=' + channel,
            'https://www.youtube.com/feeds/videos.xml?playlist_id=UU' + channel[2:]]
    for attempt in range(3):
        for u in urls:
            try:
                ents = entries_from_rss(fetch(u))
                print('  RSS 사용:', u)
                return ents
            except Exception as ex:
                print('  RSS 실패 (%d회차): %s %s' % (attempt + 1, u, ex))
        time.sleep(5)
    print('  RSS를 쓸 수 없어 채널 페이지에서 직접 확인합니다')
    return entries_from_pages(channel, existing)


SKIP_FILE = os.path.join(ROOT, 'scripts', 'backfill_skip.json')
BACKFILL_FROM = os.environ.get('BACKFILL_FROM_YEAR', '2017').strip() or '0000'   # 이 해까지 거슬러 올라감
BACKFILL = os.environ.get('BACKFILL', 'on').strip().lower() not in ('', '0', 'off', 'no', 'false')


def all_uploads(channel):
    """채널 업로드 영상 전체 (최신순, 최대 3000개)"""
    uploads = 'UU' + channel[2:]
    out, token = [], None
    for _ in range(60):
        params = dict(part='snippet,contentDetails,status', playlistId=uploads, maxResults=50)
        if token:
            params['pageToken'] = token
        j = api('playlistItems', **params)
        for it in j.get('items', []):
            if it.get('status', {}).get('privacyStatus') not in (None, 'public'):
                continue
            sn = it['snippet']
            out.append({'vid': it['contentDetails']['videoId'], 'title': sn.get('title', ''),
                        'published': it['contentDetails'].get('videoPublishedAt') or sn.get('publishedAt', ''),
                        'desc': sn.get('description', '')})
        token = j.get('nextPageToken')
        if not token:
            break
    return out


def backfill(channel, auto, existing, dates, slots):
    """2026년 정리가 끝나면 지난 설교를 최신→과거 순으로 한 편씩: AI 정리에 성공한 것만 추가 (빈 설교는 올리지 않음).
    반환: (추가한 편수, 남은 후보가 있는지)"""
    try:
        skip = set(json.load(open(SKIP_FILE, encoding='utf-8')))
    except Exception:
        skip = set()
    kw = re.compile(KEYWORD) if KEYWORD else None
    cands = []
    for ent in all_uploads(channel):
        vid = ent['vid']
        if not vid or vid in existing or vid in skip or (kw and not kw.search(ent['title'])):
            continue
        item = build_item(vid, ent['title'], ent['published'], ent['desc'])
        if item['year'] < BACKFILL_FROM:
            continue
        if item['date'] in dates:
            skip.add(vid)          # 같은 날짜 설교가 이미 있음 → 재업로드·편집본으로 보고 제외
            continue
        cands.append(item)
    cands.sort(key=lambda x: x['date'], reverse=True)
    print('  지난 설교 채우기: 후보 %d편 → 이번에 최대 %d편' % (len(cands), slots))
    added, tried = 0, 0
    for item in cands[:slots]:
        if tried:
            time.sleep(ai_enrich.PAUSE)
        tried += 1
        try:
            res, model = ai_enrich.ask_gemini(item['title'], item['date'], item['id'])
        except ai_enrich.DailyQuotaExceeded:
            print('  오늘 무료 한도에 도달 — 지난 설교는 다음 실행에서 이어서 추가합니다')
            ai_enrich.enrich.quota_hit = True
            ai_enrich.mark_quota_used_up()
            break
        except ai_enrich.ServiceBusy as ex:
            print('  Gemini 서버 혼잡 — 이번 회차는 여기까지 |', str(ex)[:200])
            ai_enrich.enrich.busy = True
            break
        except Exception as ex:
            print('  지난 설교 정리 실패:', item['date'], item['title'], '|', str(ex)[:300])
            if 'PERMISSION_DENIED' in str(ex) or 'permission_denied' in str(ex):
                skip.add(item['id'])   # 볼 수 없는 영상 → 다음부터 건너뜀
            continue
        ai_enrich._to_item(item, res)
        auto.append(item)
        existing.add(item['id'])
        dates.add(item['date'])
        added += 1
        ai_enrich.progress()
        print('  지난 설교 추가 (%s): %s %s · 타임라인 %d개 · %s' % (
            model, item['date'], item['title'], len(item['timeline']), item.get('scripture', '')))
    json.dump(sorted(skip), open(SKIP_FILE, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
    return added, len(cands) > tried


def save_auto(auto):
    """현재 AUTO_SERMONS 를 index.html 에 기록"""
    html = open(HTML, encoding='utf-8').read()
    auto.sort(key=lambda x: x['date'])
    data = json.dumps(auto, ensure_ascii=False).replace('</', '<\\/')
    old_block = AUTO_S + read_block(html, AUTO_S, AUTO_E) + AUTO_E
    open(HTML, 'w', encoding='utf-8').write(html.replace(old_block, AUTO_S + 'var AUTO_SERMONS = ' + data + ';' + AUTO_E))


def checkpoint(auto):
    """GitHub Actions 안에서: 한 편 정리될 때마다 바로 커밋·푸시 → 회차가 끝나기 전에도 사이트에 반영"""
    import subprocess
    save_auto(auto)
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        return
    files = ['index.html'] + [f for f in ('scripts/backfill_skip.json', 'scripts/ai_state.json', 'scripts/drive_skip.json')
                              if os.path.exists(os.path.join(ROOT, f))]
    run = lambda *a: subprocess.run(list(a), cwd=ROOT, check=True, capture_output=True, text=True)
    run('git', 'config', 'user.name', 'github-actions[bot]')
    run('git', 'config', 'user.email', '41898282+github-actions[bot]@users.noreply.github.com')
    run('git', 'add', *files)
    if subprocess.run(['git', 'diff', '--cached', '--quiet'], cwd=ROOT).returncode == 0:
        return
    run('git', 'commit', '-m', '유튜브 새 설교 자동 추가 / AI 정리 (진행 중 저장)')
    for _ in range(3):
        try:
            run('git', 'pull', '--rebase', '-X', 'theirs')
            run('git', 'push')
            print('  → 사이트에 바로 저장함')
            return
        except subprocess.CalledProcessError as ex:
            print('  (푸시 재시도)', (ex.stderr or '')[:200])
            time.sleep(5)


def main():
    html = open(HTML, encoding='utf-8').read()
    if AUTO_S not in html:
        sys.exit('index.html 에 자동 등록 영역(AUTO_SERMONS)이 없습니다.')

    auto = json.loads(read_block(html, AUTO_S, AUTO_E).strip().removeprefix('var AUTO_SERMONS =').rstrip(';').strip() or '[]')
    for it in auto:   # 밴드 영상 분류는 제목 기준(수요·금요·새벽예배)으로 맞춤
        if it.get('source') == 'band' and 'title' in it:   # 예전 평문 항목만 (암호화 항목은 drive_ingest에서 분류됨)
            it['categoryKo'] = drive_ingest.band_category(it['title'])
    sealed = {it['dh'] for it in auto if it.get('dh')}   # 평문 밴드 영상이 남아 있으면 암호화(이미 암호화된 것은 버림)
    auto[:] = [it if not it.get('drive') else band_lock.seal(it) for it in auto
               if not (it.get('drive') and band_lock.drive_hash(it['drive']) in sealed)]
    ai_enrich.progress.hook = lambda: checkpoint(auto)   # 한 편씩 바로 사이트에 저장
    existing = set(re.findall(r'\bid\s*:\s*"([\w-]{11})"', html)) | set(re.findall(r'"id"\s*:\s*"([\w-]{11})"', html))

    dates = re.findall(r'date\s*:\s*"(\d{4}-\d{2}-\d{2})"', html) + re.findall(r'"date"\s*:\s*"(\d{4}-\d{2}-\d{2})"', html)
    latest = max(dates) if dates else ''
    if API_KEY:
        channel = channel_from_api(html)
        entries = entries_from_api(channel, latest)
    else:
        print('  (YT_API_KEY 미설정 — 키 없이 RSS/페이지 방식 시도)')
        channel = resolve_channel(html)
        entries = get_entries(channel, existing)
    if not entries:
        sys.exit('유튜브에서 영상 목록을 가져오지 못했습니다. 저장소 Settings > Secrets and variables > Actions 에 YT_API_KEY 를 등록해 주세요.')
    kw = re.compile(KEYWORD) if KEYWORD else None
    added = []
    for ent in entries:
        vid, title, published, desc = ent['vid'], ent['title'], ent['published'], ent['desc']
        if not vid or vid in existing:
            continue
        if kw and not kw.search(title):
            print('  제외(제목 필터):', title)
            continue
        if ent.get('pending'):
            print('  보류(아직 공개 전 예약/라이브):', title)
            continue
        item = build_item(vid, title, published, desc)
        if latest and item['date'] < latest:
            continue  # 이미 정리된 설교보다 이전 영상(지난해 영상, 재업로드본 등)은 추가하지 않음
        auto.append(item)
        existing.add(vid)
        added.append(item)
        print('  추가:', item['date'], item['title'])

    # 채널 ID를 페이지 설정에도 기록 (관리자 화면 '지금 동기화'용)
    embed = read_block(html, EMBED_S, EMBED_E)
    if embed is not None and '"channel":""' in embed:
        html = html.replace(EMBED_S + embed + EMBED_E,
                            EMBED_S + embed.replace('"channel":""', '"channel":"%s"' % channel) + EMBED_E)

    # 새로 추가됐거나 아직 정리 안 된 설교를 Gemini로 요약·타임라인 정리
    enriched = ai_enrich.enrich(auto)
    more = ai_enrich.enrich.more

    # 올해 설교 정리가 다 끝났고 한도가 남았으면 → 지난 설교(2025년 이전)를 과거 방향으로 채움
    pending_now = [a for a in auto if ai_enrich.waiting(a)]   # 올해(최신) 설교가 항상 먼저, 그다음 지난 설교
    slots = ai_enrich.MAX_PER_RUN - enriched - ai_enrich.enrich.failed
    dset = set(dates) | {a['date'] for a in auto}

    if drive_ingest.FOLDER and (ai_enrich.quota_used_up() or ai_enrich.enrich.quota_hit):
        print('  밴드 영상: 오늘 AI 무료 한도를 다 써서 대기 — 한국 오후 5시 한도 초기화 후 가장 먼저 정리합니다')
    # 밴드 영상(구글 드라이브 폴더) — 올해 유튜브 설교 다음, 지난 유튜브 설교보다 먼저.
    # 같은 설교가 유튜브 채널에 있으면(같은 날짜) 유튜브 쪽을 쓰므로 건너뜀
    # Gemini 앱으로 미리 정리해 둔 결과(scripts/band_manual.json)는 한도와 상관없이 매번 반영
    if drive_ingest.FOLDER and not pending_now:
        ai_ok = (slots > 0 and not ai_enrich.enrich.quota_hit
                 and not ai_enrich.enrich.busy and not ai_enrich.quota_used_up())
        yt_dates = set()
        if API_KEY:
            kw = re.compile(KEYWORD) if KEYWORD else None
            for ent in all_uploads(channel):
                if not kw or kw.search(ent['title']):
                    yt_dates.add(build_item(ent['vid'], ent['title'], ent['published'], ent['desc'])['date'])
        n, left = drive_ingest.ingest(auto, dset | yt_dates, min(slots, 2) if ai_ok else 0)
        enriched += n
        slots = max(0, slots - n)
        more = more or (left and not ai_enrich.enrich.quota_hit and not ai_enrich.enrich.busy and n > 0)

    if (BACKFILL and API_KEY and ai_enrich.GEMINI_KEY and not pending_now and slots > 0
            and not ai_enrich.enrich.quota_hit and not ai_enrich.enrich.busy and not ai_enrich.quota_used_up()):
        n, left = backfill(channel, auto, existing, dset, slots)
        enriched += n
        if n:
            print('  지난 설교 %d편 추가' % n)
        more = more or (left and not ai_enrich.enrich.quota_hit and not ai_enrich.enrich.busy and n > 0)

    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
            if more:
                f.write('more=true\n')
            elif ai_enrich.enrich.busy:
                f.write('busy=true\n')   # 서버 혼잡 → 20분 뒤 다시

    auto_before = read_block(open(HTML, encoding='utf-8').read(), AUTO_S, AUTO_E)
    auto.sort(key=lambda x: x['date'])
    unchanged = ('var AUTO_SERMONS = ' + json.dumps(auto, ensure_ascii=False).replace('</', '<\\/') + ';') == auto_before
    if not added and not enriched and embed is not None and unchanged and html == open(HTML, encoding='utf-8').read():
        print('새 설교 없음')
        if ai_enrich.enrich.failed and not ai_enrich.enrich.quota_hit and not ai_enrich.enrich.busy:
            sys.exit('AI 정리에 실패했습니다. 위 로그의 오류 내용을 확인하세요 (GEMINI_API_KEY 등).')
        return

    # 중간 저장(checkpoint)으로 파일이 갱신됐을 수 있으므로 디스크의 최신 파일 기준으로 저장
    fresh = open(HTML, encoding='utf-8').read()
    e2 = read_block(fresh, EMBED_S, EMBED_E)
    if e2 is not None and '"channel":""' in e2:
        fresh = fresh.replace(EMBED_S + e2 + EMBED_E, EMBED_S + e2.replace('"channel":""', '"channel":"%s"' % channel) + EMBED_E)
        open(HTML, 'w', encoding='utf-8').write(fresh)
    save_auto(auto)
    print('완료: 새 설교 %d편 추가, AI 정리 %d편' % (len(added), enriched))
    if ai_enrich.enrich.failed and not enriched and not ai_enrich.enrich.quota_hit and not ai_enrich.enrich.busy:
        sys.exit('AI 정리에 실패했습니다. 위 로그의 오류 내용을 확인하세요 (GEMINI_API_KEY 등).')


if __name__ == '__main__':
    main()
