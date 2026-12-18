PYTHON ?= python

.PHONY: screenshots demo logo docs

screenshots:
	$(PYTHON) scripts/capture_screenshots.py

demo:
	$(PYTHON) scripts/make_demo_gif.py

logo:
	$(PYTHON) scripts/generate_logo.py

docs:
	$(PYTHON) -m sphinx -W -b html docs docs/_build/html
