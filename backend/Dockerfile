FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DEFAULT_TIMEOUT=100 \
    PIP_RETRIES=10 \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

RUN apt-get update && apt-get install -y --no-install-recommends \
      curl libffi8 libglib2.0-0 libpango-1.0-0 libpangoft2-1.0-0 \
      libharfbuzz0b libjpeg62-turbo libopenjp2-7 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY constraints.txt pyproject.toml ./
COPY src ./src
RUN python -m pip install --upgrade pip \
    && python -m pip install -c constraints.txt .

COPY alembic.ini ./
COPY alembic ./alembic
COPY .build-assets/ /tmp/build-assets/
RUN python -m pip install --no-deps . \
    && mkdir -p /opt/teaching-learning/fonts /tmp/noto \
    && if [ -f /tmp/build-assets/NotoSansCJKsc-VF.ttf ]; then \
      cp /tmp/build-assets/NotoSansCJKsc-VF.ttf /opt/teaching-learning/fonts/; \
    else \
      for url in \
        "https://mirrors.bfsu.edu.cn/anaconda/cloud/conda-forge/noarch/font-ttf-noto-cjk-2.004-h77eed37_0.tar.bz2" \
        "https://conda.anaconda.org/conda-forge/noarch/font-ttf-noto-cjk-2.004-h77eed37_0.tar.bz2" \
        "https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/conda-forge/noarch/font-ttf-noto-cjk-2.004-h77eed37_0.tar.bz2"; do \
        curl -fsSL --retry 3 --retry-delay 2 --retry-all-errors -o /tmp/noto/font.tar.bz2 "$url" && break; \
      done \
      && test -s /tmp/noto/font.tar.bz2 \
      && tar -xjf /tmp/noto/font.tar.bz2 -C /tmp/noto \
      && cp /tmp/noto/fonts/NotoSansCJKsc-VF.ttf /opt/teaching-learning/fonts/; \
    fi \
    && echo "990c807e79c25662a5a9ecf7f971baeb2bf2eab9a559e5ecf15cdfdb8561d21f  /opt/teaching-learning/fonts/NotoSansCJKsc-VF.ttf" | sha256sum -c - \
    && rm -rf /tmp/noto /tmp/build-assets

RUN useradd --create-home --uid 10001 app \
    && mkdir -p /data/storage \
    && chown -R app:app /app /data/storage /opt/teaching-learning
USER app
