"""Decode local app-message cards without fetching links or executing XML content."""
from html import unescape
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET


def parse_share_xml(raw_xml):
    if not isinstance(raw_xml,str) or not raw_xml.strip():return None
    try:root=ET.fromstring(raw_xml)
    except ET.ParseError:return None
    app=root if root.tag=='appmsg' else root.find('.//appmsg')
    if app is None:return None
    def text(path):return (app.findtext(path) or '').strip()
    card_type=text('type')
    share={'kind':{'5':'link','33':'mini_program','36':'mini_program','6':'file','19':'record'}.get(card_type,'app_message')}
    for key,path in {'title':'title','description':'des','url':'url','thumbnail_url':'thumburl','application':'appinfo/appname','author':'author','published_at':'publish_time'}.items():
        value=text(path)
        if value:share[key]=value.replace('&amp;','&') if key in {'url','thumbnail_url'} else unescape(value)
    if 'application' not in share:
        name=(root.findtext('.//appname') or '').strip()
        if name:share['application']=name
    url=share.get('url','')
    try:host=(urlsplit(url).hostname or '').lower()
    except ValueError:host=''
    for suffix,name in [('xiaohongshu.com','xiaohongshu'),('xhslink.com','xiaohongshu'),('douyin.com','douyin'),('mp.weixin.qq.com','wechat_article')]:
        if host==suffix or host.endswith('.'+suffix):share['platform']=name;break
    if card_type in {'33','36'}:
        mini={key:text('weappinfo/'+path) for key,path in {'app_id':'appid','username':'username','page_path':'pagepath'}.items()}
        share['mini_program']={k:v for k,v in mini.items() if v}
    return share


def normalize_history(result,include_xml=False):
    if not isinstance(result,dict):return result
    for session in result.get('sessions',[]):
        for message in session.get('messages',[]):
            if message.get('message_type')==49:
                share=parse_share_xml(message.get('raw_xml'))
                if share:message['share']=share
            if not include_xml:message.pop('raw_xml',None)
    return result
