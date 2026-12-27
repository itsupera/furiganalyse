FROM python:3.12-bookworm AS base
LABEL org.opencontainers.image.authors="itsupera@gmail.com"

# switch to root user to use apt-get
USER root

# Install common tools for ebook conversion and git dependencies
RUN apt-get update && apt-get install -y \
  git curl file python3-poetry \
  pandoc calibre \
  && rm -rf /var/lib/apt/lists/*

# Unprivileged user to run the app, as it processes untrusted files
RUN useradd --create-home --uid 1000 app

WORKDIR /workdir

# ----------------------------------------------------------------------------
# Lightweight SudachiPy backend image (no system MeCab/NEologd required)
FROM base AS sudachi

ARG SUDACHI_DICT_TYPE=core

COPY README.md pyproject.toml poetry.lock ./
# Little optimization in order to install our dependencies before copying the source
RUN mkdir furiganalyse && touch furiganalyse/__init__.py && \
  EXTRA=$([ "$SUDACHI_DICT_TYPE" = "core" ] && echo "sudachi" || echo "sudachi-${SUDACHI_DICT_TYPE}") && \
  pip3 install --no-cache-dir -e ".[${EXTRA}]"

# Add the sources
COPY furiganalyse furiganalyse
COPY assets assets

ENV FURIGANALYSE_BACKEND=sudachi
ENV FURIGANALYSE_SUDACHI_DICT_TYPE=${SUDACHI_DICT_TYPE}

USER app

EXPOSE 5000

ENTRYPOINT ["uvicorn", "furiganalyse.app:app", "--workers", "10", "--host", "0.0.0.0", "--port", "5000"]

# ----------------------------------------------------------------------------
# MeCab + mecab-ipadic-neologd backend image (default target)
FROM base AS mecab

# Install mecab and mecab-ipadic from Debian packages
RUN apt-get update && apt-get install -y \
  mecab=0.996-14+b14 mecab-ipadic=2.7.0-20070801+main-3 mecab-ipadic-utf8=2.7.0-20070801+main-3 libmecab-dev=0.996-14+b14 \
  sudo \
  && rm -rf /var/lib/apt/lists/*

# NEologd
RUN git clone --depth 1 https://github.com/neologd/mecab-ipadic-neologd.git && \
  cd mecab-ipadic-neologd && ./bin/install-mecab-ipadic-neologd -n -a -y && \
  cd /workdir && rm -rf /workdir/mecab-ipadic-neologd

# Move config file from /etc/mecabrc (default install path on Debian) to what the program expects
# Setup MeCab to use mecab-ipadic-neologd dict by default
RUN cp /etc/mecabrc /usr/local/etc/mecabrc && \
  sed -i "s'^dicdir.*'dicdir = /usr/lib/x86_64-linux-gnu/mecab/dic/mecab-ipadic-neologd'g" /usr/local/etc/mecabrc

COPY README.md pyproject.toml poetry.lock ./
# Little optimization in order to install our dependencies before copying the source
RUN mkdir furiganalyse && touch furiganalyse/__init__.py && \
  pip3 install --no-cache-dir -e .

# Add the sources
COPY furiganalyse furiganalyse
COPY assets assets

ENV FURIGANALYSE_BACKEND=mecab

USER app

EXPOSE 5000

ENTRYPOINT ["uvicorn", "furiganalyse.app:app", "--workers", "10", "--host", "0.0.0.0", "--port", "5000"]
