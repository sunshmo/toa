FROM python:3.12-slim-bookworm

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        ffmpeg \
        ca-certificates \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Build from the local sources in this build context (previously this
# installed the published PyPI release, silently ignoring local changes).
COPY pyproject.toml README.md LICENSE ./
COPY src/ ./src/
RUN pip install --no-cache ".[all]" && rm -rf src pyproject.toml README.md LICENSE

RUN ffmpeg -version | head -n1


RUN INSTALLED=false; \
    if [ "$INSTALL_EASYOCR" = "true" ]; then \
        pip install --no-cache-dir easyocr; \
        INSTALLED=true; \
    fi; \
    if [ "$INSTALL_PADDLEOCR" = "true" ]; then \
        pip install --no-cache-dir paddlepaddle paddleocr; \
        INSTALLED=true; \
    fi; \
    if [ "$INSTALL_TESSERACT" = "true" ]; then \
        apt-get update && \
        apt-get install -y --no-install-recommends \
            tesseract-ocr \
            tesseract-ocr-eng \
            tesseract-ocr-chi-sim \
        && \
        pip install --no-cache-dir pytesseract && \
        rm -rf /var/lib/apt/lists/*; \
        INSTALLED=true; \
    fi; \
    if [ "$INSTALLED" = "false" ]; then \
        pip install --no-cache-dir paddlepaddle paddleocr; \
    fi


# Run as an unprivileged user (/app must stay writable for the workdir
# and model downloads, e.g. vosk models under $HOME).
RUN groupadd -r toa \
    && useradd -r -g toa -m -d /home/toa -s /usr/sbin/nologin toa \
    && chown toa:toa /app

COPY docker-entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

USER toa
ENTRYPOINT ["docker-entrypoint.sh"]

