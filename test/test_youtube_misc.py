#!/usr/bin/env python
from __future__ import unicode_literals

# Allow direct execution
import json
import os
import sys
import unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from test.helper import FakeYDL
from youtube_dl.extractor import YoutubeIE
from youtube_dl.extractor import youtube as youtube_module
from youtube_dl.utils import parse_qs


class TestYoutubeMisc(unittest.TestCase):
    def test_youtube_extract(self):
        assertExtractId = lambda url, id: self.assertEqual(YoutubeIE.extract_id(url), id)
        assertExtractId('http://www.youtube.com/watch?&v=BaW_jenozKc', 'BaW_jenozKc')
        assertExtractId('https://www.youtube.com/watch?&v=BaW_jenozKc', 'BaW_jenozKc')
        assertExtractId('https://www.youtube.com/watch?feature=player_embedded&v=BaW_jenozKc', 'BaW_jenozKc')
        assertExtractId('https://www.youtube.com/watch_popup?v=BaW_jenozKc', 'BaW_jenozKc')
        assertExtractId('http://www.youtube.com/watch?v=BaW_jenozKcsharePLED17F32AD9753930', 'BaW_jenozKc')
        assertExtractId('BaW_jenozKc', 'BaW_jenozKc')

    def test_youtube_auto_dub_captions(self):
        # https://github.com/ytdl-org/youtube-dl/issues/33300
        asr_langs = ['fr', 'de', 'en', 'es', 'uk']
        tlangs = asr_langs + ['ja', 'ko', 'it', 'pt', 'pl', 'nl', 'sv']

        def make_captions(prefix):
            return {
                'playerCaptionsTracklistRenderer': {
                    'captionTracks': [
                        {
                            'baseUrl': 'https://www.youtube.com/api/timedtext?v=BaW_jenozKc&lang=en-GB&xosf=1',
                            'languageCode': 'en-GB',
                        },
                    ] + [
                        {
                            'baseUrl': 'https://www.youtube.com/api/timedtext?v=BaW_jenozKc&kind=asr&lang=%s&src=%s&xosf=1' % (lang, prefix),
                            'languageCode': lang,
                            'kind': 'asr',
                            'isTranslatable': True,
                        }
                        for lang in asr_langs
                    ],
                    'translationLanguages': [
                        {'languageCode': lang} for lang in tlangs
                    ],
                    'audioTracks': [
                        {'captionTrackIndices': [3], 'defaultCaptionTrackIndex': 3},
                    ],
                    'defaultAudioTrackIndex': 0,
                },
            }

        def make_player_response(prefix):
            return {
                'playabilityStatus': {'status': 'OK'},
                'videoDetails': {
                    'videoId': 'BaW_jenozKc',
                    'title': 'Test video',
                    'lengthSeconds': '10',
                },
                'streamingData': {
                    'adaptiveFormats': [
                        {
                            'itag': 140,
                            'url': 'https://example.com/audio_%s' % lang,
                            'mimeType': 'audio/mp4; codecs="mp4a.40.2"',
                            'audioQuality': 'AUDIO_QUALITY_MEDIUM',
                            'contentLength': '1024',
                            'audioTrack': {
                                'id': '%s.4' % lang,
                                'audioIsDefault': lang == 'en',
                            },
                        }
                        for lang in asr_langs
                    ],
                },
                'captions': make_captions(prefix),
            }

        web_pr = make_player_response('web')
        api_pr = make_player_response('api')
        webpage = (
            '<html><script>var ytInitialPlayerResponse = %s;</script>'
            '<script>var ytInitialData = {};</script></html>' % json.dumps(web_pr))

        ydl = FakeYDL()
        ie = YoutubeIE(ydl)
        ie._download_webpage = lambda *args, **kwargs: webpage
        ie._call_api = lambda ep, *args, **kwargs: api_pr if ep == 'player' else {}
        ie._extract_player_url = lambda *args, **kwargs: None
        ie._extract_ytcfg = lambda *args, **kwargs: {}
        ie._extract_signature_timestamp = lambda *args, **kwargs: None

        orig_update_url_query = youtube_module.update_url_query
        timedtext_calls = [0]

        def counting_update_url_query(url, query):
            if 'api/timedtext' in url:
                timedtext_calls[0] += 1
            return orig_update_url_query(url, query)

        youtube_module.update_url_query = counting_update_url_query
        try:
            info = ie._real_extract('https://www.youtube.com/watch?v=BaW_jenozKc')
        finally:
            youtube_module.update_url_query = orig_update_url_query

        self.assertIn('en-GB', info['subtitles'])
        auto_caps = info['automatic_captions']
        for lang in asr_langs:
            self.assertIn(lang, auto_caps)
            qs = parse_qs(auto_caps[lang][0]['url'])
            self.assertEqual(qs.get('lang'), [lang])
            self.assertEqual(qs.get('src'), ['api'])
            self.assertNotIn('tlang', qs)
            self.assertNotIn('xosf', qs)

        for lang in ('ja', 'ko'):
            self.assertIn(lang, auto_caps)
            qs = parse_qs(auto_caps[lang][0]['url'])
            self.assertEqual(qs.get('lang'), ['en'])
            self.assertEqual(qs.get('src'), ['api'])
            self.assertEqual(qs.get('tlang'), [lang])
            self.assertNotIn('xosf', qs)

        # Translations must be generated once, not once per ASR track per player response
        self.assertLessEqual(timedtext_calls[0], 100)

    def test_youtube_auto_dub_captions_fallback_and_no_asr(self):
        # Fallback when audioTracks/defaultAudioTrackIndex is absent:
        # default format audioIsDefault selects the translation source,
        # translatable tracks take priority over non-translatable default tracks,
        # and non-ASR-only responses do not populate automatic_captions.
        def run_case(captions, adaptive_formats):
            pr = {
                'playabilityStatus': {'status': 'OK'},
                'videoDetails': {
                    'videoId': 'BaW_jenozKc',
                    'title': 'Test video',
                    'lengthSeconds': '10',
                },
                'streamingData': {'adaptiveFormats': adaptive_formats},
                'captions': captions,
            }
            webpage = (
                '<html><script>var ytInitialPlayerResponse = %s;</script>'
                '<script>var ytInitialData = {};</script></html>' % json.dumps(pr))
            ie = YoutubeIE(FakeYDL())
            ie._download_webpage = lambda *args, **kwargs: webpage
            ie._call_api = lambda *args, **kwargs: {}
            ie._extract_player_url = lambda *args, **kwargs: None
            ie._extract_ytcfg = lambda *args, **kwargs: {}
            ie._extract_signature_timestamp = lambda *args, **kwargs: None
            return ie._real_extract('https://www.youtube.com/watch?v=BaW_jenozKc')

        formats = [
            {
                'itag': 140,
                'url': 'https://example.com/audio_fr',
                'mimeType': 'audio/mp4; codecs="mp4a.40.2"',
                'audioQuality': 'AUDIO_QUALITY_MEDIUM',
                'contentLength': '1024',
                'audioTrack': {'id': 'fr.4', 'audioIsDefault': False},
            },
            {
                'itag': 140,
                'url': 'https://example.com/audio_en',
                'mimeType': 'audio/mp4; codecs="mp4a.40.2"',
                'audioQuality': 'AUDIO_QUALITY_MEDIUM',
                'contentLength': '1024',
                'audioTrack': {'id': 'en-US.4', 'audioIsDefault': True},
            },
        ]
        captions = {
            'playerCaptionsTracklistRenderer': {
                'captionTracks': [
                    {
                        'baseUrl': 'https://www.youtube.com/api/timedtext?v=BaW_jenozKc&kind=asr&lang=fr',
                        'languageCode': 'fr',
                        'kind': 'asr',
                    },
                    {
                        'baseUrl': 'https://www.youtube.com/api/timedtext?v=BaW_jenozKc&kind=asr&lang=en',
                        'languageCode': 'en',
                        'kind': 'asr',
                    },
                ],
                'translationLanguages': [{'languageCode': 'ja'}],
            },
        }
        info = run_case(captions, formats)
        self.assertEqual(parse_qs(info['automatic_captions']['ja'][0]['url']).get('lang'), ['en'])

        non_translatable_default_captions = {
            'playerCaptionsTracklistRenderer': {
                'captionTracks': [
                    {
                        'baseUrl': 'https://www.youtube.com/api/timedtext?v=BaW_jenozKc&kind=asr&lang=en',
                        'languageCode': 'en',
                        'kind': 'asr',
                        'isTranslatable': False,
                    },
                    {
                        'baseUrl': 'https://www.youtube.com/api/timedtext?v=BaW_jenozKc&kind=asr&lang=fr',
                        'languageCode': 'fr',
                        'kind': 'asr',
                        'isTranslatable': True,
                    },
                ],
                'translationLanguages': [{'languageCode': 'ja'}],
                'audioTracks': [
                    {'captionTrackIndices': [0], 'defaultCaptionTrackIndex': 0},
                ],
                'defaultAudioTrackIndex': 0,
            },
        }
        info_translatable = run_case(non_translatable_default_captions, formats)
        self.assertIn('en', info_translatable['automatic_captions'])
        self.assertEqual(parse_qs(info_translatable['automatic_captions']['ja'][0]['url']).get('lang'), ['fr'])

        no_asr_captions = {
            'playerCaptionsTracklistRenderer': {
                'captionTracks': [
                    {
                        'baseUrl': 'https://www.youtube.com/api/timedtext?v=BaW_jenozKc&lang=en',
                        'languageCode': 'en',
                    },
                ],
                'translationLanguages': [{'languageCode': 'ja'}],
            },
        }
        info_no_asr = run_case(no_asr_captions, formats[:1])
        self.assertIn('en', info_no_asr['subtitles'])
        self.assertNotIn('automatic_captions', info_no_asr)


if __name__ == '__main__':
    unittest.main()
