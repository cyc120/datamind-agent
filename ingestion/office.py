"""Office adapters: DOCX / PPTX / XLSX into the unified parse contract.

Each adapter reads the real document object model and emits contract blocks whose
locators point back into the OOXML part (paragraph / table / slide / shape) or the sheet
range, so a citation can name the exact object it came from.

Scope is deliberately bounded: text, headings, table cells and sheet rows only. Styles,
merged-cell semantics, hidden sheets, images and charts are not interpreted, and a document
larger than `MAX_BLOCKS` is truncated with an explicit `unsupported_features` entry instead
of silently losing content.

Two fidelity rules are enforced rather than assumed: DOCX blocks follow the real body order
(`w:p` / `w:tbl` interleaving), and an XLSX formula whose cached value is absent is declared
as `formula_without_cached_value` instead of being reported as a complete read.
"""
from __future__ import annotations

import hashlib
from itertools import zip_longest
from pathlib import Path

from datamind import parse_contract

# v2: block ids are digests, DOCX follows body order, XLSX formula gaps are declared.
CONTRACT_PARSER_VERSION = 'office-adapter-v2'
MAX_BLOCKS = 2000
DOCX = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
PPTX = 'application/vnd.openxmlformats-officedocument.presentationml.presentation'
XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
ADAPTERS = {'docx-native': DOCX, 'pptx-native': PPTX, 'xlsx-native': XLSX}


def _require(module_name, package):
    try:
        return __import__(module_name)
    except ImportError:
        parse_contract.fail('PARSE_ADAPTER_UNSUPPORTED', subject='office', reason='library_missing',
                            package=package)


def _block_identifier(document_id, index):
    """Return a stable block id that no other (document_id, index) can share.

    The previous scheme built ``off-{document_id}-{index}`` and truncated it at 64
    characters: a long document_id collapsed every block onto the same prefix, so distinct
    blocks reached the contract with duplicate ids. A fixed-length digest of the pair is
    collision-free for any document_id and always fits the 64-character budget.
    """
    material = f'{document_id}\x1f{index}'.encode('utf-8')
    return 'off-' + hashlib.sha256(material).hexdigest()[:32]


def _block(document_id, source_version, block_type, text, locator, *, index, heading_level=None,
           table_cells=None, native_attributes=None, quality=None):
    payload = {'block_id': _block_identifier(document_id, index),
               'document_id': document_id, 'source_version': source_version,
               'parser_version': CONTRACT_PARSER_VERSION, 'block_type': block_type,
               'text': text or '', 'native_attributes': native_attributes or {},
               'reading_order': index, 'locator': locator, 'quality': quality or {},
               'content_hash': _content_hash(document_id, source_version, locator, text, index)}
    if heading_level is not None:
        payload['heading_level'] = heading_level
    if table_cells is not None:
        payload['table_cells'] = table_cells
    return payload


def _content_hash(document_id, source_version, locator, text, index):
    return hashlib.sha256(repr([document_id, source_version, CONTRACT_PARSER_VERSION, index,
                                text or '', locator]).encode('utf-8')).hexdigest()


def _result(document_id, media_type, blocks, *, adapter, parse_status, unsupported=None,
            source_name=None):
    return {'classification': {'detected_media_type': media_type, 'source_name': source_name},
            'adapter_capabilities': [adapter],
            'blocks': blocks, 'relations': [],
            'parsed_scope': [{'kind': 'object', 'ref': block['block_id'], 'status': 'parsed'}
                             for block in blocks],
            'failed_scope': [],
            'quality_findings': [], 'unsupported_features': list(unsupported or []),
            'artifact_refs': [],
            'manifest': {'parser_version': CONTRACT_PARSER_VERSION, 'adapter': adapter},
            'parse_status': parse_status}


def _truncated(counter, unsupported):
    if counter >= MAX_BLOCKS:
        if 'block_limit_reached' not in unsupported:
            unsupported.append('block_limit_reached')
        return True
    return False


