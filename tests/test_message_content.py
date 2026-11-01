import unittest
from weskill.message_content import parse_share_xml,normalize_history

CARD='''<msg><appmsg><title><![CDATA[意大利菜分享]]></title><des>正文摘要</des><type>5</type><url><![CDATA[https://www.xiaohongshu.com/discovery/item/fixture?xsec_token=test&amp;type=normal]]></url></appmsg><appinfo><appname>小红书</appname></appinfo></msg>'''


class CardTests(unittest.TestCase):
    def test_link_preserves_title_and_query_and_does_not_invent_publication_time(self):
        card=parse_share_xml(CARD)
        self.assertEqual(card['title'],'意大利菜分享')
        self.assertEqual(card['url'],'https://www.xiaohongshu.com/discovery/item/fixture?xsec_token=test&type=normal')
        self.assertEqual(card['platform'],'xiaohongshu')
        self.assertEqual(card['application'],'小红书')
        self.assertNotIn('published_at',card)

    def test_xml_is_optional_but_structured_card_is_not(self):
        result={'sessions':[{'messages':[{'message_type':49,'content':'摘要','raw_xml':CARD}]}]}
        normalize_history(result)
        message=result['sessions'][0]['messages'][0]
        self.assertEqual(message['content'],'摘要')
        self.assertIn('url',message['share'])
        self.assertNotIn('raw_xml',message)

    def test_explicit_raw_xml_remains_available(self):
        result={'sessions':[{'messages':[{'message_type':49,'raw_xml':CARD}]}]}
        normalize_history(result,True)
        self.assertEqual(result['sessions'][0]['messages'][0]['raw_xml'],CARD)

    def test_mini_program_without_web_url_is_preserved(self):
        card=parse_share_xml('<msg><appmsg><type>33</type><title>笔记</title><weappinfo><appid>fixture</appid><pagepath>pages/note?id=1</pagepath></weappinfo></appmsg></msg>')
        self.assertEqual(card['kind'],'mini_program')
        self.assertEqual(card['mini_program']['page_path'],'pages/note?id=1')
        self.assertNotIn('url',card)

    def test_malformed_xml_does_not_break_other_messages(self):
        self.assertIsNone(parse_share_xml('<broken'))
        self.assertEqual(normalize_history({'sessions':[{'messages':[{'message_type':1,'content':'hello'}]}]})['sessions'][0]['messages'][0]['content'],'hello')
