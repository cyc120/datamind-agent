"""上传详情必须把「声明类型」与「实际识别」分开呈现（源码文本级护栏）。

本仓库没有 JS 测试运行器；这里沿用 `tests/test_frontend_views.py` 的做法，把前端源码当
**文本**读，钉住那些一旦丢失就会把「文件识别」重新说成一句含糊的「文件类型」的规则。
断言只证明规则写在源码里，不声称验证了运行时渲染。

被钉住的规则：

* 详情必须**分别**渲染 `media_type`（声明，按扩展名）与 `media_type_detected`（实际，
  按文件签名），不允许合并回一个「文件类型」字段；
* `recognition_state` 必须经 `recognitionText` 映射，未知取值原样带出，绝不吞成「一致」；
* 五个状态常量必须在 `uploadHonesty.ts` 里都有文案，且 `mismatch` 会触发警示样式；
* 列表行/本批上传行必须消费 `201` 与列表项里的同一份识别结果，不符时给出**两个**类型。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / 'frontend' / 'src'
DETAIL = FRONTEND / 'components' / 'files' / 'FilesUploadDetail.vue'
ROW = FRONTEND / 'components' / 'files' / 'FilesUploadRow.vue'
HONESTY = FRONTEND / 'components' / 'files' / 'uploadHonesty.ts'
TYPES = FRONTEND / 'api' / 'types' / 'uploads.ts'
FILES_PAGE = FRONTEND / 'views' / 'FilesPage.vue'


def read(path):
    return path.read_text(encoding='utf-8')


def strip_comments(source):
    """去掉 // 与 /* */，避免注释里的字面量让判据空转。"""
    source = re.sub(r'/\*.*?\*/', '', source, flags=re.S)
    return re.sub(r'//[^\n]*', '', source)


class RecognitionDisplayTests(unittest.TestCase):
    def setUp(self):
        self.detail = read(DETAIL)
        self.detail_code = strip_comments(self.detail)
        self.honesty = read(HONESTY)

    def test_the_detail_shows_the_declared_and_the_detected_type_separately(self):
        self.assertIn('声明类型', self.detail_code)
        self.assertIn('实际识别', self.detail_code)
        self.assertIn('media_type_detected', self.detail_code,
                      '详情没有渲染实际识别到的类型')
        # The declared type must still be rendered under its own, explicit name.
        self.assertIn('detail.media_type', self.detail_code)

    def test_the_old_single_ambiguous_label_is_gone(self):
        # `文件类型` as a lone value collapsed two different answers into one word.
        self.assertNotRegex(self.detail_code, r'fud-k">\s*文件类型\s*<',
                            '详情又用一个「文件类型」字段替代了「声明 vs 实际」两行')

    def test_the_state_goes_through_the_single_mapper(self):
        self.assertIn('recognitionText(detail.recognition_state)', self.detail_code,
                      '识别状态必须经 recognitionText 映射，而不是模板里自己拼三元表达式')
        self.assertIn('recognitionMismatch(detail.recognition_state)', self.detail_code,
                      '不一致时必须有可判定的警示钩子')

    def test_every_state_has_a_label_and_unknown_is_not_swallowed(self):
        for state in ('matched', 'mismatch', 'no_signature', 'unreadable'):
            self.assertIn(state, self.honesty, state)
        # `unknown` is the absence of a comparison; it must be stated, not mapped to "matched".
        self.assertIn('export function recognitionText', self.honesty)
        self.assertRegex(self.honesty, r'RECOGNITION_LABELS\[state\]\s*\?\?',
                         '未知取值必须原样带出')
        self.assertIn('未知', self.honesty)

    def test_the_response_contract_declares_both_fields(self):
        types = read(TYPES)
        self.assertIn('media_type_detected', types)
        self.assertIn('recognition_state', types)

    def test_the_mismatch_error_code_has_a_message(self):
        # The server names `UPLOAD_MEDIA_MISMATCH` for a parse that failed because the bytes
        # contradict the suffix; the screen must be able to say what to fix. An unmapped code
        # would fall back to the raw code, which is not an explanation.
        self.assertIn('UPLOAD_MEDIA_MISMATCH', self.honesty)
        self.assertIn('扩展名不一致', self.honesty)

    def test_the_detail_translates_a_parse_failure_code(self):
        self.assertIn('parseErrorText(detail.error_code)', self.detail_code,
                      '详情必须把解析失败码翻译成一句话，而不是只留一个原始码')
        self.assertIn('export function parseErrorText', self.honesty)
        # An unknown code must be carried out, never swallowed into an empty string.
        self.assertRegex(self.honesty, r'ERROR_TEXT\[code\]\s*\?\?',
                         '未知解析失败码必须原样带出')


class RecognitionRowWiringTests(unittest.TestCase):
    """列表行/本批上传行必须消费同一份识别结果，并在不符时说出**两个**类型。

    201 已经带回识别结论，所以「内容与扩展名不符」在上传当刻就可见；本类钉的是这条
    结论真的接到了屏幕上，而不是只存在于接口里。
    """

    def setUp(self):
        self.page = strip_comments(read(FILES_PAGE))
        self.row = strip_comments(read(ROW))
        self.honesty = read(HONESTY)

    def test_the_batch_row_records_the_201_recognition(self):
        self.assertIn('created.media_type_detected', self.page,
                      '201 返回的识别结果没有被本批上传行接住')
        self.assertIn('created.recognition_state', self.page)

    def test_the_list_row_records_the_item_recognition(self):
        self.assertIn('u.media_type_detected', self.page,
                      '列表项带的识别结果没有被列表行接住')
        self.assertIn('u.recognition_state', self.page)

    def test_the_row_shows_both_types_on_a_mismatch(self):
        self.assertIn('row.recognitionMismatch', self.row)
        self.assertIn('row.mediaTypeDetected', self.row)
        self.assertIn('row.mediaType', self.row)
        self.assertIn('files-row-media-mismatch', self.row)

    def test_the_view_model_derives_the_mismatch_flag(self):
        self.assertIn('recognitionMismatch: boolean', self.honesty)
        self.assertRegex(self.honesty, r'recognitionMismatch:\s*recognitionMismatch\(',
                         '视图模型必须从状态派生「不符」，模板不自己判等')


if __name__ == '__main__':
    unittest.main()