# --------------------------------------------------------------------------------------
# What an adapter did not read, declared instead of dropped silently
#
# Every code below is a statement about **coverage**, not about quality: the part exists in
# the package and this adapter did not interpret it. They are counted (`CODE:COUNT`, the
# same shape the CAD reader uses for `CAD_SOURCE_HANDLE_UNAVAILABLE:572`) so an operator can
# see how much is missing without opening the file, and they make `parse_status` `partial`
# rather than letting a document with unread parts report a clean `parsed`.
# --------------------------------------------------------------------------------------
def _declare(unsupported, code, count=1):
    """Append one counted coverage gap, once per code."""
    if count > 0:
        entry = f'{code}:{count}'
        if entry not in unsupported:
            unsupported.append(entry)
    return unsupported


#: Style-name words that mean "heading" in the locales this project's documents come from.
#: They are a **fallback**: the authoritative signal is the paragraph's (or its style's)
#: `w:outlineLvl`, which Word writes regardless of the localised style name.
HEADING_STYLE_WORDS = ('heading', '标题', '標題', '見出し', '제목', 'titre', 'überschrift')


def _outline_level(element):
    """The `w:outlineLvl` under `w:pPr` as a 1-based level, or None.

    OOXML stores outline levels 0-based (`0` is the first heading level); the contract's
    `heading_level` is 1-based. A value outside 0–8 is not a heading level, so it is ignored
    rather than clamped into a level Word never wrote.
    """
    if element is None:
        return None
    from docx.oxml.ns import qn
    properties = element.find(qn('w:pPr'))
    outline = None if properties is None else properties.find(qn('w:outlineLvl'))
    if outline is None:
        return None
    try:
        number = int(outline.get(qn('w:val')))
    except (TypeError, ValueError):
        return None
    return number + 1 if 0 <= number <= 8 else None


def _heading_level(paragraph):
    """The heading level of one paragraph, or None for body text.

    Three sources, in order of authority: the paragraph's own outline level, the outline
    level of the style it uses, then the style's name. The name check exists for documents
    whose styles carry no outline level at all, and it accepts the localised names
    ("标题 1") that plain `startswith('heading')` dropped — a Chinese Word document's
    headings used to arrive as ordinary paragraphs.
    """
    level = _outline_level(paragraph._p)
    if level is None:
        level = _outline_level(getattr(paragraph.style, 'element', None))
    if level is not None:
        return level
    name = (getattr(paragraph.style, 'name', '') or '').strip().lower()
    if any(word in name for word in HEADING_STYLE_WORDS):
        digits = ''.join(char for char in name if char.isdigit())
        if digits and 1 <= int(digits) <= 9:
            return int(digits)
        return 1
    return None


def _docx_gaps(document):
    """Coverage gaps of a DOCX package: package parts and body constructs this adapter skips."""
    from docx.oxml.ns import qn
    parts = [str(getattr(part, 'partname', '')) for part in document.part.package.parts]
    counts = {
        'docx_headers_footers_not_read': sum(
            1 for name in parts if '/header' in name or '/footer' in name),
        'docx_notes_not_read': sum(
            1 for name in parts if '/footnotes' in name or '/endnotes' in name),
        'docx_comments_not_read': sum(1 for name in parts if '/comments' in name),
        'docx_images_not_read': sum(1 for name in parts if '/media/' in name),
        'docx_embedded_objects_not_read': sum(
            1 for name in parts if '/embeddings/' in name or '/charts/' in name),
    }
    body = document.element.body
    counts['docx_revisions_not_resolved'] = len(
        [node for node in body.iter() if node.tag in (qn('w:ins'), qn('w:del'))])
    counts['docx_nested_tables_not_read'] = sum(
        1 for cell in body.iter(qn('w:tc')) if cell.find(qn('w:tbl')) is not None)
    unsupported = []
    for code, count in counts.items():
        _declare(unsupported, code, count)
    return unsupported


def _docx_table_cells(table):
    """One table's grid, with each merged span represented once.

    `row.cells` hands back the *same* cell object for every grid position a merge covers, so
    walking it naively publishes the same value at each covered position — a merge is not a
    repetition in the source, and a consumer reading `['A', 'A']` cannot tell a merge from two
    identical cells. The value therefore stays where the merge starts and the positions it
    covers become `None`; the caller counts those positions and declares them, so the grid is
    still readable as merged rather than silently rewritten.
    """
    # The elements themselves are held in the set, not their `id()`s: a set of ids would let
    # an earlier cell be collected and its address reused, and the next row's distinct cell
    # would then be mistaken for a merged continuation of it.
    seen, rows, covered = set(), [], 0
    for row in table.rows:
        values = []
        for cell in row.cells:
            marker = cell._tc
            if marker in seen:
                values.append(None)
                covered += 1
                continue
            seen.add(marker)
            values.append(cell.text.strip())
        rows.append(values)
    return rows, covered


