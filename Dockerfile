# Stage 1 builds the React frontend; stage 2 serves it and the API from one
# uvicorn process on port 8080. Base images are pinned by digest (inherited).
FROM node:24-alpine3.24@sha256:f777d4615e9f225aa23d72dc05bd8454a0fadcb033e00417c5b9257f5585677b AS builder
WORKDIR /app
COPY app/frontend/package.json app/frontend/package-lock.json ./
RUN npm ci --legacy-peer-deps
COPY app/frontend/ .
# Fonts are bundled from @fontsource packages; nothing is fetched at runtime.
RUN npm run build

FROM python:3.12-alpine3.24@sha256:2055081c860db8c842b663415b795b026e7e5cc63b59c5193fcc9997713ea5b8

LABEL org.opencontainers.image.title="Stitch Studio" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.description="Based on ZeetLex/knitting-library 86eb5ee58ceaee98a5e48274c916bf1bead776bb"

# poppler-utils renders PDF pages. font-liberation (OFL) stands in for the
# standard PDF fonts: without it, patterns that do not embed Helvetica, Times
# or Courier render as blank pages. font-dejavu (Bitstream Vera licence) has the
# letters and signs of the PDFs that the app itself makes. .build-deps supports source builds when a
# dependency has no compatible wheel and is removed again below.
RUN apk upgrade --no-cache \
    && apk add --no-cache poppler-utils font-liberation font-dejavu \
    && apk add --no-cache --virtual .build-deps \
    gcc \
    musl-dev \
    zlib-dev \
    jpeg-dev \
    libffi-dev

WORKDIR /app/backend
COPY app/backend/requirements.txt app/backend/requirements.lock ./

# Install runtime libraries explicitly so removing build dependencies preserves them.
# Remove build tooling rather than altering its vulnerability metadata.
# reportlab brings sample fonts under assorted terms. The app uses none of them.
RUN apk add --no-cache libjpeg-turbo zlib libffi \
    && pip install --no-cache-dir -r requirements.txt -c requirements.lock \
    && rm -rf /usr/local/lib/python3.12/site-packages/reportlab/fonts \
    && pip uninstall -y pip setuptools wheel \
    && apk del .build-deps

# Symbol and ZapfDingbats are the two standard PDF fonts that nothing above has:
# check marks, scissors and stars of a pattern would be left out without a word.
# These two come with PDF.js (BSD licence, see LICENSE_FOXIT beside them).
COPY --from=builder /app/node_modules/pdfjs-dist/standard_fonts/FoxitSymbol.pfb \
    /app/node_modules/pdfjs-dist/standard_fonts/FoxitDingbats.pfb \
    /app/node_modules/pdfjs-dist/standard_fonts/LICENSE_FOXIT /usr/share/fonts/foxit/
COPY pdf-symbols.conf /etc/fonts/conf.d/60-pdf-symbols.conf
RUN fc-cache -f

COPY app/backend/ .
COPY --from=builder /app/dist /app/frontend/build
COPY LICENSE /app/LICENSE
COPY entrypoint.sh /entrypoint.sh

# 99:100 is Unraid's nobody:users. A new named volume inherits this ownership;
# a bind mount must be owned by the runtime user before the first start.
RUN chmod 755 /entrypoint.sh \
    && mkdir -p /data \
    && chown 99:100 /data \
    && chmod 750 /data

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 KNITTING_DATA_DIR=/data KNITTING_LOG_DIR=/data/logs
USER 99:100
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --start-interval=2s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=4)"]
ENTRYPOINT ["/entrypoint.sh"]
