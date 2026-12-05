"""Buffer publishing: port of the n8n node 'Schedule on Buffer (YouTube + Instagram + Facebook)'.

BUFFER_TOKEN comes from a GitHub Secret. That is all that is needed: no channel ids.
The reel goes to every YouTube and every Instagram channel connected to the Buffer account (looked up through the API with the token),
and to the Facebook channel when one can be picked.
Optional overrides (repository variables) when you want to limit it to specific channels, comma separated for several:
BUFFER_YOUTUBE_CHANNEL_ID, BUFFER_INSTAGRAM_CHANNEL_ID, BUFFER_FACEBOOK_CHANNEL_ID.
The token is never logged: every message that leaves this module is passed through redact().

Thumbnail: Buffer's API rejects a custom thumbnail image on a video (thumbnailUrl), so the renderer puts the thumbnail at the very end of the
video (pipeline/thumb_frame.py) and publish() takes the position of that frame in milliseconds. It is sent as the video asset's
metadata.thumbnailOffset. Buffer supports it for Instagram (also TikTok and Pinterest) only, so only the Instagram post gets it; YouTube and
Facebook are posted as before. When Buffer refuses it, the same post is made again without it, with a warning.
"""
import datetime
import json
import os
import re
import time

import requests

API_URL = 'https://api.buffer.com'
NL = chr(10)


def log(*a):
    print('[buffer]', *a, flush=True)


def _token():
    t = os.environ.get('BUFFER_TOKEN', '').strip()
    if not t:
        raise RuntimeError('BUFFER_TOKEN is not set (add it as a GitHub Actions secret)')
    return t


def redact(text):
    t = os.environ.get('BUFFER_TOKEN', '').strip()
    text = str(text)
    return text.replace(t, '***') if t else text


def call(query, token=None, tries=3):
    """One Buffer GraphQL request. Retries temporary failures (HTTP 429/5xx, network errors)."""
    token = token or _token()
    last = ''
    for i in range(tries):
        try:
            r = requests.post(API_URL, headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
                              data=json.dumps({'query': query}), timeout=60)
            if r.status_code in (429, 500, 502, 503, 504):
                last = 'HTTP ' + str(r.status_code)
            else:
                try:
                    body = r.json()
                except Exception:  # noqa
                    raise RuntimeError('Buffer HTTP ' + str(r.status_code) + ': ' + redact(r.text[:200]))
                if body.get('errors'):
                    raise RuntimeError('Buffer error: ' + redact(json.dumps(body['errors'], ensure_ascii=False))[:400])
                if r.status_code != 200:
                    raise RuntimeError('Buffer HTTP ' + str(r.status_code))
                return body.get('data') or {}
        except requests.RequestException as e:
            last = 'network error: ' + redact(e)[:150]
        if i < tries - 1:
            time.sleep(5 * (i + 1))
    raise RuntimeError('Buffer is not reachable (' + last + ')')


def cap_tags(text, n):
    """The description ends with a hashtag line. YouTube gets all of them; Instagram and Facebook the first n."""
    i = text.rfind(NL + NL)
    if i < 0:
        return text
    tail = text[i + 2:].strip().split()
    if not tail or not all(t[:1] == '#' for t in tail):
        return text
    return text[:i] + NL + NL + ' '.join(tail[:n])


def list_channels(token=None):
    """Every channel of every organization the token can see: [{'id', 'name', 'service'}, ...]."""
    orgs = call('query { account { organizations { id } } }', token)
    out = []
    for org in (orgs.get('account') or {}).get('organizations') or []:
        data = call('query { channels(input: { organizationId: ' + json.dumps(org['id']) + ' }) { id name service } }', token)
        out.extend(data.get('channels') or [])
    return out


def _targets(channels, service, label, env_name):
    """[(display name, channel id)] for one service: the ids in the optional env override, else all connected channels of that service."""
    ids = [x.strip() for x in os.environ.get(env_name, '').split(',') if x.strip()]
    if ids:
        pairs = [(i, None) for i in ids]
    else:
        pairs = [(c.get('id'), c.get('name')) for c in channels() if str(c.get('service')).lower() == service and c.get('id')]
    return [(label if len(pairs) == 1 else label + ': ' + str(cname or cid), cid) for cid, cname in pairs]


def _create_post(token, channel_id, text, due_at, video_url, metadata, thumb_offset=0):
    video = 'url: ' + json.dumps(video_url)
    if thumb_offset:
        video += ', metadata: { thumbnailOffset: ' + str(int(thumb_offset)) + ' }'
    q = ('mutation { createPost(input: { text: ' + json.dumps(text, ensure_ascii=False) + ', channelId: ' + json.dumps(channel_id) +
         ', schedulingType: automatic, mode: customScheduled, dueAt: ' + json.dumps(due_at) +
         ', assets: [{ video: { ' + video + ' } }], metadata: { ' + metadata +
         ' } }) { ... on PostActionSuccess { post { id dueAt status } } ... on MutationError { message } } }')
    res = call(q, token)
    cp = res.get('createPost') or {}
    if cp.get('message'):
        raise RuntimeError(str(cp['message']))
    return (cp.get('post') or {}).get('id')


