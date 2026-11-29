<span class="badge-buymeacoffee">
<a href="https://www.buymeacoffee.com/itsupera" title="Donate to this project using Buy Me A Coffee"><img src="https://img.shields.io/badge/buy%20me%20a%20coffee-donate-yellow.svg" alt="Buy Me A Coffee donate button" /></a>
</span>
<span class="badge-dockercloudbuild">
<img src="https://img.shields.io/docker/cloud/build/itsupera/furiganalyse" title="Docker Cloud build status"></img>
</span>

Furiganalyse
=============

Annotate Japanese ebooks with furigana, and other conversions.

<a href="http://furiganalyse.itsupera.co/"><b>→ Try it here!</b></a>

![](assets/furiganalyse.jpg)

---

Supported input formats:
- EPUB
- AZW3 (without DRM)
- MOBI

Supported output formats:
- EPUB
- AZW3 (without DRM)
- MOBI
- Many text files (one per book part)
- Single text file
- Anki Deck (each sentence as a card)
- HTML (readable in web browser)

Setup and run
--------------

Using Docker to create a container with all the dependencies and dictionaries (tested on Ubuntu 24.04):
```bash
docker compose build
```
The `Dockerfile` provides two build targets — `mecab` (MeCab + mecab-ipadic-neologd, default) and `sudachi` (lightweight SudachiPy image without system MeCab/NEologd):
```bash
# Lightweight SudachiPy image (core dictionary by default)
docker build --target sudachi -t furiganalyse:sudachi .
# Or choose another Sudachi dictionary size ("small", "core", "full"):
docker build --target sudachi --build-arg SUDACHI_DICT_TYPE=small -t furiganalyse:sudachi-small .

# MeCab + mecab-ipadic-neologd image (default target)
docker build --target mecab -t furiganalyse:latest .
```
Or grab the latest prebuilt image:
```bash
docker pull itsupera/furiganalyse:latest
docker tag itsupera/furiganalyse:latest furiganalyse:latest
```

### Run as a web app
```bash
docker compose up -d
```
Then open http://127.0.0.1:5000 in your web browser

### Run as a CLI
```bash
# Run this from the directory your ebook (for example "book.epub") is in
docker run -v $PWD:/workspace --entrypoint=python3 furiganalyse:latest \
    -m furiganalyse /workspace/book.epub /workspace/book_with_furigana.epub

# Using the SudachiPy backend (with optional dictionary type and split mode A/B/C)
docker run -v $PWD:/workspace --entrypoint=python3 furiganalyse:sudachi \
    -m furiganalyse /workspace/book.epub /workspace/book_with_furigana.epub \
    --backend sudachi --sudachi-dict-type core --sudachi-split-mode C
```

### Calling the API
```bash
# Submit a job
curl -v -XPOST http://127.0.0.1/submit \
    -F "file=@<path-to-your-epub>" \
    -F furigana_mode="add" \
    -F writing_mode="horizontal-tb" \
    -F of="epub" \
    -F redirect=false

# Optional backend parameters (defaults to FURIGANALYSE_BACKEND or "mecab"):
#   -F backend="sudachi"
#   -F sudachi_dict_type="core"      # small | core | full
#   -F sudachi_split_mode="C"        # A | B | C

# Response will look like this:
# {"uid":"<job-id>"}

# Check the status of the job
curl -v http://127.0.0.1/jobs/<job-id>/status
# Response will look like this:
# {
#   "uid": "<job-id>",
#   "status": "complete",
#   "result": "(...data...)"
# }

# Download the result
curl http://127.0.0.1/jobs/<job-id>/file -o output.epub
```

Local development setup
------------------------

Install python and poetry, (optionally) create a virtual environment, and install the dependencies:
```bash
poetry install
# To also enable the SudachiPy backend:
poetry install --extras sudachi
# Or choose another Sudachi dictionary size:
# poetry install --extras sudachi-small
# poetry install --extras sudachi-full
```
