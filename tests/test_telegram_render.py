import unittest
from xml.etree import ElementTree

from src.telegram_render import telegram_chunks


class TelegramRenderTests(unittest.TestCase):
    def test_formats_report_headings_and_keeps_untrusted_text_literal(self):
        report = (
            '# 每日一手投研早报 · 2026-12-07\n\n## 宏观流动性\n\n'
            '【L1 系统冲击与风控】\n\n标题：<b>"A&B"</b>\n'
            '原文：https://issuer.example/?q=1&asof=2\n\n'
            "【L2 基本面与产业修正】\n\n### 数据覆盖提示\n- FRED's <error>"
        )
        message, = telegram_chunks(report)
        root = ElementTree.fromstring('<message>' + message + '</message>')
        headings = [node.text for node in root.iter('b')]
        for title in ('每日一手投研早报 · 2026-12-07', '宏观流动性', '【L1 系统冲击与风控】',
                      '【L2 基本面与产业修正】', '数据覆盖提示'):
            self.assertIn(title, headings)
        displayed = ''.join(root.itertext())
        self.assertIn('标题：<b>"A&B"</b>', displayed)
        self.assertIn("FRED's <error>", displayed)
        self.assertEqual(root.find("a").attrib["href"], 'https://issuer.example/?q=1&asof=2')
        self.assertIn('原文 ↗', displayed)
        self.assertNotIn('https://', displayed)
        self.assertNotIn('"A', message)
        self.assertNotIn("FRED's", message)

    def test_macro_table_readout_preserves_labels_source_and_values(self):
        report = (
            '| 指标（来源） | 频率 | 单位 | 最新值（观测日） | 前值（观测日） | 较前值变化 |\n'
            '|---|---|---|---:|---:|---:|\n'
            '| [SOFR](https://fred.stlouisfed.org/series/SOFR) | 日 | % | '
            '3.5（2026-12-04） | 3.4（2026-12-03） | +0.1 个百分点 |'
        )
        message, = telegram_chunks(report)
        for value in ('指标（来源）', '频率', '单位', 'SOFR', 'https://fred.stlouisfed.org/series/SOFR',
                      '日', '%', '3.5（2026-12-04）', '3.4（2026-12-03）', '+0.1 个百分点'):
            self.assertIn(value, message)
        self.assertNotIn('---', message)
        self.assertNotIn('](', message)

    def test_prefers_whole_paragraphs_then_whole_lines(self):
        lead, first, second = '甲' * 1800, '乙' * 1200, '丙' * 1200
        self.assertEqual(list(telegram_chunks(lead + '\n\n' + first + '\n' + second)),
                         [lead, first + '\n' + second])
        self.assertEqual(list(telegram_chunks('\n'.join([lead, first, second]))),
                         [lead + '\n' + first, second])

    def test_hard_split_preserves_characters_and_balances_markup_and_entities(self):
        for prefix, body in [('# ', '甲<&"🚀' * 1700), ('', '🚀' * 2000 + '终')]:
            with self.subTest(prefix=prefix):
                messages = list(telegram_chunks(prefix + body))
                self.assertGreater(len(messages), 1)
                displayed = []
                for message in messages:
                    self.assertLessEqual(len(message.encode('utf-16-le')) // 2, 4000)
                    root = ElementTree.fromstring('<message>' + message + '</message>')
                    displayed.append(''.join(root.itertext()))
                    self.assertLessEqual(len(displayed[-1].encode('utf-16-le')) // 2, 4000)
                    if prefix:
                        self.assertEqual(root.findtext('b'), displayed[-1])
                self.assertEqual(''.join(displayed), body)

    def test_exact_limit_fits_one_message_and_empty_report_sends_none(self):
        self.assertEqual(list(telegram_chunks('🚀' * 2000)), ['🚀' * 2000])
        self.assertEqual(list(telegram_chunks(' \n\n ')), [])
