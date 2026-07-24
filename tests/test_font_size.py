from loctran.extract import merge_words


def test_merge_words_font_size():
    word_list = [
        {"text": "Hello", "x0": 10, "x1": 50, "top": 10, "bottom": 20, "height": 10},
        {"text": "world", "x0": 55, "x1": 100, "top": 10, "bottom": 20, "height": 10},
        # outlier superscript
        {"text": "1", "x0": 102, "x1": 110, "top": 5, "bottom": 12, "height": 7},
    ]
    sx = 2.0
    sy = 2.0
    img_h = 1000.0

    page_chars = [
        (10, 50, 10, 20, 12.0),
        (55, 100, 10, 20, 12.0),
        (102, 110, 5, 12, 24.0),
    ]

    seg = merge_words(word_list, sx, sy, img_h, page_chars)

    # 12.0 * 2.0 = 24.0. The median of [24.0, 24.0, 48.0] is 24.0
    assert seg["font_px"] == 24.0


def test_merge_words_font_size_fallback():
    word_list = [
        {"text": "Hello", "x0": 10, "x1": 50, "top": 10, "bottom": 20, "height": 10},
        {"text": "world", "x0": 55, "x1": 100, "top": 10, "bottom": 20, "height": 10},
    ]
    sx = 2.0
    sy = 2.0
    img_h = 1000.0

    page_chars = [(200, 250, 200, 250, 12.0)]
    seg = merge_words(word_list, sx, sy, img_h, page_chars)
    assert "font_px" not in seg


def test_merge_words_font_size_out_of_bounds():
    word_list = [
        {"text": "Huge", "x0": 10, "x1": 50, "top": 10, "bottom": 20, "height": 10},
    ]
    sx = 2.0
    sy = 2.0
    img_h = 1000.0

    page_chars = [(10, 50, 10, 20, 300.0)]
    seg = merge_words(word_list, sx, sy, img_h, page_chars)
    assert "font_px" not in seg


def test_regression_bug_pdfplumber_extra_attrs(monkeypatch):
    import loctran.extract as ext

    class MockPage:
        def __init__(self):
            self.width = 100
            self.height = 100
            self.chars = [
                {"x0": 10, "x1": 30, "top": 10, "bottom": 20, "size": 12.0},
                {"x0": 30, "x1": 60, "top": 10, "bottom": 20, "size": 11.98},
            ]
            self.called_with_kwargs = None

        def extract_text(self):
            return "Hello " * 20

        def extract_words(self, **kwargs):
            self.called_with_kwargs = kwargs
            return [
                {
                    "text": "Hello",
                    "x0": 10,
                    "x1": 60,
                    "top": 10,
                    "bottom": 20,
                    "height": 10,
                }
            ]

    page_instance = MockPage()

    class MockPdf:
        def __init__(self):
            self.pages = [page_instance]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    def mock_get_pdfplumber():
        class DummyPdfplumber:
            @staticmethod
            def open(path):
                return MockPdf()

        return DummyPdfplumber

    def mock_get_pillow_image():
        class DummyImage:
            @staticmethod
            def open(path):
                class MockImg:
                    size = (1000, 1000)

                return MockImg()

        return DummyImage

    monkeypatch.setattr(ext, "_get_pdfplumber", mock_get_pdfplumber)
    monkeypatch.setattr(ext, "_get_pillow_image", mock_get_pillow_image)

    res = ext.process_page(("test.pdf", "test.jpg", 0, False, False, "glm-ocr"))
    assert res["segments"]

    assert page_instance.called_with_kwargs == {}

    assert len(res["segments"]) == 1
    seg = res["segments"][0]
    assert seg["text"] == "Hello"

    assert abs(seg["font_px"] - 120.0) < 0.1


