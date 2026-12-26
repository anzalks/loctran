Python API Reference
====================

This page documents the public Python modules, functions, settings models, and exception classes provided by the ``loctran`` package, ordered along the document processing pipeline.

Extraction (``loctran.extraction``)
-----------------------------------

Bounded-memory document rasterization (``16 MP`` per-page ceiling), digital PDF character extraction, incremental ``O(1)``-temp-disk merged multi-file extraction, single-pass Tesseract hOCR, and Ollama vision OCR execution.

.. automodule:: loctran.extraction
   :members: process_file, process_files_merged, process_page, rasterize_pdf, get_segments_hybrid, ocr_with_ollama, merge_words, process_individual_segment, check_dependencies
   :undoc-members:

Translation (``loctran.translate``)
-----------------------------------

Segment batching, TranslateGemma single-turn and chat JSON prompt routing, non-whitespace script redistribution, separate batch index report generation, and cooperative cancellation.

.. automodule:: loctran.translate
   :members: check_ollama_connection, list_models, translate_segments, process_folder, write_batch_index_html

Overlay Rendering (``loctran.render``)
--------------------------------------

Layout-preserving HTML overlay construction, background luminance sampling, and border-safe box geometry.

.. automodule:: loctran.render
   :members: get_overlay_html

Compression & Conversion (``loctran.server.compress``)
------------------------------------------------------

``O(1)``-page-RAM streaming PDF and image compression (``12 MP`` per-page ceiling), selective lossless vector-page preservation, binary-searched quality and adaptive PNG palette encoding, normalized ``<= 842 pt`` EXIF-aware image-to-PDF conversion, multi-file separate batching, and vector-preserving multi-file merge compression.

.. automodule:: loctran.server.compress
   :members: parse_size, format_size, compress_pdf_safe, compress_image_to_size, compress_file, merge_and_compress_files, batch_compress_files

Configuration (``loctran.config``)
----------------------------------

Runtime directory resolution (``LOCTRAN_HOME``) and ``config.toml`` loading.

.. automodule:: loctran.config
   :members: AppSettings, get_loctran_home, load_settings, load, write_defaults

Model Policy (``loctran.model_policy``)
---------------------------------------

System RAM estimation, model tag normalization, and startup dual-model verification.

.. automodule:: loctran.model_policy
   :members: estimate_system_ram_gb, normalize_model_tag, choose_startup_model, extract_model_size_b, should_warn_large_model, is_ollama_reachable, list_local_models, pull_model, ensure_startup_model

Diagnostics (``loctran.diagnostics``)
-------------------------------------

Environment health checks backing ``loctran doctor`` and ``loctran-doctor``.

.. automodule:: loctran.diagnostics
   :members: run_doctor
   :undoc-members:

Exceptions (``loctran.exceptions``)
-----------------------------------

Package exception hierarchy raised across extraction, dependency checks, and translation.

.. automodule:: loctran.exceptions
   :members:
   :show-inheritance:
