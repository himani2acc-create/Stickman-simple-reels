"""Public hosting of the finished reel so Buffer can fetch it by URL.

Replaces render_hindi.upload_video (patched in run_hindi.py).

Order of use:
  1. upload_video(): ONLY the GitHub Release of this repo (public repo, free, needs GH_TOKEN from shorts.yml). Its link is checked and,
     when it serves the video, it is the only URL returned. (A browser may download this link instead of playing it: that is normal,
     Buffer just needs the raw file.)
  2. temp_hosts(): the free temporary hosts (litterbox, tmpfiles, 0x0.st, catbox, uguu). Used only when the GitHub upload or link check
     fails here, or later by pipeline/run_shorts.py when Buffer did not accept the GitHub link.
"""
import os
import time

import requests

UA = {'User-Agent': 'stickman-reels/1.0 (github actions)'}


def log(*a):
    print('[hosting]', *a, flush=True)


def _github_release(path):
    tok = os.environ.get('GH_TOKEN', '').strip()
    repo = os.environ.get('GITHUB_REPOSITORY', '').strip()
    if not tok or not repo:
        raise RuntimeError('GH_TOKEN or GITHUB_REPOSITORY not set')
    h = {'Authorization': 'Bearer ' + tok, 'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28'}
    tag = 'reel-' + (os.environ.get('GITHUB_RUN_NUMBER') or str(int(time.time())))
    api = 'https://api.github.com/repos/' + repo
    r = requests.post(api + '/releases', headers=h, timeout=60,
                      json={'tag_name': tag, 'name': 'Reel ' + tag[5:], 'body': 'Hosted copy for Buffer', 'make_latest': 'false'})
    if r.status_code == 422:
        r = requests.get(api + '/releases/tags/' + tag, headers=h, timeout=60)
    if r.status_code not in (200, 201):
        raise RuntimeError('release HTTP ' + str(r.status_code) + ': ' + r.text[:150])
    rel = r.json()
    for a in rel.get('assets') or []:
        if a.get('name') == 'video.mp4':
            return a['browser_download_url']
    with open(path, 'rb') as fh:
        up = requests.post('https://uploads.github.com/repos/' + repo + '/releases/' + str(rel['id']) + '/assets?name=video.mp4',
                           headers=dict(h, **{'Content-Type': 'video/mp4'}), data=fh, timeout=600)
    if up.status_code not in (200, 201):
        raise RuntimeError('release upload HTTP ' + str(up.status_code) + ': ' + up.text[:150])
    return up.json()['browser_download_url']


def _litterbox(path):
    with open(path, 'rb') as fh:
        r = requests.post('https://litterbox.catbox.moe/resources/internals/api.php', data={'reqtype': 'fileupload', 'time': '72h'},
                          files={'fileToUpload': ('video.mp4', fh, 'video/mp4')}, headers=UA, timeout=300)
    return r.text.strip() if r.status_code == 200 else ''


def _tmpfiles(path):
    with open(path, 'rb') as fh:
        r = requests.post('https://tmpfiles.org/api/v1/upload', files={'file': ('video.mp4', fh, 'video/mp4')}, headers=UA, timeout=300)
    if r.status_code != 200:
        return ''
    u = str((r.json().get('data') or {}).get('url') or '')
    return u.replace('http://', 'https://').replace('tmpfiles.org/', 'tmpfiles.org/dl/', 1) if u and '/dl/' not in u else u


def _0x0(path):
    with open(path, 'rb') as fh:
        r = requests.post('https://0x0.st', files={'file': ('video.mp4', fh, 'video/mp4')}, data={'expires': '72'}, headers=UA, timeout=300)
    return r.text.strip() if r.status_code == 200 else ''


def _catbox(path):
    with open(path, 'rb') as fh:
        r = requests.post('https://catbox.moe/user/api.php', data={'reqtype': 'fileupload'},
                          files={'fileToUpload': ('video.mp4', fh, 'video/mp4')}, headers=UA, timeout=300)
    return r.text.strip() if r.status_code == 200 else ''


def _uguu(path):
    with open(path, 'rb') as fh:
        r = requests.post('https://uguu.se/upload?output=text', files={'files[]': ('video.mp4', fh, 'video/mp4')}, headers=UA, timeout=300)
    return r.text.strip() if r.status_code == 200 else ''


TEMP_HOSTS = [('litterbox', _litterbox), ('tmpfiles', _tmpfiles), ('0x0.st', _0x0), ('catbox', _catbox), ('uguu', _uguu)]


def serves_video(url, min_bytes=100000):
    """True when the URL answers with real video bytes (not an HTML error or preview page), following redirects like Buffer would."""
    try:
        r = requests.get(url, headers=dict(UA, Range='bytes=0-65535'), stream=True, timeout=45, allow_redirects=True)
        ctype = str(r.headers.get('Content-Type', '')).lower()
        ok = r.status_code in (200, 206) and 'text/html' not in ctype
        head = next(r.iter_content(chunk_size=65536), b'') if ok else b''
        r.close()
        return ok and len(head) > 1000 and (b'ftyp' in head[:64] or 'video' in ctype or 'octet-stream' in ctype)
    except Exception as e:  # noqa
        log('check failed for ' + url + ': ' + str(e)[:100])
        return False


def _try(name, fn, path):
    for attempt in range(2):
        try:
            url = fn(path)
            if url.startswith('http'):
                return url
            log(name + ' gave no link: ' + url[:100])
        except Exception as e:  # noqa
            log(name + ' failed (try ' + str(attempt + 1) + '/2): ' + str(e)[:150])
        time.sleep(3)
    return ''


def temp_hosts(path, want=2):
    """Upload to the free temporary hosts until `want` links that serve a video are found. Returns the working URLs (else unchecked ones)."""
    good, unverified = [], []
    for name, fn in TEMP_HOSTS:
        if len(good) >= want:
            break
        url = _try(name, fn, path)
        if not url:
            continue
        if serves_video(url):
            log('uploaded to ' + name + ' (checked ok): ' + url)
            good.append(url)
        else:
            log('uploaded to ' + name + ' but the link does not serve a video: ' + url)
            unverified.append(url)
    return good or unverified


def upload_video(path):
    """GitHub Release only. Temporary hosts are used here only when the GitHub link cannot be made or fails the check."""
    gh = _try('github release', _github_release, path)
    if gh and serves_video(gh):
        log('uploaded to the GitHub release (checked ok): ' + gh)
        return [gh]
    log('GitHub release link not usable' + (' (does not serve a video): ' + gh if gh else '') + ', using the temporary hosts instead')
    return temp_hosts(path) + ([gh] if gh else [])