def test_hocr_line_sizes(monkeypatch):
    import loctran.extract as ext

    mock_hocr = """
    <div class='ocr_page'>
        <span class='ocr_line' title='bbox 10 20 100 40; baseline 0 -5; x_size 34.5; x_descenders 5; x_ascenders 5'>Text</span>
        <span class='ocr_line' title='bbox 100 200 200 220; baseline 0 -5; x_descenders 5; x_ascenders 5'>No x_size here</span>
    </div>
    """

    def mock_image_to_pdf_or_hocr(img, extension):
        return mock_hocr

    monkeypatch.setattr("pytesseract.image_to_pdf_or_hocr", mock_image_to_pdf_or_hocr)

    lines = ext._hocr_line_sizes(None)
    assert len(lines) == 1
    bbox, x_size = lines[0]
    assert bbox == (10, 20, 100, 40)
    assert x_size == 34.5


def test_hocr_assignment():
    import loctran.extract as ext

    segments = [
        {"bbox": [10, 20, 90, 20]},  # center-y = 30, x span 10-100
        {"bbox": [10, 50, 90, 20]},  # center-y = 60, x span 10-100
        {"bbox": [10, 100, 90, 20]},  # center-y = 110, no match
    ]

    hocr_lines = [
        ((5, 15, 105, 45), 20.0),  # Matches seg 1 perfectly
        ((0, 45, 50, 75), 25.0),  # Matches seg 2, overlap 40
        (
            (40, 45, 110, 75),
            30.0,
        ),  # Matches seg 2, overlap 60 (larger horizontal overlap, should win)
    ]

    ext._assign_hocr_sizes(segments, hocr_lines)

    assert segments[0]["font_px"] == 20.0
    assert segments[1]["font_px"] == 30.0
    assert "font_px" not in segments[2]


def test_renderer_exact_size():
    import loctran.render as rnd

    seg = {"text": "Hello", "bbox": [10, 10, 50, 20], "font_px": 20.0}
    html = rnd.get_overlay_html(1000, 1000, "img.jpg", [seg])
    # image width is 1000. 20.0 / 1000 * 100 = 2.0000cqw
    assert "font-size: 2.0000cqw;" in html


def test_paragraph_merge_preserves_font_px():
    import loctran.extract as ext

    segs = [
        {
            "text": "Line one",
            "bbox": [10, 10, 200, 20],
            "min_word_height": 20,
            "font_px": 22.0,
        },
        {
            "text": "Line two",
            "bbox": [10, 32, 200, 20],
            "min_word_height": 20,
            "font_px": 24.0,
        },
    ]
    result = ext._merge_paragraph_segments(segs)
    assert len(result) == 1
    assert result[0]["font_px"] == 23.0


def test_renderer_single_line_box_capped():
    import loctran.render as rnd

    # Single line (bbox height ~ min_word_height) but box is far taller
    # than the font: cap to 1.5x font height and re-center.
    seg = {
        "text": "Hello",
        "bbox": [10, 10, 200, 100],
        "min_word_height": 90,
        "font_px": 20.0,
    }
    html = rnd.get_overlay_html(1000, 1000, "img.jpg", [seg])
    # 20.0 * 1.5 / 1000 * 100 = 3.0% height
    assert "height: 3.0000%;" in html


def test_renderer_multiline_box_not_crushed():
    import loctran.render as rnd

    # Five-line paragraph: bbox height (100) >> line height (20).
    # The box must keep its full height, not be crushed to 1.5x font.
    seg = {
        "text": "A longer paragraph spanning several lines of text",
        "bbox": [10, 10, 200, 100],
        "min_word_height": 20,
        "font_px": 20.0,
    }
    html = rnd.get_overlay_html(1000, 1000, "img.jpg", [seg])
    assert "height: 10.0000%;" in html
    assert "top: 1.0000%;" in html
    # Font size still matches the source exactly
    assert "font-size: 2.0000cqw;" in html


def test_renderer_fallback_size():
    import loctran.render as rnd

    seg = {
        "text": "Hello",
        "bbox": [10, 10, 50, 20],
        # no font_px
    }
    html = rnd.get_overlay_html(1000, 1000, "img.jpg", [seg])
    assert "font-size:" in html
    assert "font-size: 2.0000cqw;" not in html