def _docx_body_sequence(document):
    """Return the DOCX body objects in true document order, plus an order-trust flag.

    python-docx exposes paragraphs and tables as two separate collections, but the body is an
    ordered sequence of ``w:p`` and ``w:tbl`` children. Walking that sequence keeps the real
    interleaving, while the positions still index the same ``document.paragraphs`` /
    ``document.tables`` entries that the locators name. `complete` is False when the XML body
    and those collections disagree; objects the walk missed are then appended so nothing is
    silently dropped, and the caller declares the unproven ordering.
    """
    from docx.oxml.ns import qn
    paragraphs, tables = list(document.paragraphs), list(document.tables)
    sequence, seen_paragraphs, seen_tables = [], set(), set()
    paragraph_no = table_no = 0
    for child in document.element.body.iterchildren():
        if child.tag == qn('w:p'):
            if paragraph_no < len(paragraphs):
                seen_paragraphs.add(paragraph_no)
                sequence.append(('paragraph', paragraph_no, paragraphs[paragraph_no]))
            paragraph_no += 1
        elif child.tag == qn('w:tbl'):
            if table_no < len(tables):
                seen_tables.add(table_no)
                sequence.append(('table', table_no, tables[table_no]))
            table_no += 1
    complete = (paragraph_no == len(paragraphs) and table_no == len(tables)
                and len(seen_paragraphs) == len(paragraphs)
                and len(seen_tables) == len(tables))
    for position, paragraph in enumerate(paragraphs):
        if position not in seen_paragraphs:
            sequence.append(('paragraph', position, paragraph))
    for position, table in enumerate(tables):
        if position not in seen_tables:
            sequence.append(('table', position, table))
    return sequence, complete


def parse_docx(path, *, document_id, source_version):
    """Extract paragraphs and tables from a DOCX package in document body order."""
    docx = _require('docx', 'python-docx')
    document = docx.Document(str(path))
    blocks, index = [], 0
    # Coverage gaps are declared first: they are facts about the package, not about how far
    # the bounded read got.
    unsupported = _docx_gaps(document)
    sequence, complete = _docx_body_sequence(document)
    if not complete and 'body_order_not_preserved' not in unsupported:
        unsupported.append('body_order_not_preserved')
    for kind, position, item in sequence:
        if _truncated(index, unsupported):
            break
        if kind == 'paragraph':
            paragraph = item
            text = paragraph.text.strip()
            if not text:
                continue
            level = _heading_level(paragraph)
            blocks.append(_block(document_id, source_version, 'title' if level else 'paragraph',
                                 text, {'locator_kind': 'office_object', 'document_id': document_id,
                                        'source_version': source_version, 'part': 'word/document.xml',
                                        'paragraph': position}, index=index, heading_level=level))
            index += 1
        else:
            table = item
            cells, covered = _docx_table_cells(table)
            _declare(unsupported, 'docx_merged_cells_flattened', covered)
            text = '\n'.join(' | '.join('' if value is None else value for value in row)
                             for row in cells)
            if not text.strip():
                continue
            blocks.append(_block(document_id, source_version, 'table', text,
                                 {'locator_kind': 'office_object', 'document_id': document_id,
                                  'source_version': source_version, 'part': 'word/document.xml',
                                  'table': position}, index=index, table_cells=cells))
            index += 1
    status = 'partial' if unsupported else 'parsed'
    return _result(document_id, DOCX, blocks, adapter='docx-native', parse_status=status,
                   unsupported=unsupported, source_name=Path(path).name)