def _post(token, name, channel_id, text, due_at, video_url, metadata, thumb_offset, out):
    """With the thumbnail offset first; when Buffer does not take it, the same post again without it (plus a warning)."""
    try:
        return _create_post(token, channel_id, text, due_at, video_url, metadata, thumb_offset)
    except Exception as e:  # noqa
        if not thumb_offset:
            raise
        out['warnings'].append(name + ': thumbnail offset not accepted (' + redact(e)[:150] + '), posted without it')
        log(name + ': thumbnail offset not accepted, posting without it')
        return _create_post(token, channel_id, text, due_at, video_url, metadata, 0)


def due_at(seconds=60):
    d = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=seconds)
    return d.strftime('%Y-%m-%dT%H:%M:%S.') + '%03dZ' % (d.microsecond // 1000)


def publish(video_url, title, description, thumbnail_offset_ms=0):
    """Schedule the video on all YouTube and Instagram channels (required) and Facebook (best effort).

    No channel ids needed: channels are looked up from the Buffer account with BUFFER_TOKEN.
    thumbnail_offset_ms: position of the thumbnail frame in the video (the end frame added by pipeline/thumb_frame.py), 0 = none.
    Sent to Instagram only (the only one of the three channels Buffer supports it for).
    Returns {'results': [...], 'errors': [...], 'warnings': [...], 'post_ids': {...}}.
    post_ids keys start with 'YouTube' / 'Instagram' / 'Facebook' (followed by ': <channel name>' when there are several of a kind).
    'errors' lists YouTube / Instagram failures; the caller decides what that means for the run."""
    token = _token()
    cache = []

    def channels():
        if not cache:
            cache.append(list_channels(token))
        return cache[0]

    yt = _targets(channels, 'youtube', 'YouTube', 'BUFFER_YOUTUBE_CHANNEL_ID')
    ig = _targets(channels, 'instagram', 'Instagram', 'BUFFER_INSTAGRAM_CHANNEL_ID')
    out = {'results': [], 'errors': [], 'warnings': [], 'post_ids': {}}
    if not yt:
        out['errors'].append('YouTube: no YouTube channel connected in Buffer')
    if not ig:
        out['errors'].append('Instagram: no Instagram channel connected in Buffer')
    if not yt and not ig:
        raise RuntimeError('No YouTube or Instagram channel found in Buffer. Your Buffer channels: ' +
                           json.dumps([{'name': c.get('name'), 'service': c.get('service')} for c in channels()], ensure_ascii=False))
    title = str(title)[:100]
    due = due_at(60)
    short = cap_tags(title + NL + NL + description, 5)
    yt_meta = 'youtube: { title: ' + json.dumps(title, ensure_ascii=False) + ', categoryId: "22" }'
    ig_meta = 'instagram: { type: reel, shouldShareToFeed: true }'
    jobs = [(n, cid, description, yt_meta, 0) for n, cid in yt] + [(n, cid, short, ig_meta, int(thumbnail_offset_ms or 0)) for n, cid in ig]
    for name, cid, text, meta, offset in jobs:
        try:
            pid = _post(token, name, cid, text, due, video_url, meta, offset, out)
            out['results'].append(name + ' scheduled')
            out['post_ids'][name] = pid
            log(name + ' scheduled')
        except Exception as e:  # noqa
            out['errors'].append(name + ': ' + redact(e)[:300])
            log(name + ' failed: ' + redact(e)[:200])
    try:
        fb_ids = [x.strip() for x in os.environ.get('BUFFER_FACEBOOK_CHANNEL_ID', '').split(',') if x.strip()]
        if not fb_ids:
            fbs = [c for c in channels() if str(c.get('service')).lower() == 'facebook']
            pick = fbs[0] if len(fbs) == 1 else next((c for c in fbs if re.search(r'8\s*minute', str(c.get('name')), re.I)), None)
            if not pick:
                raise RuntimeError('several Facebook channels found, set BUFFER_FACEBOOK_CHANNEL_ID: ' + json.dumps(fbs, ensure_ascii=False)
                                   if fbs else 'no Facebook channel found in Buffer')
            fb_ids = [pick['id']]
        for fb_id in fb_ids:
            pid = _post(token, 'Facebook', fb_id, short, due, video_url, 'facebook: { type: reel }', 0, out)
            out['results'].append('Facebook scheduled')
            out['post_ids']['Facebook' if len(fb_ids) == 1 else 'Facebook: ' + fb_id] = pid
    except Exception as e:  # noqa
        out['warnings'].append('Facebook: ' + redact(e)[:300])
    return out
