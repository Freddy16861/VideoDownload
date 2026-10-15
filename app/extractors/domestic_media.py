"""Pass verified domestic parser media to the managed native downloader."""
def media_info(url, platform):
    if platform=='douyin':
        from app.extractors.douyin_engine import _extract_douyin_sync, FEED_UA
        result=_extract_douyin_sync(url);ua=FEED_UA;referer='https://www.douyin.com/'
    elif platform=='xiaohongshu':
        from app.extractors.xhs_engine import _extract_xhs_sync
        result=_extract_xhs_sync(url)
        ua='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36'
        referer='https://www.xiaohongshu.com/'
    else:
        from app.extractors.kuaishou_engine import _extract, MOBILE_UA
        result=_extract(url);ua=MOBILE_UA;referer='https://www.kuaishou.com/'
    if result.status!='ok':raise RuntimeError(result.error or '未获取到媒体')
    options=[f for f in result.formats if not f.is_audio_only]
    if not options:raise RuntimeError('此作品是图集，请逐项保存图片')
    return {'id':platform+'_media','title':result.title,'duration':result.duration,
            'extractor':platform,'webpage_url':url,
            'http_headers':{'User-Agent':ua,'Referer':referer},
            'formats':[{'format_id':f.id,'url':f.direct_url,'ext':'mp4',
                        'width':f.width,'height':f.height,'tbr':f.bitrate/1000 if f.bitrate else None,
                        'filesize':f.filesize,'vcodec':'unknown','acodec':'unknown',
                        'http_headers':{'User-Agent':ua,'Referer':referer}} for f in reversed(options)]}