def _pptx_gaps(presentation):
    """Coverage gaps of a PPTX package: parts of a slide this adapter does not read.

    A slide is not only its text frames. Notes, tables, charts, SmartArt, pictures and the
    text inside grouped shapes are all skipped by the walker below, and each of them is
    counted here so a deck with a chart in it cannot report a clean `parsed`.
    """
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.oxml.ns import qn
    counts = {'pptx_notes_not_read': 0, 'pptx_tables_not_read': 0, 'pptx_charts_not_read': 0,
              'pptx_diagrams_not_read': 0, 'pptx_images_not_read': 0,
              'pptx_group_shapes_not_read': 0}
    for slide in presentation.slides:
        if getattr(slide, 'has_notes_slide', False):
            counts['pptx_notes_not_read'] += 1
        pending = list(slide.shapes)
        while pending:
            shape = pending.pop()
            shape_type = getattr(shape, 'shape_type', None)
            if shape_type == MSO_SHAPE_TYPE.GROUP:
                counts['pptx_group_shapes_not_read'] += 1
                pending.extend(shape.shapes)
                continue
            if getattr(shape, 'has_table', False):
                counts['pptx_tables_not_read'] += 1
            if getattr(shape, 'has_chart', False):
                counts['pptx_charts_not_read'] += 1
            if shape_type == MSO_SHAPE_TYPE.PICTURE:
                counts['pptx_images_not_read'] += 1
            element = getattr(shape, '_element', None)
            if (shape_type is None and element is not None
                    and element.find('.//' + qn('a:graphicData')) is not None):
                # A graphic frame python-pptx cannot classify: SmartArt or an embedded object.
                counts['pptx_diagrams_not_read'] += 1
    unsupported = []
    for code, count in counts.items():
        _declare(unsupported, code, count)
    return unsupported


def parse_pptx(path, *, document_id, source_version):
    """Extract text frames from a PPTX package, slide by slide."""
    pptx = _require('pptx', 'python-pptx')
    presentation = pptx.Presentation(str(path))
    blocks, index = [], 0
    unsupported = _pptx_gaps(presentation)
    for slide_no, slide in enumerate(presentation.slides, start=1):
        title_shape = slide.shapes.title
        for shape_no, shape in enumerate(slide.shapes):
            if _truncated(index, unsupported):
                break
            if not getattr(shape, 'has_text_frame', False):
                continue
            text = (shape.text_frame.text or '').strip()
            if not text:
                continue
            is_title = title_shape is not None and shape.shape_id == title_shape.shape_id
            blocks.append(_block(document_id, source_version, 'title' if is_title else 'paragraph',
                                 text, {'locator_kind': 'office_object', 'document_id': document_id,
                                        'source_version': source_version,
                                        'part': f'ppt/slides/slide{slide_no}.xml',
                                        'slide': slide_no, 'shape': shape_no},
                                 index=index, heading_level=1 if is_title else None))
            index += 1
    status = 'partial' if unsupported else 'parsed'
    return _result(document_id, PPTX, blocks, adapter='pptx-native', parse_status=status,
                   unsupported=unsupported, source_name=Path(path).name)


def _formula_counts(formula_row, cached_row):
    """(formulas with no cached value, formulas whose text is dropped for its value).

    `openpyxl` only exposes the formula under ``data_only=False`` and the cached result under
    ``data_only=True``, so both passes are needed to see "a formula lives here" and "what was
    computed for it". The second count matters for honesty in the other direction: when a
    cached value exists this adapter publishes the value and **not** the formula text, which
    is a real omission a consumer should be able to see.
    """
    missing = published = 0
    for position, cell in enumerate(formula_row):
        value = getattr(cell, 'value', None)
        is_formula = getattr(cell, 'data_type', None) == 'f' or (
            isinstance(value, str) and value.startswith('='))
        if not is_formula:
            continue
        cached = cached_row[position] if position < len(cached_row) else None
        if cached is None:
            missing += 1
        else:
            published += 1
    return missing, published


def _formula_without_cached_value(formula_row, cached_row):
    """True when a cell holds a formula but no computed value was stored alongside it.

    Kept as the narrow predicate the existing callers and tests use; `_formula_counts`
    answers both directions at once.
    """
    return _formula_counts(formula_row, cached_row)[0] > 0


