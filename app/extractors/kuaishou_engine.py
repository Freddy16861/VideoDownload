"""Kuaishou page/metadata adapter; exact content ID, no guessed playback URL."""
import asyncio
import json
import re
from urllib.parse import urlparse, parse_qs
from app.config import DEFAULT_UA
from app.services.safe_http import safe_get, cookie_header
from app.services.download_manager import sanitize_filename
from app.extractors.base import ParsedResult, StreamFormat, GalleryItem

MOBILE_UA='Mozilla/5.0 (Linux; Android 10; Pixel 4) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36'

def _matches_photo(photo, content_id):
    if str(photo.get('id') or photo.get('photoId') or '') == content_id:
        return True
    # Mobile pages use a numeric photoId, and retain the share ID here.
    return parse_qs(photo.get('share_info') or '').get('photoId') == [content_id]

def _media_urls(value):
    if isinstance(value, str):
        return [value] if value.startswith(('http://','https://')) else []
    if isinstance(value, list):
        return [url for item in value for url in _media_urls(item)]
    if isinstance(value, dict):
        return _media_urls(value.get('url') or value.get('json') or [])
    return []

def _mobile_photo(data, content_id):
    if isinstance(data, dict):
        photo=data.get('photo')
        if isinstance(photo,dict) and _matches_photo(photo,content_id):
            result=dict(photo)
            result['_atlas']=data.get('atlas') or (photo.get('ext_params') or {}).get('atlas') or {}
            urls=_media_urls(photo.get('mainMvUrls'))
            if urls:result['photoUrl']=urls[0]
            return result
        for value in data.values():
            result=_mobile_photo(value,content_id)
            if result:return result
    elif isinstance(data,list):
        for value in data:
            result=_mobile_photo(value,content_id)
            if result:return result
    return None

def _find_photo(data, content_id):
    if isinstance(data,dict):
        if _matches_photo(data, content_id) and data.get('photoUrl'):
            return data
        for value in data.values():
            found = _find_photo(value,content_id)
            if found:
                return found
    elif isinstance(data,list):
        for value in data:
            found = _find_photo(value,content_id)
            if found:
                return found
    return None

def _build(photo):
    title=photo.get('caption') or '快手视频'
    url=photo.get('photoUrl')
    width,height=photo.get('width') or 0,photo.get('height') or 0
    resolution=min(width,height) if width and height else None
    formats=[StreamFormat(id='source',label=f'{resolution}P 视频' if resolution else '视频原始流',
                          quality=str(resolution) if resolution else None,direct_url=url,width=width or None,height=height or None),
             StreamFormat(id='audio',label='提取 MP3 原声',ext='mp3',quality='audio',is_audio_only=True,direct_url=url)] if url else []
    gallery=[]
    atlas=photo.get('_atlas') or {}
    cdns=atlas.get('cdn') or [c.get('cdn') for c in atlas.get('cdnList') or [] if isinstance(c,dict)]
    if isinstance(cdns,list) and cdns:
        host=cdns[0]
        # Only the platform's explicit CDN host and absolute media paths.
        if isinstance(host,str) and re.fullmatch(r'[A-Za-z0-9.-]+',host):
            for path in atlas.get('list') or []:
                if isinstance(path,str) and path.startswith('/') and not path.startswith('//'):
                    media='https://'+host+path
                    gallery.append(GalleryItem(url=media,filename=f'kuaishou_image_{len(gallery)+1}.jpg'))
    if not formats and not gallery:raise RuntimeError('作品数据未包含有效视频或图集')
    cover=photo.get('coverUrl') or next(iter(_media_urls(photo.get('coverUrls'))),'')
    return ParsedResult(platform='kuaishou',platform_name='快手',title=title,cover=cover,
                        formats=formats,gallery=gallery,default_download_url=url or gallery[0].url,
                        duration=(photo.get('duration') or 0)/1000 or None,
                        default_filename=sanitize_filename(title)+('.mp4' if formats else '.jpg'))

def _parse_page(response, content_id):
    if response.status_code != 200:return None
    for marker in ('__APOLLO_STATE__','__INITIAL_STATE__','__NEXT_DATA__','INIT_STATE'):
        found=re.search(re.escape(marker)+r'\s*=\s*',response.text)
        if found:
            try:
                data,_=json.JSONDecoder().raw_decode(response.text[found.end():])
                photo=_mobile_photo(data,content_id) or _find_photo(data,content_id)
                if photo:return _build(photo)
            except (ValueError,TypeError,RuntimeError):pass
    return None

def _extract(url):
    try:
        headers={'User-Agent':MOBILE_UA,'Referer':'https://www.kuaishou.com/','Cookie':cookie_header('kuaishou')}
        response=safe_get(url,headers=headers,timeout=8,platform='kuaishou')
        if response.status_code != 200:
            raise RuntimeError(f'平台拒绝访问 ({response.status_code})；请检查分享链接或本地 Cookie')
        match=re.search(r'/(?:short-video|photo)/([\w-]+)',urlparse(response.url).path)
        if not match:
            raise RuntimeError('请使用单条视频的分享链接')
        content_id=match[1]
        result=_parse_page(response,content_id)
        if result:return result
        candidates=[f'https://v.m.chenzhongtech.com/fw/photo/{content_id}',
                    f'https://www.kuaishou.com/short-video/{content_id}']
        for candidate in candidates:
            if candidate==response.url:continue
            try:
                alternate=safe_get(candidate,headers=headers,timeout=8,platform='kuaishou')
                result=_parse_page(alternate,content_id)
                if result:return result
            except Exception:continue
        payload={'operationName':'visionVideoDetail','variables':{'photoId':content_id,'page':'detail'},
                 'query':'query visionVideoDetail($photoId: String, $page: String) { visionVideoDetail(photoId: $photoId, page: $page) { status photo { id caption photoUrl coverUrl width height } } }'}
        detail=safe_get('https://www.kuaishou.com/graphql',headers=headers,timeout=8,method='POST',json_body=payload,platform='kuaishou')
        if detail.status_code != 200:
            raise RuntimeError(f'平台拒绝读取媒体 ({detail.status_code})；可能需要 Cookie')
        photo=_find_photo(detail.json(),content_id)
        if photo:return _build(photo)
        raise RuntimeError('平台未提供可访问视频；可能需要 Cookie，或作品已限制访问')
    except Exception as exc:
        return ParsedResult(status='error',platform='kuaishou',platform_name='快手',error=str(exc)[:400])

async def extract_kuaishou(url):
    return await asyncio.to_thread(_extract,url)