def _xlsx_gaps(path, workbook):
    """Coverage gaps of a workbook that the read-only pass cannot see.

    Merged ranges are counted from the sheet XML because `openpyxl`'s read-only worksheets
    do not expose `merged_cells` at all — reading the member directly is what makes the gap
    visible without loading a second, non-streaming workbook.
    """
    import re
    import zipfile
    merges = 0
    try:
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if name.startswith('xl/worksheets/') and name.endswith('.xml'):
                    # The element boundary matters: a bare `b'<mergeCell'` count also matches
                    # the `<mergeCells count="...">` container and would double every sheet.
                    merges += len(re.findall(rb'<mergeCell[\s/>]', archive.read(name)))
    except (OSError, zipfile.BadZipFile):
        merges = 0
    hidden = sum(1 for sheet in workbook.worksheets
                 if getattr(sheet, 'sheet_state', 'visible') != 'visible')
    unsupported = []
    _declare(unsupported, 'xlsx_merged_cells_not_read', merges)
    _declare(unsupported, 'xlsx_hidden_sheets_not_distinguished', hidden)
    return unsupported


def parse_xlsx(path, *, document_id, source_version, max_rows_per_sheet=500):
    """Extract non-empty sheet rows as ranged blocks; formulas are read as cached values.

    A formula cell without a cached value has no result to cite, so the run is declared
    `partial` with `formula_without_cached_value` rather than reported as a complete read.
    """
    openpyxl = _require('openpyxl', 'openpyxl')
    workbook = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    formulas = openpyxl.load_workbook(str(path), data_only=False, read_only=True)
    blocks, index = [], 0
    unsupported = _xlsx_gaps(path, workbook)
    try:
        for sheet, formula_sheet in zip(workbook.worksheets, formulas.worksheets):
            value_rows = sheet.iter_rows(values_only=True)
            formula_rows = formula_sheet.iter_rows()
            for row_no, (row, formula_row) in enumerate(
                    zip_longest(value_rows, formula_rows, fillvalue=()), start=1):
                if _truncated(index, unsupported):
                    break
                if row_no > max_rows_per_sheet:
                    if 'sheet_row_limit_reached' not in unsupported:
                        unsupported.append('sheet_row_limit_reached')
                    break
                missing, published = _formula_counts(formula_row, row)
                if missing and 'formula_without_cached_value' not in unsupported:
                    unsupported.append('formula_without_cached_value')
                # A cached value is published *instead of* the formula text; that omission is
                # counted so a sheet full of formulas cannot report a clean read.
                _declare(unsupported, 'xlsx_formula_text_not_published', published)
                values = ['' if value is None else str(value) for value in row]
                if not any(value.strip() for value in values):
                    continue
                last = max(position for position, value in enumerate(values) if value.strip()) + 1
                first_letter = _column_letter(1)
                last_letter = _column_letter(last)
                cell_range = f'{first_letter}{row_no}:{last_letter}{row_no}'
                blocks.append(_block(document_id, source_version, 'table',
                                     ' | '.join(values[:last]).strip(),
                                     {'locator_kind': 'sheet_range', 'document_id': document_id,
                                      'source_version': source_version, 'sheet': sheet.title,
                                      'range': cell_range}, index=index,
                                     table_cells=[values[:last]]))
                index += 1
    finally:
        workbook.close()
        formulas.close()
    status = 'partial' if unsupported else 'parsed'
    return _result(document_id, XLSX, blocks, adapter='xlsx-native', parse_status=status,
                   unsupported=unsupported, source_name=Path(path).name)


def _column_letter(position):
    letters = ''
    while position > 0:
        position, remainder = divmod(position - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def register_office_adapters():
    """Register the three Office adapters with the router (idempotent)."""
    registered = set(parse_contract.registered_adapters())
    handlers = {'docx-native': parse_docx, 'pptx-native': parse_pptx, 'xlsx-native': parse_xlsx}
    capabilities = {'docx-native': ['text', 'headings', 'tables'],
                    'pptx-native': ['text', 'slides'],
                    'xlsx-native': ['text', 'sheet_rows', 'cached_values']}
    for name, media_type in ADAPTERS.items():
        if name in registered:
            continue
        parse_contract.register_adapter(name, media_types=[media_type],
                                        capabilities=capabilities[name], handler=handlers[name])
    return sorted(ADAPTERS)


def parse(path, *, document_id, source_version, **options):
    """Detect the package type and dispatch through the registered Office adapter.

    Extra keyword options are forwarded to the adapter handler (for example
    `max_rows_per_sheet`); an option a handler does not accept surfaces as
    PARSE_RESULT_INVALID rather than being ignored.
    """
    register_office_adapters()
    detected = parse_contract.detect_media_type(path)
    return parse_contract.dispatch(detected, path=path, document_id=document_id,
                                  source_version=source_version, **options)
